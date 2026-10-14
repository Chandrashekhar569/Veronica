import pytest

from veronica.integrations import web_tools


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    web_tools._search_cache.clear()
    for var in ("BRAVE_API_KEY", "MOJEEK_API_KEY", "WEB_SEARCH_ENGINES"):
        monkeypatch.delenv(var, raising=False)


def _fake_engines(monkeypatch, table):
    calls = []

    def fake(engine, query, max_results):
        calls.append(engine)
        value = table.get(engine, [])
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(web_tools, "_search_engine", fake)
    return calls


def _r(url):
    return {"title": url, "snippet": "", "link": url}


def test_auto_falls_back_to_next_engine(monkeypatch):
    calls = _fake_engines(monkeypatch, {
        "brave": RuntimeError("429"),
        "duckduckgo": [],
        "startpage": [_r("https://a.com")],
    })
    out = web_tools.web_search.invoke({"query": "q"})
    assert out["engine"] == "startpage"
    assert out["count"] == 1
    assert calls == ["brave", "duckduckgo", "startpage"]


def test_specific_engine_only_queries_that_engine(monkeypatch):
    calls = _fake_engines(monkeypatch, {"mojeek": [_r("https://m.com")]})
    out = web_tools.web_search.invoke({"query": "q", "engine": "Mojeek"})
    assert out["engine"] == "mojeek"
    assert calls == ["mojeek"]


def test_all_merges_and_dedupes(monkeypatch):
    _fake_engines(monkeypatch, {
        "brave": [_r("https://a.com"), _r("https://b.com")],
        "duckduckgo": [_r("https://a.com/"), _r("https://c.com")],
    })
    out = web_tools.web_search.invoke({"query": "q", "engine": "all", "max_results": 10})
    links = [r["link"] for r in out["results"]]
    assert links == ["https://a.com", "https://b.com", "https://c.com"]
    assert out["results"][0]["engines"] == ["brave", "duckduckgo"]


def test_all_fail_reports_errors_and_is_not_cached(monkeypatch):
    _fake_engines(monkeypatch, {"brave": RuntimeError("429")})
    out = web_tools.web_search.invoke({"query": "q"})
    assert out["count"] == 0
    assert "429" in out["engines_tried"]["brave"]
    assert not web_tools._search_cache


def test_unknown_engine_rejected():
    out = web_tools.web_search.invoke({"query": "q", "engine": "bing"})
    assert "Unknown engine" in out["error"]


def test_engine_order_from_env(monkeypatch):
    monkeypatch.setenv("WEB_SEARCH_ENGINES", "mojeek, nope ,brave")
    assert web_tools._engine_order() == ["mojeek", "brave"]


def test_duckduckgo_falls_back_to_instant_answer(monkeypatch):
    def blocked(query, max_results, backend):
        raise RuntimeError("202 Ratelimit")

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "Heading": "Python",
                "AbstractText": "A programming language.",
                "AbstractURL": "https://en.wikipedia.org/wiki/Python",
                "RelatedTopics": [
                    {"Text": "CPython - reference implementation", "FirstURL": "https://duckduckgo.com/CPython"},
                    {"Name": "Group", "Topics": [
                        {"Text": "PyPy - fast Python", "FirstURL": "https://duckduckgo.com/PyPy"},
                    ]},
                ],
            }

    monkeypatch.setattr(web_tools, "_search_ddgs", blocked)
    monkeypatch.setattr(web_tools.requests, "get", lambda *a, **k: Resp())
    out = web_tools._search_engine("duckduckgo", "python", 5)
    assert [r["link"] for r in out] == [
        "https://en.wikipedia.org/wiki/Python",
        "https://duckduckgo.com/CPython",
        "https://duckduckgo.com/PyPy",
    ]
    assert out[1]["title"] == "CPython"


def test_brave_api_used_when_key_set(monkeypatch):
    monkeypatch.setenv("BRAVE_API_KEY", "test-key")
    seen = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"web": {"results": [{"title": "T", "description": "D", "url": "https://x.com"}]}}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen["url"], seen["headers"] = url, headers
        return Resp()

    monkeypatch.setattr(web_tools.requests, "get", fake_get)
    out = web_tools._search_engine("brave", "q", 3)
    assert out == [{"title": "T", "snippet": "D", "link": "https://x.com"}]
    assert seen["url"].startswith("https://api.search.brave.com/")
    assert seen["headers"]["X-Subscription-Token"] == "test-key"
