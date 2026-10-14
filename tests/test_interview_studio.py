"""Interview Studio: agents, orchestration, review deck and HTTP API — all offline."""

import json
import threading
import urllib.request

import pytest

from veronica.interview import interview_studio as studio


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Isolated data dir + fake LLM/web/books so nothing leaves the machine."""
    monkeypatch.setattr(studio, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(studio, "_SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(studio, "_RESEARCH_DIR", tmp_path / "research")
    monkeypatch.setattr(studio, "_DECK_FILE", tmp_path / "deck.json")
    monkeypatch.setattr(studio, "_CV_DIR", tmp_path / "cv")
    monkeypatch.setattr(studio, "_ABOUT_ME", tmp_path / "about.md")
    monkeypatch.setattr(studio, "_fetch_page_text", lambda url, limit=6000: "")
    monkeypatch.setattr(studio, "_search_books", lambda q: [])
    monkeypatch.setattr(studio, "_list_books", lambda: [])
    monkeypatch.setattr(studio, "_web_search", lambda q, max_results=6: [
        {"title": "Acme ML interview questions - Glassdoor", "link": "https://g.example/acme",
         "snippet": "Explain attention."}])

    calls = {"llm": []}

    def fake_chat(prompt, system="", max_tokens=2048, temperature=None):
        calls["llm"].append(prompt)
        if "SOURCES:" in prompt:
            return json.dumps({"company_brief": "Acme builds rockets.", "process": ["Phone"],
                               "focus_areas": ["LLMs"], "questions": [
                                   {"question": "Explain attention.", "type": "technical",
                                    "topic": "attention", "source": 0},
                                   {"question": "Uncited, maybe invented?", "type": "technical",
                                    "source": 99}]})
        if "mock interview." in prompt and "Build a" in prompt:
            return "<think>plan</think>```json\n" + json.dumps([
                {"round": "technical", "topic": "attention", "question": "Explain attention.",
                 "difficulty": "easy", "real_index": 0, "expected_points": ["QKV"]},
                {"round": "behavioral", "topic": "conflict", "question": "Tell me about a conflict.",
                 "difficulty": "medium", "real_index": None, "expected_points": ["STAR"]},
            ]) + "\n```"
        if "CANDIDATE ANSWER" in prompt:
            good = "softmax" in prompt
            return json.dumps({
                "scores": {d: 9 if good else 5 for d in studio.DIMENSIONS},
                "overall": 90 if good else 50, "verdict": "strong" if good else "fair",
                "strengths": ["clear"], "gaps": [] if good else ["no example"],
                "ideal_answer": "Model answer.", "tip": "Use STAR.",
                "acknowledgement": "Thanks.",
                "follow_up": None if good else "Can you give a concrete example?"})
        if "TRANSCRIPT:" in prompt:
            return json.dumps({"summary": "Solid.", "hire_signal": "lean_hire",
                               "strengths": ["fundamentals"], "improvements": [
                                   {"area": "stories", "why": "vague", "how": "STAR drills"}],
                               "action_plan": [{"day": 1, "focus": "STAR", "tasks": ["x"]}],
                               "study_topics": ["STAR method"]})
        return "Think about queries, keys and values."

    monkeypatch.setattr(studio, "_chat", fake_chat)
    return calls


def test_extract_json_handles_fences_think_and_trailing_commas():
    assert studio.extract_json('<think>{"no": 1}</think> ok {"a": [1, 2,],}') == {"a": [1, 2]}
    assert studio.extract_json("```json\n[1, 2]\n```") == [1, 2]
    assert studio.extract_json('text {"s": "brace } inside"} tail') == {"s": "brace } inside"}
    assert studio.extract_json("nothing here") is None


def test_normalise_config_clamps_and_filters():
    cfg = studio.normalise_config({"rounds": ["coding", "bogus", "coding"], "num_questions": 99,
                                   "persona": "evil", "focus_skills": "python, , rag",
                                   "level": "god"})
    assert cfg["rounds"] == ["coding"]
    assert cfg["num_questions"] == 20
    assert cfg["persona"] == "neutral" and cfg["level"] == "mid"
    assert cfg["focus_skills"] == ["python", "rag"]


def test_full_interview_flow_with_followup_report_and_deck(sandbox):
    s = studio.create_session({"company": "Acme", "role": "ML Engineer", "mode": "practice",
                               "rounds": ["technical", "behavioral"], "num_questions": 3,
                               "use_resume": False}, background=False)
    assert s["status"] == "active"
    assert [q["question"] for q in s["research"]["questions"]] == ["Explain attention."]
    assert [p["origin"] for p in s["plan"]] == ["real", "generated"]
    assert s["plan"][0]["source_url"] == "https://g.example/acme"

    q = studio.current_question(s)
    assert q["question"] == "Explain attention." and not q["is_followup"]

    s = studio.submit_answer(s["id"], "Scaled dot product with softmax over keys.", 40,
                             background=False)
    assert s["turns"][-1]["evaluation"]["overall"] == 90
    assert s["cursor"] == 1 and s["pending_followup"] is None

    # A middling answer triggers exactly one follow-up.
    s = studio.submit_answer(s["id"], "We disagreed and talked.", background=False)
    q = studio.current_question(s)
    assert q["is_followup"] and "example" in q["question"]
    s = studio.submit_answer(s["id"], "Still vague.", background=False)

    assert s["status"] == "completed"
    r = s["report"]
    assert r["overall_score"] == round((90 + 50 + 50) / 3)
    assert r["hire_signal"] == "lean_hire"
    assert set(r["round_scores"]) == {"technical", "behavioral"}
    assert r["resources"]  # web study links for study_topics

    deck = studio.get_deck()
    assert {c["question"] for c in deck} == {"Tell me about a conflict.",
                                             "Can you give a concrete example?"}
    dash = studio.dashboard()
    assert dash["kpis"]["interviews"] == 1 and dash["kpis"]["review_due"] == 2
    assert studio.question_bank()[0]["question"] == "Explain attention."


def test_real_mode_hides_scores_and_plan_until_completed(sandbox):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3, "mode": "real",
                               "use_resume": False}, background=False)
    s = studio.submit_answer(s["id"], "softmax answer", background=False)
    view = studio.public_view(s)
    assert view["turns"][0]["evaluation"] == {"acknowledgement": "Thanks.", "hidden": True}
    assert "question" not in view["plan"][0]


def test_planner_falls_back_when_llm_offline(sandbox, monkeypatch):
    monkeypatch.setattr(studio, "_chat", lambda *a, **k: "[Error: All AI providers failed]")
    monkeypatch.setattr(studio, "_web_search", lambda *a, **k: [])
    s = studio.create_session({"rounds": ["intro", "coding"], "num_questions": 3,
                               "use_resume": False}, background=False)
    assert s["status"] == "active" and len(s["plan"]) == 2
    s = studio.submit_answer(s["id"], "some words here", background=False)
    ev = s["turns"][0]["evaluation"]
    assert ev["offline"] and 0 < ev["overall"] <= 55


def test_skip_and_blank_answers_score_zero(sandbox):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3,
                               "use_resume": False}, background=False)
    s = studio.skip_question(s["id"])
    assert s["turns"][0]["evaluation"]["overall"] == 0 and s["cursor"] == 1


def test_review_deck_sm2_schedule(sandbox):
    studio._save_deck([{"id": "c1", "question": "q", "ease": 2.5, "interval": 0, "reps": 0,
                        "due": "2000-01-01", "last_score": 30}])
    c = studio.grade_card("c1", 5)
    assert c["interval"] == 1 and c["reps"] == 1
    c = studio.grade_card("c1", 4)
    assert c["interval"] == 3
    c = studio.grade_card("c1", 1)
    assert c["reps"] == 0 and c["interval"] == 1 and c["ease"] >= 1.3
    assert studio.delete_card("c1") and studio.get_deck() == []


def test_session_ids_are_validated(sandbox):
    with pytest.raises(KeyError):
        studio.load_session("../../etc/passwd")


def test_http_api_roundtrip(sandbox):
    from veronica.interview import interview_api

    server = interview_api.make_server(port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(method, path, body=None, origin="http://localhost:8080"):
        req = urllib.request.Request(base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json",
                                              "Origin": origin})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read()), resp.headers
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read()), err.headers

    try:
        status, data, headers = call("GET", "/api/health")
        assert status == 200 and headers["Access-Control-Allow-Origin"] == "http://localhost:8080"
        assert call("POST", "/api/sessions", {}, origin="https://evil.example")[0] == 403
        assert call("GET", "/api/sessions/zzz")[0] == 404
        assert call("GET", "/api/dashboard")[1]["kpis"]["interviews"] == 0
        assert call("POST", "/api/review/nope/grade", {"quality": 3})[0] == 404
    finally:
        server.shutdown()


# --- review-pass regressions -------------------------------------------------

def test_llm_list_fields_given_as_strings_are_not_split_into_chars():
    ev = studio.EvaluatorAgent._normalise(
        {"scores": {}, "overall": 50, "strengths": "Clear structure", "gaps": None}, "x", [])
    assert ev["strengths"] == ["Clear structure"] and ev["gaps"] == []
    assert studio._as_index("3") == 3 and studio._as_index(2.0) == 2
    assert studio._as_index(True) is None and studio._as_index("x") is None


def test_failed_research_extraction_is_not_cached(sandbox, monkeypatch):
    monkeypatch.setattr(studio, "_chat", lambda *a, **k: "not json at all")
    cfg = studio.normalise_config({"company": "Acme"})
    res = studio.ResearchAgent().run(cfg, lambda m: None)
    assert res["questions"] == []
    assert not list((studio._RESEARCH_DIR).glob("*.json"))


def test_string_source_index_is_accepted(sandbox, monkeypatch):
    monkeypatch.setattr(studio, "_chat", lambda *a, **k: json.dumps(
        {"questions": [{"question": "Why Acme?", "type": "intro", "source": "0"}]}))
    res = studio.ResearchAgent().run(studio.normalise_config({"company": "Acme"}), lambda m: None)
    assert [q["question"] for q in res["questions"]] == ["Why Acme?"]


def test_deleted_session_is_not_resurrected_by_background_agent(sandbox):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3,
                               "use_resume": False}, background=False)
    stale = studio.load_session(s["id"])
    studio.delete_session(s["id"])
    with pytest.raises(studio.SessionDeleted):
        studio._log(stale, "evaluator", "late write")
    assert not studio._session_path(s["id"]).exists()


def test_end_is_refused_while_preparing(sandbox):
    s = studio.create_session({"use_resume": False}, background=False)
    s["status"], s["busy"] = "preparing", "preparing"
    studio.save_session(s)
    with pytest.raises(RuntimeError):
        studio.end_session(s["id"], background=False)


def test_failed_evaluation_keeps_the_answer_as_draft(sandbox, monkeypatch):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3,
                               "use_resume": False}, background=False)

    def boom(*a, **k):
        raise ValueError("provider exploded")

    monkeypatch.setattr(studio.EvaluatorAgent, "run", boom)
    s = studio.submit_answer(s["id"], "my long answer", background=False)
    assert s["turns"] == [] and s["busy"] is None and s["draft"] == "my long answer"


def test_interrupted_evaluation_is_resumed_on_startup(sandbox):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3,
                               "use_resume": False, "mode": "practice"}, background=False)
    # Simulate a crash right after the answer was recorded.
    s["busy"] = "evaluating"
    s["turns"].append({"plan_id": "q1", "question": s["plan"][0]["question"],
                       "round": "technical", "topic": "", "is_followup": False,
                       "answer": "softmax over keys", "answered_at": "", "duration_s": 5,
                       "evaluation": None})
    studio.save_session(s)
    assert studio.recover_interrupted() == 1
    for _ in range(50):
        s = studio.load_session(s["id"])
        if not s["busy"]:
            break
        threading.Event().wait(0.05)
    assert s["busy"] is None and s["turns"][0]["evaluation"]["overall"] == 90


def test_streak_survives_until_midnight(sandbox, monkeypatch):
    from datetime import date, timedelta
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    studio._ensure_dirs()
    studio._write_json(studio._session_path("a" * 12), {
        "id": "a" * 12, "created_at": yesterday + "T10:00:00", "config": {},
        "turns": [{"x": 1}], "status": "completed"})
    assert studio.dashboard()["kpis"]["streak_days"] == 1


def test_real_mode_hides_researched_questions(sandbox):
    s = studio.create_session({"company": "Acme", "rounds": ["technical"], "num_questions": 3,
                               "use_resume": False}, background=False)
    assert s["research"]["questions"]
    assert studio.public_view(s)["research"]["questions"] == []


def test_concurrent_reads_do_not_break_saves(sandbox):
    """Windows can't replace a file another thread has open; the UI polls constantly."""
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3,
                               "use_resume": False}, background=False)
    errors, stop = [], threading.Event()

    def reader():
        while not stop.is_set():
            try:
                studio.load_session(s["id"])
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

    readers = [threading.Thread(target=reader) for _ in range(4)]
    for t in readers:
        t.start()
    try:
        for n in range(150):
            s["hints_used"] = n
            studio.save_session(s)
    finally:
        stop.set()
        for t in readers:
            t.join()
    assert not errors and studio.load_session(s["id"])["hints_used"] == 149


