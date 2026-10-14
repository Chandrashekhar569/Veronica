"""
Tests for english_teacher progress tracking — XP, levels, streaks, history.

All tests run against a throwaway progress file (see the `isolated_progress`
fixture) so the user's real data/english_progress.json is never touched.
"""

import datetime as dt
import json

import pytest

from veronica.learning import english_teacher as et


# ---------------------------------------------------------------------------
# Progress loading / persistence
# ---------------------------------------------------------------------------

def test_load_progress_creates_defaults_when_absent(isolated_progress):
    prog = et._load_progress()

    assert prog["level"] == "beginner"
    assert prog["xp"] == 0
    assert prog["streak_days"] == 0
    assert isolated_progress.exists(), "defaults should be persisted immediately"


def test_load_progress_backfills_missing_keys(write_progress):
    """An old progress file missing newer keys must not crash the module."""
    write_progress({"level": "beginner", "xp": 120})

    prog = et._load_progress()

    assert prog["xp"] == 120
    for key in et._DEFAULT_PROGRESS:
        assert key in prog, f"missing key not back-filled: {key}"


def test_load_progress_recovers_from_corrupt_file(isolated_progress):
    isolated_progress.write_text("{not json at all", encoding="utf-8")
    et._progress = None

    prog = et._load_progress()

    assert prog["xp"] == 0
    assert prog["level"] == "beginner"


def test_default_progress_is_not_shared_between_loads(isolated_progress):
    """
    _DEFAULT_PROGRESS holds nested mutables. If it were handed out by
    reference, learned vocabulary would leak into the module-level default
    and persist across resets.
    """
    prog = et._load_progress()
    prog["vocabulary"]["learned"].append("ephemeral")

    assert et._DEFAULT_PROGRESS["vocabulary"]["learned"] == []


# ---------------------------------------------------------------------------
# XP and level progression
# ---------------------------------------------------------------------------

def test_award_xp_accumulates(isolated_progress):
    et._award_xp(10)
    info = et._award_xp(15)

    assert info["total_xp"] == 25
    assert info["xp_earned"] == 15


def test_award_xp_stays_beginner_below_threshold(isolated_progress):
    info = et._award_xp(499)

    assert info["level"] == "beginner"
    assert info["leveled_up"] is False
    assert info["xp_to_next_level"] == 1


def test_award_xp_promotes_to_intermediate_at_threshold(isolated_progress):
    """500 XP is the inclusive lower bound of 'intermediate'."""
    info = et._award_xp(500)

    assert info["level"] == "intermediate"
    assert info["leveled_up"] is True
    assert info["xp_to_next_level"] == 1500


def test_award_xp_promotes_to_advanced_at_threshold(isolated_progress):
    info = et._award_xp(2000)

    assert info["level"] == "advanced"
    assert info["leveled_up"] is True
    assert info["xp_to_next_level"] == 0, "advanced is the terminal level"


def test_award_xp_leveled_up_false_within_same_level(isolated_progress):
    et._award_xp(600)          # -> intermediate
    info = et._award_xp(100)   # still intermediate

    assert info["level"] == "intermediate"
    assert info["leveled_up"] is False


def test_level_thresholds_are_contiguous_and_ordered():
    """No XP value may fall into a gap between levels or into two levels."""
    bounds = list(et._LEVEL_THRESHOLDS.values())
    for (_, prev_max), (next_min, _) in zip(bounds, bounds[1:]):
        assert prev_max == next_min, "level bands must be contiguous"
    assert bounds[0][0] == 0
    assert bounds[-1][1] == float("inf")


@pytest.mark.parametrize(
    "xp,expected",
    [(0, "beginner"), (250, "beginner"), (499, "beginner"),
     (500, "intermediate"), (1999, "intermediate"),
     (2000, "advanced"), (99999, "advanced")],
)
def test_level_for_xp_boundaries(isolated_progress, xp, expected):
    assert et._award_xp(xp)["level"] == expected


# ---------------------------------------------------------------------------
# Streak tracking
# ---------------------------------------------------------------------------

def test_streak_starts_at_one_on_first_session(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 1, 15))

    et._update_streak()

    assert et._load_progress()["streak_days"] == 1
    assert et._load_progress()["last_session_date"] == "2026-01-15"


def test_streak_does_not_double_count_same_day(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 1, 15))
    et._update_streak()
    et._update_streak()
    et._update_streak()

    assert et._load_progress()["streak_days"] == 1


def test_streak_increments_on_consecutive_days(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 1, 15))
    et._update_streak()
    frozen_today(dt.date(2026, 1, 16))
    et._update_streak()
    frozen_today(dt.date(2026, 1, 17))
    et._update_streak()

    assert et._load_progress()["streak_days"] == 3


def test_streak_resets_after_a_missed_day(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 1, 15))
    et._update_streak()
    frozen_today(dt.date(2026, 1, 16))
    et._update_streak()
    assert et._load_progress()["streak_days"] == 2

    frozen_today(dt.date(2026, 1, 20))  # four days missed
    et._update_streak()

    assert et._load_progress()["streak_days"] == 1


def test_streak_survives_corrupt_last_session_date(write_progress, frozen_today):
    write_progress({"streak_days": 9, "last_session_date": "not-a-date"})
    frozen_today(dt.date(2026, 1, 15))

    et._update_streak()

    assert et._load_progress()["streak_days"] == 1
    assert et._load_progress()["last_session_date"] == "2026-01-15"


# ---------------------------------------------------------------------------
# Session history
# ---------------------------------------------------------------------------

def test_record_session_appends_and_counts(isolated_progress):
    et._record_session("grammar", 80, "past tense")
    et._record_session("vocabulary", 100, "serendipity")

    prog = et._load_progress()
    assert prog["total_sessions"] == 2
    assert len(prog["session_history"]) == 2
    assert prog["session_history"][-1]["type"] == "vocabulary"
    assert prog["session_history"][-1]["score"] == 100


def test_record_session_history_is_capped_at_100(isolated_progress):
    for i in range(150):
        et._record_session("grammar", i % 101)

    prog = et._load_progress()
    assert len(prog["session_history"]) == 100
    assert prog["total_sessions"] == 150, "the counter must keep the true total"
    assert prog["session_history"][-1]["score"] == 149 % 101


# ---------------------------------------------------------------------------
# Input validation on the public tool
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_score", [-1, 101, 1000])
def test_update_session_rejects_out_of_range_score(isolated_progress, bad_score):
    result = et.update_english_session.func("grammar", bad_score)

    assert "error" in result
    assert str(bad_score) in result["error"]


def test_update_session_rejects_unknown_session_type(isolated_progress):
    result = et.update_english_session.func("interpretive_dance", 50)

    assert "error" in result
    # The spoken summary must name the offending value, not just say "invalid".
    assert "interpretive_dance" in result["summary"]


def test_update_session_accepts_valid_input(isolated_progress):
    result = et.update_english_session.func("grammar", 90)

    assert "error" not in result
    assert et._load_progress()["total_sessions"] == 1


def test_update_session_persists_to_disk(isolated_progress):
    et.update_english_session.func("conversation", 75)

    on_disk = json.loads(isolated_progress.read_text(encoding="utf-8"))
    assert on_disk["total_sessions"] == 1
    assert on_disk["xp"] > 0
