"""Offline tests for the daily YouTube Shorts pipeline (no network, no browser)."""

from datetime import date

import pytest

from veronica.content import shorts_service as s


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "_SHORTS_DIR", tmp_path)
    monkeypatch.setattr(s, "_STATE_PATH", tmp_path / "state.json")
    monkeypatch.setattr(s, "_CONFIG_PATH", tmp_path / "config.json")


def test_parse_samples_multiline():
    text = "Task\n\nSample Input 0\n\n3\n1 2 3\n\nSample Output 0\n\n6\n\nExplanation 0\n\n1+2+3"
    assert s._parse_samples(text) == [{"input": "3\n1 2 3\n", "expected": "6"}]


def test_run_tests_pass_and_fail(tmp_path):
    code = tmp_path / "solution.py"
    code.write_text("n = int(input())\nprint(n * 2)\n", encoding="utf-8")
    results = s._run_tests(code, [{"input": "4", "expected": "8"}, {"input": "4", "expected": "9"}])
    assert [r["passed"] for r in results] == [True, False]


def _case(passed, got="x", error=""):
    return {"passed": passed, "got": got, "error": error, "case": 0}


def test_accept_drops_wrong_model_expectations_when_samples_pass():
    # py-if-else: code right, model expected "Not Weird" for 5 and 21.
    results = [_case(True), _case(True)] + [_case(True)] * 4 + [_case(False), _case(False)]
    kept = s._accept_results(results, official=2)
    assert kept is not None and len(kept) == 6 and all(r["passed"] for r in kept)


def test_accept_rejects_failing_sample_crash_or_mostly_wrong():
    assert s._accept_results([_case(False), _case(True), _case(True)], official=1) is None
    assert s._accept_results([_case(True), _case(True), _case(False, got="", error="Traceback")], official=1) is None
    assert s._accept_results([_case(True)] + [_case(False)] * 3 + [_case(True)], official=1) is None
    assert s._accept_results([_case(True), _case(False)], official=0) is None


def test_extract_json_strips_fences_and_thinking():
    raw = '<think>hmm</think>```json\n{"code": "print(1)"}\n```'
    assert s._extract_json(raw) == {"code": "print(1)"}


def test_update_run_marks_problem_used_only_when_uploaded():
    run = {"date": date.today().isoformat(), "slug": "py-if-else", "status": "running"}
    s._update_run(run, status="failed")
    assert s._state()["used"] == []
    s._update_run(run, status="uploaded")
    state = s._state()
    assert state["used"] == ["py-if-else"]
    assert len(state["runs"]) == 1 and s._today_run(state)["status"] == "uploaded"


def test_youtube_title_fits_limit():
    title = s._yt_title({"name": "x" * 150})
    assert len(title) <= 100 and title.endswith("#shorts")


def test_configure_rejects_bad_visibility():
    assert "error" in s.configure_youtube_shorts.invoke({"visibility": "secret"})
    assert s.configure_youtube_shorts.invoke({"enabled": False, "visibility": "unlisted"})["visibility"] == "unlisted"
    assert s._config()["enabled"] is False


def test_seed_profile_copies_logins_but_not_caches_or_locks(tmp_path, monkeypatch):
    from veronica.integrations import browser_service as bs

    main = tmp_path / "main"
    (main / "Default" / "Cache").mkdir(parents=True)
    (main / "Default" / "Cookies").write_text("c")
    (main / "SingletonLock").write_text("x")
    monkeypatch.setattr(bs, "EDGE_USER_DATA", str(main))
    monkeypatch.setattr(s, "_SHORTS_PROFILE", tmp_path / "shorts")
    s._seed_profile()
    assert (tmp_path / "shorts" / "Default" / "Cookies").exists()
    assert not (tmp_path / "shorts" / "Default" / "Cache").exists()
    assert not (tmp_path / "shorts" / "SingletonLock").exists()


IF_ELSE = {
    "name": "Python If-Else",
    "statement": "<sub>Check [Tutorial](https://x) tab.</sub> **Task** Given an integer, $n$: "
                 r"if $n$ is odd, print `Weird`; $1 \le n \le 100$",
    "samples": [{"input": "3\n", "expected": "Weird"}],
}


def test_plain_strips_markdown_latex_and_tutorial_note():
    text = s._plain(IF_ELSE["statement"], 500)
    assert "Tutorial" not in text and "$" not in text and "`" not in text and "**" not in text
    assert "1 <= n <= 100" in text and "print Weird" in text


def test_video_prompt_states_the_exact_task_and_sample():
    prompt = s.video_prompt(IF_ELSE, 8)
    assert "'Python If-Else'" in prompt and "print Weird" in prompt
    assert "input '3' must print 'Weird'" in prompt
    assert "Do NOT give a general lesson" in prompt and "all 8 test cases PASS" in prompt


