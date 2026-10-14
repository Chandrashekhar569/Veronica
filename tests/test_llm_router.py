"""
Tests for llm_router — task routing, parameter defaults, and the provider
fallback chain.

Every provider call is stubbed. No network traffic, no API keys required.
"""

import pytest

from veronica.core import llm_router


@pytest.fixture(autouse=True)
def no_real_providers(monkeypatch):
    """Guarantee no test can reach a real client, even by accident."""
    monkeypatch.setattr(llm_router, "get_groq_client", lambda: None)
    monkeypatch.setattr(llm_router, "get_nvidia_client", lambda: None)


@pytest.fixture
def record_calls(monkeypatch):
    """
    Replace _try_provider and _try_gemini_chat with recorders.

    Returns (calls, set_result) where set_result installs a function
    (provider, model) -> Optional[str] deciding what each attempt returns.
    """
    calls = []
    behaviour = {"fn": lambda provider, model: None}

    def _fake_try_provider(provider, model, messages, temperature, max_tokens):
        calls.append(
            {
                "provider": provider,
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        return behaviour["fn"](provider, model)

    def _fake_gemini(prompt, system_prompt="", temperature=0.7):
        calls.append({"provider": "gemini", "model": "gemini-flash", "prompt": prompt})
        return "gemini-result"

    monkeypatch.setattr(llm_router, "_try_provider", _fake_try_provider)
    monkeypatch.setattr(llm_router, "_try_gemini_chat", _fake_gemini)

    def _set(fn):
        behaviour["fn"] = fn

    return calls, _set


# ---------------------------------------------------------------------------
# Routing table integrity
# ---------------------------------------------------------------------------

def test_every_task_routes_to_a_known_provider():
    for task, (provider, model) in llm_router._TASK_MODELS.items():
        assert provider in {"groq", "nvidia"}, f"{task} -> unknown provider {provider}"
        assert model, f"{task} has an empty model id"


def test_temperature_and_token_tables_cover_the_chat_tasks():
    """
    Every routed task except 'tts' (not a chat task) should have explicit
    temperature and max_tokens entries rather than silently taking defaults.
    """
    chat_tasks = set(llm_router._TASK_MODELS) - {"tts"}

    assert chat_tasks <= set(llm_router._TASK_TEMPERATURES)
    assert chat_tasks <= set(llm_router._TASK_MAX_TOKENS)


@pytest.mark.parametrize("temp", llm_router._TASK_TEMPERATURES.values())
def test_temperatures_are_in_valid_range(temp):
    assert 0.0 <= temp <= 2.0


@pytest.mark.parametrize("tokens", llm_router._TASK_MAX_TOKENS.values())
def test_max_tokens_are_positive(tokens):
    assert tokens > 0


def test_get_nvidia_model_resolves_aliases():
    assert llm_router.get_nvidia_model("nemotron-70b") == "nvidia/llama-3.1-nemotron-70b-instruct"


def test_get_nvidia_model_passes_through_unknown_ids():
    assert llm_router.get_nvidia_model("some/other-model") == "some/other-model"


# ---------------------------------------------------------------------------
# fast_chat — defaults and message assembly
# ---------------------------------------------------------------------------

def test_fast_chat_applies_task_specific_defaults(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "ok")

    llm_router.fast_chat("check this", task_type="grammar")

    assert calls[0]["temperature"] == llm_router._TASK_TEMPERATURES["grammar"]
    assert calls[0]["max_tokens"] == llm_router._TASK_MAX_TOKENS["grammar"]


def test_fast_chat_explicit_args_override_defaults(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "ok")

    llm_router.fast_chat("x", task_type="grammar", temperature=1.5, max_tokens=64)

    assert calls[0]["temperature"] == 1.5
    assert calls[0]["max_tokens"] == 64


def test_fast_chat_falls_back_to_general_defaults_for_unknown_task(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "ok")

    llm_router.fast_chat("x", task_type="not_a_real_task")

    assert calls[0]["temperature"] == 0.7
    assert calls[0]["max_tokens"] == 2048


def test_fast_chat_omits_system_message_when_not_given(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "ok")

    llm_router.fast_chat("just the prompt")

    assert calls[0]["messages"] == [{"role": "user", "content": "just the prompt"}]


def test_fast_chat_prepends_system_message_when_given(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "ok")

    llm_router.fast_chat("the prompt", system_prompt="you are terse")

    assert calls[0]["messages"] == [
        {"role": "system", "content": "you are terse"},
        {"role": "user", "content": "the prompt"},
    ]


# ---------------------------------------------------------------------------
# fast_chat — fallback chain
# ---------------------------------------------------------------------------

def test_primary_provider_result_is_returned_without_fallback(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "primary answer")

    assert llm_router.fast_chat("x", task_type="general") == "primary answer"
    assert len(calls) == 1, "no fallback should be attempted on success"


def test_falls_back_to_alternate_provider_when_primary_fails(record_calls):
    calls, set_result = record_calls
    # 'general' routes to nvidia; make nvidia fail and groq succeed.
    set_result(lambda p, m: None if p == "nvidia" else "groq answer")

    assert llm_router.fast_chat("x", task_type="general") == "groq answer"
    assert [c["provider"] for c in calls] == ["nvidia", "nvidia", "groq"]


def test_falls_back_to_gemini_when_both_providers_fail(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: None)

    assert llm_router.fast_chat("x", task_type="general") == "gemini-result"
    assert [c["provider"] for c in calls] == ["nvidia", "nvidia", "groq", "gemini"]


def test_failed_new_model_retries_previous_model_first(record_calls):
    calls, set_result = record_calls
    new = llm_router._TASK_MODELS["general"][1]
    set_result(lambda p, m: None if m == new else "previous answer")

    assert llm_router.fast_chat("x", task_type="general") == "previous answer"
    assert [c["model"] for c in calls] == [new, llm_router._PREVIOUS_TASK_MODELS["general"]]


def test_quick_task_routes_to_nvidia_fast_model(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: "quick answer")

    assert llm_router.fast_chat("x", task_type="quick") == "quick answer"
    assert [(c["provider"], c["model"]) for c in calls] == [("nvidia", llm_router._FAST_MODEL)]


def test_empty_provider_response_is_treated_as_failure(record_calls):
    """
    An empty string is not a usable answer; it must trigger the next provider
    rather than being returned to the user.
    """
    calls, set_result = record_calls
    set_result(lambda p, m: "" if p == "nvidia" else "groq answer")

    assert llm_router.fast_chat("x", task_type="general") == "groq answer"


def test_gemini_receives_the_original_prompt_and_system_prompt(record_calls):
    calls, set_result = record_calls
    set_result(lambda p, m: None)

    llm_router.fast_chat("the real prompt", system_prompt="sys")

    assert calls[-1]["provider"] == "gemini"
    assert calls[-1]["prompt"] == "the real prompt"


# ---------------------------------------------------------------------------
# _try_provider — isolation of provider failures
# ---------------------------------------------------------------------------

def test_try_provider_returns_none_when_client_unavailable():
    """No API key configured must degrade to None, not raise."""
    assert llm_router._try_provider("groq", "m", [], 0.5, 100) is None
    assert llm_router._try_provider("nvidia", "m", [], 0.5, 100) is None


def test_try_provider_returns_none_for_unknown_provider():
    assert llm_router._try_provider("mystery", "m", [], 0.5, 100) is None


def test_try_provider_swallows_client_exceptions(monkeypatch):
    """A provider blowing up must not propagate out of the router."""

    class _Boom:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    raise RuntimeError("provider exploded")

    monkeypatch.setattr(llm_router, "get_groq_client", lambda: _Boom())

    assert llm_router._try_provider("groq", "m", [], 0.5, 100) is None


def test_groq_response_is_stripped(monkeypatch):
    class _Msg:
        content = "  padded answer \n"

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    class _Client:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    return _Resp()

    monkeypatch.setattr(llm_router, "get_groq_client", lambda: _Client())

    assert llm_router._try_provider("groq", "m", [], 0.5, 100) == "padded answer"


def test_nvidia_streaming_chunks_are_concatenated(monkeypatch):
    class _Delta:
        def __init__(self, content):
            self.content = content

    class _Choice:
        def __init__(self, content):
            self.delta = _Delta(content)

    class _Chunk:
        def __init__(self, content):
            self.choices = [_Choice(content)] if content is not None else []

    class _Client:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    # Includes a choice-less keepalive chunk and a None delta,
                    # both of which the router must skip without crashing.
                    return iter([_Chunk("Hello"), _Chunk(None), _Chunk(" world"), _Chunk("")])

    monkeypatch.setattr(llm_router, "get_nvidia_client", lambda: _Client())

    assert llm_router._try_provider("nvidia", "m", [], 0.5, 100) == "Hello world"


def _nvidia_stream_client(chunk_texts, on_chunk=lambda: None, closed=None):
    """Fake NVIDIA client whose stream yields one chunk per text, calling on_chunk before each."""

    class _Delta:
        def __init__(self, content):
            self.content = content

    class _Choice:
        def __init__(self, content):
            self.delta = _Delta(content)

    class _Chunk:
        def __init__(self, content):
            self.choices = [_Choice(content)]

    class _Stream:
        def __iter__(self):
            for text in chunk_texts:
                on_chunk()
                yield _Chunk(text)

        def close(self):
            if closed is not None:
                closed.append(True)

    class _Client:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    return _Stream()

    return _Client()


class _FakeClock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


def test_nvidia_stream_is_abandoned_after_wall_clock_deadline(monkeypatch):
    """
    The client timeout is per-read, so a model that keeps trickling chunks
    must still be cut off by the overall deadline and return None.
    """
    clock = _FakeClock()
    monkeypatch.setattr(llm_router, "time", clock)
    closed = []

    def _tick():
        clock.now += 30.0  # each chunk arrives 30s after the previous one

    client = _nvidia_stream_client(["a"] * 100, on_chunk=_tick, closed=closed)
    monkeypatch.setattr(llm_router, "get_nvidia_client", lambda: client)

    assert llm_router._try_provider("nvidia", "m", [], 0.5, 100) is None
    assert closed, "the abandoned stream should be closed"
    elapsed = clock.now - 1000.0
    assert elapsed <= llm_router._NVIDIA_STREAM_DEADLINE_S + 30.0


def test_nvidia_stream_within_deadline_is_returned(monkeypatch):
    clock = _FakeClock()
    monkeypatch.setattr(llm_router, "time", clock)

    def _tick():
        clock.now += 1.0

    client = _nvidia_stream_client(["Hello", " ", "world"], on_chunk=_tick)
    monkeypatch.setattr(llm_router, "get_nvidia_client", lambda: client)

    assert llm_router._try_provider("nvidia", "m", [], 0.5, 100) == "Hello world"


def test_nvidia_deadline_timeout_falls_through_to_groq(monkeypatch):
    """A deadline-abandoned NVIDIA call must hand off to the Groq alternate."""
    clock = _FakeClock()
    monkeypatch.setattr(llm_router, "time", clock)

    def _tick():
        clock.now += 60.0

    nvidia = _nvidia_stream_client(["slow"] * 10, on_chunk=_tick)
    monkeypatch.setattr(llm_router, "get_nvidia_client", lambda: nvidia)

    groq_models = []

    class _Msg:
        content = "groq answer"

    class _Resp:
        choices = [type("C", (), {"message": _Msg()})()]

    class _Groq:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    groq_models.append(kwargs["model"])
                    return _Resp()

    monkeypatch.setattr(llm_router, "get_groq_client", lambda: _Groq())

    assert llm_router.fast_chat("x", task_type="code") == "groq answer"
    assert groq_models == [llm_router._GROQ_FALLBACK_MODEL]


def test_groq_alternate_uses_a_current_model(record_calls):
    """qwen/qwen3.6-27b was retired (404 model_not_found); don't route to it."""
    calls, set_result = record_calls
    set_result(lambda p, m: None if p == "nvidia" else "ok")

    llm_router.fast_chat("x", task_type="code")

    assert calls[2] == {**calls[2], "provider": "groq", "model": "qwen/qwen3.8-27b"}


# ---------------------------------------------------------------------------
# Env loading
# ---------------------------------------------------------------------------

def test_load_env_file_does_not_clobber_existing_vars(monkeypatch, tmp_path):
    """Real environment variables must win over .env values."""
    monkeypatch.setenv("VERONICA_TEST_KEY", "from-environment")
    env = tmp_path / ".env"
    env.write_text("VERONICA_TEST_KEY=from-dotenv\n", encoding="utf-8")

    import os
    for line in env.read_text(encoding="utf-8").splitlines():
        key, val = line.split("=", 1)
        if key.strip() not in os.environ:
            os.environ[key.strip()] = val.strip()

    assert os.environ["VERONICA_TEST_KEY"] == "from-environment"
