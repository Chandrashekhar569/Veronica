"""Offline tests for the Content Autopilot, Story Vault and growth agent (no network, no browser)."""

import json

import pytest

from veronica.content import content_autopilot as ap
from veronica.content import growth_agent as ga
from veronica.content import shorts_service as ss
from veronica.content import story_vault_service as sv


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "_CONFIG_PATH", tmp_path / "ap" / "config.json")
    monkeypatch.setattr(ap, "_STATE_PATH", tmp_path / "ap" / "state.json")
    monkeypatch.setattr(ga, "_DIR", tmp_path / "growth")
    monkeypatch.setattr(ga, "_SNAP_DIR", tmp_path / "growth" / "snapshots")
    monkeypatch.setattr(ga, "_STRATEGY_PATH", tmp_path / "growth" / "strategy.json")
    monkeypatch.setattr(ga, "MEM_ROOT", tmp_path / "growth" / "memories")
    monkeypatch.setattr(sv, "_DIR", tmp_path / "sv")
    monkeypatch.setattr(sv, "_STATE_PATH", tmp_path / "sv" / "state.json")
    monkeypatch.setattr(ss, "_SHORTS_DIR", tmp_path / "shorts")
    monkeypatch.setattr(ss, "_STATE_PATH", tmp_path / "shorts" / "state.json")
    monkeypatch.setattr(ss, "_CONFIG_PATH", tmp_path / "shorts" / "config.json")


def test_videos_are_hindi_with_happy_female_voice():
    note = ss.style_note("hackerrank")
    assert "Hindi" in note and "woman" in note and "happy" in note


def test_style_note_includes_learned_rules():
    ga._save_strategy({"content_rules": {"story": ["Start with a question in the first 2 seconds"]}})
    assert "first 2 seconds" in ss.style_note("story")
    assert "first 2 seconds" not in ss.style_note("hackerrank")


def test_story_themes_follow_strategy_priority():
    ga._save_strategy({"story_theme_priority": ["unsolved"]})
    assert "unsolved" in ga.preferred_story_themes(sv.THEMES)[0]


def test_unfinished_slug_ignores_story_and_topic_videos():
    state = {"used": [], "progress": {"story-20261014-x": {"notebook_url": "u"},
                                      "topic-y": {"notebook_url": "u"}, "py-loops": {"notebook_url": "u"}}}
    assert ss._unfinished_slug(state) == "py-loops"


def test_queue_next_problem_skips_when_one_is_pending(monkeypatch):
    ss._save_json(ss._STATE_PATH, {"used": [], "runs": [], "progress": {"py-loops": {"notebook_url": "u"}}})
    monkeypatch.setattr(ss, "pick_next_problem", lambda used: pytest.fail("must not pick another problem"))
    assert ss.queue_next_problem()["status"] == "already_queued"


def test_kpis_compute_change_between_snapshots():
    ga._SNAP_DIR.mkdir(parents=True)
    for day, views in (("2026-10-01", 100), ("2026-10-02", 250)):
        snap = {"youtube": {"channel": {"subscriberCount": "10"},
                            "totals": {"views": views, "likes": 5, "comments": 3, "shares": 2,
                                       "estimatedMinutesWatched": 120}}}
        (ga._SNAP_DIR / f"{day}.json").write_text(json.dumps(snap), encoding="utf-8")
    k = ga.kpis()["youtube"]
    assert k["views"] == {"value": 250.0, "change": 150.0}
    assert k["engagement_rate"]["value"] == 4.0
    assert k["watch_hours"]["value"] == 2.0


def test_save_strategy_tool_validates_and_keeps_history():
    assert ga.save_strategy.invoke({"strategy_json": "not json"}).startswith("ERROR")
    good = {"summary": "s", "insights": [], "actions": [], "content_rules": {}}
    assert ga.save_strategy.invoke({"strategy_json": json.dumps(good)}) == "Saved."
    assert ga.save_strategy.invoke({"strategy_json": json.dumps(good)}) == "Saved."
    assert len(list((ga._DIR / "strategy_history").glob("*.json"))) == 1


def test_run_cycle_runs_enabled_steps_in_order_once_per_day(monkeypatch):
    calls = []
    monkeypatch.setattr(ap, "_RUNNERS", {s["id"]: (lambda sid=s["id"]: calls.append(sid) or {"status": "done"})
                                         for s in ap.STEPS})
    ap.set_config(steps={"story_queue": False})
    ap.run_cycle()
    assert calls == ["hackerrank_post", "story_post", "hackerrank_queue", "growth"]
    ap.run_cycle()  # all done today: nothing runs again
    assert len(calls) == 4
    ap.run_cycle(only="growth")  # a manual run always runs
    assert calls[-1] == "growth" and len(calls) == 5


def test_failed_step_does_not_stop_the_chain(monkeypatch):
    def boom():
        raise RuntimeError("token expired")

    runners = {s["id"]: (lambda: {"status": "done"}) for s in ap.STEPS}
    runners["hackerrank_post"] = boom
    monkeypatch.setattr(ap, "_RUNNERS", runners)
    res = ap.run_cycle()["results"]
    assert res["hackerrank_post"]["status"] == "failed" and "token expired" in res["hackerrank_post"]["summary"]
    assert res["growth"]["status"] == "done"


def test_story_caption_has_brand_tag():
    cap = sv._caption({"caption": "Kya aap jaante ho?", "hashtags": ["horror", "#india"]})
    assert "#TheStoryVault" in cap and "#horror" in cap


def test_youtube_video_id_parsing():
    from veronica.integrations.youtube_api import video_id_from_link

    assert video_id_from_link("https://youtube.com/shorts/wBwTlcn2k0A") == "wBwTlcn2k0A"
    assert video_id_from_link("https://www.youtube.com/watch?v=wBwTlcn2k0A&t=1") == "wBwTlcn2k0A"
    assert video_id_from_link("uploaded (link not captured)") is None