# ---------------------------------------------------------------------------
# No duplicate notebooks / videos / uploads
# ---------------------------------------------------------------------------

class _FakeSess:
    def __init__(self):
        self.url = "https://notebook.google.com/"

        class _Page:
            pass

        self._page = _Page()
        self._page.url = self.url

    def submit(self, fn):
        return fn()


class _FakeCatcher:
    def __init__(self, sess):
        self.downloads = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def save_video(self, target):
        target.write_bytes(b"video")
        return target


@pytest.fixture
def fake_notebook(monkeypatch):
    """Gemini Notebook replaced by recorders; returns (calls, sess, set_answer)."""
    sess = _FakeSess()
    calls = []
    answer = {"text": "DOWNLOADED"}

    def _goto(_sess, url):
        calls.append(("goto", url))
        sess._page.url = url

    def _new(_sess):
        calls.append(("new_notebook", None))
        sess._page.url = "https://notebook.google.com/notebook/abc123"

    def _start_video(_sess, prompt, fmt, source):
        # The flag must already be saved when Generate is clicked.
        calls.append(("start_video", s._progress("py-if-else").get("video_started_at")))
        return answer.get("button", "Generate")

    def _agent(task, source, prompt, max_steps=25):
        calls.append(("agent", task[:30]))
        return {"status": "done", "answer": answer["text"]}

    monkeypatch.setattr(s, "_get_browser", lambda: sess)
    monkeypatch.setattr(s, "_goto", _goto)
    monkeypatch.setattr(s, "_det_new_notebook", _new)
    monkeypatch.setattr(s, "_det_add_copied_text", lambda _s, src: calls.append(("add_source", None)))
    monkeypatch.setattr(s, "_start_video_steps", _start_video)
    monkeypatch.setattr(s, "_nb_agent", _agent)
    monkeypatch.setattr(s, "_pending_video", lambda _s: None)
    monkeypatch.setattr(s, "_DownloadCatcher", _FakeCatcher)
    monkeypatch.setattr(s, "_VIDEO_POLL_S", 0)
    return calls, sess, lambda text, **kw: answer.update(text=text, **kw)


def test_fresh_run_records_each_step_before_doing_it(fake_notebook, tmp_path):
    calls, _sess, _ = fake_notebook
    out = s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")

    assert out.exists()
    kinds = [c[0] for c in calls]
    assert kinds[:4] == ["goto", "new_notebook", "add_source", "start_video"]
    assert calls[3][1], "video_started_at must be saved before Generate is clicked"
    prog = s._progress("py-if-else")
    assert prog["notebook_url"].endswith("/notebook/abc123") and prog["source_added"] is True
    assert prog["video_attempts"] == 1


def test_retry_reopens_same_notebook_and_never_generates_again(fake_notebook, tmp_path):
    calls, _sess, _ = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123",
                    source_added=True, video_started_at="2026-10-08T00:02:40", video_attempts=1)

    s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")

    kinds = [c[0] for c in calls]
    assert kinds[0] == "goto" and calls[0][1].endswith("/notebook/abc123")
    assert "new_notebook" not in kinds and "add_source" not in kinds and "start_video" not in kinds
    assert s._progress("py-if-else")["video_attempts"] == 1


def test_no_video_found_allows_exactly_one_new_start(fake_notebook, tmp_path):
    _calls, _sess, set_answer = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123",
                    source_added=True, video_started_at="2026-10-08T00:02:40", video_attempts=1)
    set_answer("NONE")
    with pytest.raises(RuntimeError):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    assert "video_started_at" not in s._progress("py-if-else")

    # Second video allowed, a third is not.
    set_answer("DOWNLOADED")
    s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    s._set_progress("py-if-else", video_started_at=None)
    with pytest.raises(s._NeedsUser):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")


def test_deleted_notebook_starts_over_instead_of_failing(fake_notebook, tmp_path, monkeypatch):
    calls, sess, _ = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/gone",
                    source_added=True, video_started_at="x", video_attempts=1)
    real_goto = s._goto

    def _goto(_s, url):  # the deleted notebook redirects to the home page
        real_goto(_s, url)
        if url.endswith("/gone"):
            sess._page.url = "https://notebook.google.com/"

    monkeypatch.setattr(s, "_goto", _goto)
    s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    assert ("new_notebook", None) in calls and s._progress("py-if-else")["notebook_url"].endswith("/abc123")


def test_placeholder_creating_url_is_never_reopened(fake_notebook, tmp_path):
    calls, _sess, _ = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/creating",
                    source_added=True, video_started_at="x", video_attempts=2)
    s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    assert not any(c == ("goto", "https://notebook.google.com/notebook/creating") for c in calls)
    assert ("new_notebook", None) in calls
    prog = s._progress("py-if-else")
    assert prog["notebook_url"].endswith("/abc123") and prog["video_attempts"] == 1


