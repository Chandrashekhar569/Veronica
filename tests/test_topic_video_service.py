"""Offline tests for topic videos (no LLM, no browser, no network)."""

import json

import pytest

from veronica.content import shorts_service as ss
from veronica.content import social_post_service as sp
from veronica.content import topic_video_service as tv

LESSON = {"title": "SQL INNER JOIN", "hook": "How do two tables talk?", "idea": "JOIN matches rows.",
          "steps": ["Pick tables", "Match keys"], "example": "SELECT * FROM a JOIN b ON a.id = b.id;",
          "example_output": "2 rows", "mistake": "Forgetting ON", "recap": "JOIN = match.",
          "hashtags": ["#sql", "dataskills"]}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(tv, "_DIR", tmp_path / "topic")
    monkeypatch.setattr(tv, "_STATE_PATH", tmp_path / "topic" / "state.json")
    monkeypatch.setattr(ss, "_SHORTS_DIR", tmp_path / "shorts")
    monkeypatch.setattr(ss, "_STATE_PATH", tmp_path / "shorts" / "state.json")
    monkeypatch.setattr(tv, "_start_worker", lambda job_id: None)


@pytest.mark.parametrize("topic,subject,expected", [
    ("SQL inner join", "", "SQL"),
    ("DAX measures", "", "Power BI"),
    ("groupby in pandas", "", "Pandas"),
    ("what is an LLM", "", "AI"),
    ("list comprehension", "python", "Python"),
])
def test_subject_detection(topic, subject, expected):
    assert tv._subject(topic, subject)[0] == expected


def test_slug_never_collides_with_hackerrank_problems():
    assert tv._slug("SQL: Inner JOIN!") == "topic-sql-inner-join"
    ss._set_progress("topic-sql-inner-join", notebook_url="https://x")
    assert ss._unfinished_slug(ss._state()) is None


def test_start_and_one_at_a_time():
    out = tv.make_topic_video.invoke({"topic": "SQL inner join"})
    assert out["status"] == "started" and out["subject"] == "SQL"
    assert tv.make_topic_video.invoke({"topic": "Pandas groupby"})["status"] == "busy"


def test_bad_platform_and_missing_topic():
    assert "error" in tv.make_topic_video.invoke({"topic": "x", "platforms": "tiktok"})
    assert "error" in tv.make_topic_video.invoke({"topic": " "})


def test_make_builds_video_and_never_posts(monkeypatch, tmp_path):
    calls = {}
    monkeypatch.setattr(tv, "write_lesson", lambda *a: LESSON)

    def fake_nb(problem, source, run_dir, fmt, slug, prompt=""):
        calls["prompt"] = prompt
        (run_dir / "notebooklm.mp4").write_bytes(b"v")

    monkeypatch.setattr(ss, "make_notebooklm_video", fake_nb)
    monkeypatch.setattr(ss, "_check_length", lambda raw, s: None)
    monkeypatch.setattr(ss, "make_vertical_short", lambda src, out, title, s: out.write_bytes(b"s") or out)

    def fake_thumb(problem, lesson, run_dir, prompt=""):
        (run_dir / "thumbnail.jpg").write_bytes(b"j")
        return run_dir / "thumbnail.jpg"

    monkeypatch.setattr(ss, "make_thumbnail", fake_thumb)
    monkeypatch.setattr(sp, "post_to_facebook", lambda *a, **k: pytest.fail("must not post"))

    tv.make_topic_video.invoke({"topic": "SQL inner join"})
    job = tv._load()["jobs"][-1]
    tv._make(job)
    job = tv._load()["jobs"][-1]
    assert job["status"] == "ready"
    assert job["title"] == "SQL INNER JOIN | SQL in 60 seconds"
    assert "#sql #dataskills" in job["description"]
    assert "SQL INNER JOIN" in calls["prompt"]

    # Posting it goes through the usual confirmation, with its own thumbnail.
    monkeypatch.setattr(sp, "_LOG_PATH", tmp_path / "log.json")
    monkeypatch.setattr(sp, "facebook_page_name", lambda page="": "A. cs tech")
    monkeypatch.setattr(sp, "_is_short", lambda v, m: True)
    out = sp.prepare_video_post.invoke({"video": "latest_video", "platforms": "facebook"})
    assert out["status"] == "needs_confirmation"
    assert out["title"] == "SQL INNER JOIN | SQL in 60 seconds"
    assert out["thumbnail"] == "thumbnail.jpg"
    sp._pending = None


def test_already_made_needs_force(monkeypatch):
    tv._save({"jobs": [{"id": "a", "topic": "SQL inner join", "slug": "topic-sql-inner-join",
                        "status": "ready", "title": "T", "video": "v.mp4"}]})
    assert tv.make_topic_video.invoke({"topic": "SQL inner join"})["status"] == "already_made"
    assert tv.make_topic_video.invoke({"topic": "SQL inner join", "force": True})["status"] == "started"


def test_source_file_is_used(tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("LEFT JOIN keeps all rows of the left table.", encoding="utf-8")
    tv.make_topic_video.invoke({"topic": "SQL left join", "source": str(notes)})
    assert "LEFT JOIN keeps" in (tv._DIR / "topic-sql-left-join" / "material.txt").read_text(encoding="utf-8")
    assert json.loads(tv._STATE_PATH.read_text(encoding="utf-8"))["jobs"][-1]["status"] == "queued"