def test_report_without_coach_reply_is_partial_and_regenerable(sandbox, monkeypatch):
    s = studio.create_session({"rounds": ["technical"], "num_questions": 3, "mode": "practice",
                               "use_resume": False}, background=False)
    real_chat = studio._chat
    monkeypatch.setattr(studio, "_chat", lambda p, *a, **k: "" if "TRANSCRIPT:" in p
                        else real_chat(p, *a, **k))
    for _ in range(3):
        if studio.load_session(s["id"])["status"] != "active":
            break
        s = studio.submit_answer(s["id"], "softmax answer", background=False)
    assert s["status"] == "completed" and s["report"]["partial"] is True
    monkeypatch.setattr(studio, "_chat", real_chat)
    s = studio.end_session(s["id"], background=False)
    assert s["report"]["partial"] is False and s["report"]["summary"] == "Solid."


def test_groq_wait_parsing_handles_minutes(monkeypatch):
    calls, slept = [], []

    class Client:
        class chat:  # noqa: N801
            class completions:  # noqa: N801
                @staticmethod
                def create(**kw):
                    calls.append(kw)
                    if len(calls) == 1:
                        raise RuntimeError("Error code: 429 - Please try again in 0m3.5s.")
                    return type("R", (), {"choices": [type("C", (), {"message": type(
                        "M", (), {"content": "ok"})()})()]})()

    from veronica.core import llm_router
    monkeypatch.setattr(llm_router, "get_groq_client", lambda: Client)
    monkeypatch.setattr(studio.time, "sleep", slept.append)
    assert studio._groq_chat("p", "", 100, 0.2) == "ok" and slept == [4.0]


def test_hire_signal_stays_within_one_level_of_the_score(sandbox, monkeypatch):
    monkeypatch.setattr(studio, "_chat", lambda *a, **k: json.dumps(
        {"summary": "x", "hire_signal": "strong_hire"}))
    ev = {"scores": {d: 3 for d in studio.DIMENSIONS}, "overall": 30, "verdict": "weak",
          "gaps": []}
    session = {"config": studio.normalise_config({"use_web": False, "use_books": False}),
               "turns": [{"question": "q", "round": "technical", "answer": "a",
                          "evaluation": ev}]}
    assert studio.CoachAgent().run(session, lambda m: None)["hire_signal"] == "lean_no_hire"