def test_failure_before_generate_does_not_count_as_a_video(fake_notebook, tmp_path, monkeypatch):
    _calls, _sess, _ = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123?addSource=true",
                    source_added=True)

    def _fail(*_a):
        raise s._VideoNotStarted("Could not select the 'Short' video format.")

    monkeypatch.setattr(s, "_start_video_steps", _fail)
    with pytest.raises(s._VideoNotStarted):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    prog = s._progress("py-if-else")
    assert "video_started_at" not in prog and "video_attempts" not in prog
    assert ("goto", "https://notebook.google.com/notebook/abc123") in _calls


def test_real_notebook_url_check():
    assert s._is_real_notebook_url("https://notebook.google.com/notebook/abc123")
    assert not s._is_real_notebook_url("https://notebook.google.com/notebook/creating")
    assert not s._is_real_notebook_url("https://notebook.google.com/")


def test_upload_is_never_repeated(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "_get_browser", lambda: pytest.fail("must not open the browser"))
    s._set_progress("py-if-else", uploaded_url="https://youtube.com/shorts/xyz", publish_verified=True)
    assert s.upload_to_youtube(tmp_path / "v.mp4", "t", "d", {}, "py-if-else") == "https://youtube.com/shorts/xyz"


def test_started_upload_left_as_draft_is_published_not_reuploaded(monkeypatch, tmp_path):
    published = []
    monkeypatch.setattr(s, "_get_browser", lambda: object())
    monkeypatch.setattr(s, "_studio_row", lambda sess, cfg, title: {"visibility": "Draft", "draft": True})
    monkeypatch.setattr(s, "_publish_draft", lambda sess, cfg, title, vis, thumb: published.append(vis) or "https://youtube.com/shorts/new")
    monkeypatch.setattr(s, "_confirm_published", lambda *a: None)
    s._set_progress("py-if-else", upload_started_at="2026-10-08T10:00:00")

    assert s.upload_to_youtube(tmp_path / "v.mp4", "t", "d", {}, "py-if-else") == "https://youtube.com/shorts/new"
    assert published == ["PUBLIC"]
    assert s._progress("py-if-else")["publish_verified"] is True


def test_started_upload_missing_from_studio_needs_user(monkeypatch, tmp_path):
    monkeypatch.setattr(s, "_get_browser", lambda: object())
    monkeypatch.setattr(s, "_studio_row", lambda sess, cfg, title: None)
    s._set_progress("py-if-else", upload_started_at="2026-10-08T10:00:00")
    with pytest.raises(s._NeedsUser):
        s.upload_to_youtube(tmp_path / "v.mp4", "t", "d", {}, "py-if-else")


def test_unverified_upload_makes_the_scheduler_run():
    assert s._has_unverified_uploads({"progress": {"a": {"uploaded_url": "u"}}})
    assert not s._has_unverified_uploads({"progress": {"a": {"uploaded_url": "u", "publish_verified": True}}})
    assert not s._has_unverified_uploads({"progress": {"a": {"uploaded_url": "u", "publish_attempts": 3}}})


def test_unfinished_problem_is_resumed_before_a_new_one():
    state = {"used": ["py-hello-world"], "progress": {"py-hello-world": {"uploaded_url": "u"},
                                                       "py-if-else": {"notebook_url": "n"}}}
    assert s._unfinished_slug(state) == "py-if-else"
    assert s._unfinished_slug({"used": [], "progress": {}}) is None


def test_problem_dir_folds_in_old_per_day_folders(tmp_path):
    old = tmp_path / "2026-10-07-py-if-else"
    old.mkdir()
    (old / "lesson.json").write_text("{}")
    folder = s._problem_dir("py-if-else")
    assert folder == tmp_path / "py-if-else" and (folder / "lesson.json").exists()


def test_process_lock_allows_one_holder(tmp_path):
    first, second = s._ProcessLock(tmp_path / "x.lock"), s._ProcessLock(tmp_path / "x.lock")
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_generate_later_queues_and_hourly_check_resumes_same_video(fake_notebook, tmp_path, monkeypatch):
    calls, _sess, set_answer = fake_notebook
    monkeypatch.setattr(s, "_QUEUED_CHECK_S", 0)
    set_answer("NOT_READY", button="Generate later")
    with pytest.raises(s._VideoPending):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    prog = s._progress("py-if-else")
    assert prog["generate_mode"] == "later" and prog["video_started_at"]

    # Next hourly check: same notebook, no new video, downloads when ready.
    calls.clear()
    set_answer("DOWNLOADED")
    assert s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else").exists()
    assert "start_video" not in [c[0] for c in calls]


def test_scheduled_video_in_reopened_notebook_is_adopted_not_regenerated(fake_notebook, tmp_path, monkeypatch):
    # state.json lost the record (crash / wrong 'NONE'), but the notebook shows "Scheduled for after 4am".
    calls, _sess, set_answer = fake_notebook
    monkeypatch.setattr(s, "_QUEUED_CHECK_S", 0)
    monkeypatch.setattr(s, "_pending_video", lambda _s: "later")
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123",
                    source_added=True, video_attempts=1)
    set_answer("NOT_READY")
    with pytest.raises(s._VideoPending):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    assert "start_video" not in [c[0] for c in calls]
    prog = s._progress("py-if-else")
    assert prog["generate_mode"] == "later" and prog["video_started_at"] and prog["video_attempts"] == 1


def test_ready_video_found_by_agent_is_adopted(fake_notebook, tmp_path):
    calls, _sess, set_answer = fake_notebook
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123", source_added=True)
    set_answer("EXISTS DOWNLOADED")  # the fake agent gives the same answer to both questions
    assert s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else").exists()
    assert "start_video" not in [c[0] for c in calls]


def test_agent_none_does_not_clear_a_scheduled_video(fake_notebook, tmp_path, monkeypatch):
    _calls, _sess, set_answer = fake_notebook
    started = s.datetime.now().isoformat(timespec="seconds")
    monkeypatch.setattr(s, "_QUEUED_CHECK_S", 0)
    monkeypatch.setattr(s, "_pending_video", lambda _s: "later")
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123", source_added=True,
                    video_started_at=started, video_attempts=1, generate_mode="later")
    set_answer("NONE")
    with pytest.raises(s._VideoPending):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    assert s._progress("py-if-else")["video_started_at"] == started


def test_video_waiting_too_long_asks_boss(fake_notebook, tmp_path, monkeypatch):
    _calls, _sess, set_answer = fake_notebook
    monkeypatch.setattr(s, "_QUEUED_CHECK_S", 0)
    s._set_progress("py-if-else", notebook_url="https://notebook.google.com/notebook/abc123", source_added=True,
                    video_started_at="2026-01-01T00:00:00", video_attempts=1, generate_mode="later")
    set_answer("NOT_READY")
    with pytest.raises(s._NeedsUser):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")


# ---------------------------------------------------------------------------
# "Generate later": save the scheduled time, close the browser, come back then
# ---------------------------------------------------------------------------

def test_parse_scheduled_time():
    from datetime import datetime

    now = datetime(2026, 10, 12, 22, 30)
    assert s.parse_scheduled_time("Scheduled for after 4am", now) == datetime(2026, 10, 13, 4, 10)
    assert s.parse_scheduled_time("Scheduled for after 11:30 PM", now) == datetime(2026, 10, 12, 23, 40)
    assert s.parse_scheduled_time("Scheduled for 06:15", now) == datetime(2026, 10, 13, 6, 25)
    assert s.parse_scheduled_time("Scheduled for tomorrow 11 pm", now) == datetime(2026, 10, 13, 23, 10)
    assert s.parse_scheduled_time("Scheduled for 13 Oct", now) is None
    assert s.parse_scheduled_time("", now) is None


def test_generate_later_saves_schedule_and_stops_without_waiting(fake_notebook, tmp_path, monkeypatch):
    calls, _sess, set_answer = fake_notebook
    monkeypatch.setattr(s, "_QUEUED_CHECK_S", 3600)  # must not be waited for
    monkeypatch.setattr(s, "_pending_video", lambda _s: "later")
    monkeypatch.setattr(s, "_scheduled_text", lambda _s: "Scheduled for after 4am")
    set_answer("NOT_READY", button="Generate later")
    with pytest.raises(s._VideoPending, match="Browser closed"):
        s.make_notebooklm_video(IF_ELSE | {"slug": "py-if-else"}, "SOURCE", tmp_path, "short", "py-if-else")
    prog = s._progress("py-if-else")
    assert prog["generate_mode"] == "later" and prog["video_schedule_text"] == "Scheduled for after 4am"
    assert s._ready_after(prog).hour == 4
    assert not any(c[0] == "agent" for c in calls), "no vision-agent polling while it is only scheduled"


def test_scheduler_wakes_at_the_scheduled_time():
    from datetime import datetime

    now = datetime(2026, 10, 13, 3, 50)
    state = {"used": [], "progress": {"py-if-else": {"video_ready_after": "2026-10-13T04:10:00"}}}
    assert s._next_check_s(state, now) == 20 * 60 + 5
    state["progress"]["py-if-else"]["video_ready_after"] = "2026-10-13T09:00:00"
    assert s._next_check_s(state, now) == s._CHECK_INTERVAL_S
    state["used"].append("py-if-else")
    state["progress"]["py-if-else"]["video_ready_after"] = "2026-10-13T04:00:00"
    assert s._next_check_s(state, now) == s._CHECK_INTERVAL_S
