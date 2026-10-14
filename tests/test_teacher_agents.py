"""
Tests for teacher_agents — the Teacher-mode specialist agents.

Pure logic is tested directly; tools that would call an LLM get a stub via
the `fake_llm` fixture. Progress goes to a throwaway file (`isolated_progress`).
"""

import datetime as dt
import json

import pytest

from veronica.learning import english_teacher as et
from veronica.learning import teacher_agents as ta


@pytest.fixture
def fake_llm(monkeypatch):
    """Make generate_text return the given value (dict -> JSON, Exception -> raise)."""
    state = {"reply": None}

    def _generate(**kwargs):
        reply = state["reply"]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply) if isinstance(reply, dict) else reply

    monkeypatch.setattr(ta, "generate_text", _generate)

    def _set(reply):
        state["reply"] = reply

    return _set


# ---------------------------------------------------------------------------
# Pronunciation Coach
# ---------------------------------------------------------------------------

def test_read_aloud_perfect_match_ignores_case_and_punctuation():
    result = ta.compare_read_aloud("We value very warm weather.", "we value very warm weather")

    assert result["accuracy"] == 100
    assert result["substitutions"] == []
    assert result["missed_words"] == []


def test_read_aloud_flags_v_w_substitution():
    result = ta.compare_read_aloud("I want a vest", "I want a west")

    assert result["accuracy"] == 75
    assert result["substitutions"] == [{"expected": "vest", "heard": "west", "focus": "v_w"}]
    assert result["focus_areas"] == ["v_w"]


def test_read_aloud_reports_missed_and_extra_words():
    result = ta.compare_read_aloud("she asked him twice", "she um asked twice")

    assert "him" in result["missed_words"]
    assert "um" in result["extra_words"]


@pytest.mark.parametrize("expected,heard,focus", [
    ("thin", "tin", "th"),
    ("they", "day", "th"),
    ("think", "thing", None),       # same onset: not a TH problem
    ("zoo", "joo", "s_z"),
    ("ship", "sip", "s_sh"),
    ("sip", "ship", "s_sh"),
    ("asked", "ask", "ending_sounds"),
    ("costs", "cost", "ending_sounds"),
    ("table", "cable", None),
])
def test_guess_sound_issue(expected, heard, focus):
    assert ta._guess_sound_issue(expected, heard) == focus


def test_check_read_aloud_logs_mistakes_and_awards_xp(isolated_progress):
    out = ta.check_read_aloud.invoke({"target_sentence": "very good", "what_user_said": "wery good"})

    assert out["accuracy"] == 50
    assert out["xp_info"]["xp_earned"] == 10
    prog = et._load_progress()
    assert prog["mistakes"][0]["category"] == "pronunciation:v_w"
    assert prog["session_history"][-1]["type"] == "pronunciation"


def test_pronunciation_drill_targets_weakest_sound(isolated_progress):
    with et._lock:
        et._log_mistake("pronunciation:th", "tin", "thin")

    out = ta.get_pronunciation_drill.invoke({})

    assert out["focus"] == "th"


def test_pronunciation_drill_unknown_focus_falls_back(isolated_progress):
    out = ta.get_pronunciation_drill.invoke({"focus": "klingon"})

    assert out["focus"] in ta.PRONUNCIATION_DRILLS


# ---------------------------------------------------------------------------
# Fluency Analyst
# ---------------------------------------------------------------------------

def test_fluency_counts_fillers():
    result = ta.analyze_fluency_text("Um so basically I, like, work in sales, you know. Uh it is good.")

    assert result["fillers"]["um/uh"] == 2
    assert result["fillers"]["basically"] == 1
    assert result["fillers"]["like"] == 1
    assert result["fillers"]["you know"] == 1


def test_fluency_does_not_count_like_as_verb():
    result = ta.analyze_fluency_text("I like coffee and I would like some tea now please.")

    assert "like" not in result["fillers"]


@pytest.mark.parametrize("text,better", [
    ("We will discuss about the plan.", "discuss (no 'about')"),
    ("Please revert back by evening.", "reply / get back to you"),
    ("I have a doubt in this topic.", "have a question"),
    ("I am working here since 2 years.", "for N years"),
    ("Myself Rahul from Pune.", "I am ... / My name is ..."),
    ("I passed out from IIT in 2020.", "graduated from"),
    ("I am knowing the answer.", "know / understand / want ..."),
    ("Can we prepone the meeting?", "move earlier / bring forward"),
])
def test_fluency_detects_indianisms(text, better):
    result = ta.analyze_fluency_text(text)

    assert better in [i["better"] for i in result["indianisms"]]


def test_fluency_no_false_indianisms_on_standard_english():
    text = ("I have worked here for two years. Let's discuss the plan tomorrow morning. "
            "I have some doubts about the budget, and I graduated from IIT.")
    assert ta.analyze_fluency_text(text)["indianisms"] == []


def test_fluency_words_per_minute_and_pace_penalty():
    text = " ".join(["word"] * 50 + ["different", "words", "here"]) + "."
    fast = ta.analyze_fluency_text(text, duration_seconds=10)

    assert fast["words_per_minute"] == 318
    assert any("slow" in tip for tip in fast["tips"])


def test_fluency_clean_speech_scores_high():
    text = ("I joined the company two years ago as a backend developer. Since then I have built "
            "payment services, mentored two interns and reduced our deployment time by half.")
    result = ta.analyze_fluency_text(text, duration_seconds=12)

    assert result["score"] >= 90


def test_fluency_short_answer_is_capped():
    assert ta.analyze_fluency_text("Yes I am fine.")["score"] <= 60


def test_analyze_fluency_tool_logs_indianisms(isolated_progress):
    ta.analyze_fluency.invoke({"transcript": "We need to discuss about the release and revert back soon."})

    categories = {m["category"] for m in et._load_progress()["mistakes"]}
    assert categories == {"indianism"}


def test_speaking_topic_avoids_recent_repeats(isolated_progress):
    topics = {ta.get_speaking_topic.invoke({"kind": "describe"})["topic"] for _ in range(5)}

    assert len(topics) == 5  # the describe bank has exactly five topics


def test_speaking_topic_unknown_kind_defaults_to_jam(isolated_progress):
    assert ta.get_speaking_topic.invoke({"kind": "poetry"})["kind"] == "jam"


# ---------------------------------------------------------------------------
# Roleplay Partner
# ---------------------------------------------------------------------------

def test_start_roleplay_known_and_random():
    assert ta.start_roleplay.invoke({"scenario": "standup"})["scenario"] == "standup"
    assert ta.start_roleplay.invoke({})["scenario"] in ta.ROLEPLAY_SCENARIOS


def test_end_roleplay_uses_model_rubric(isolated_progress, fake_llm):
    fake_llm({
        "clarity": 8, "grammar": "6/10", "vocabulary": 7, "politeness": 9, "fluency": 7,
        "task_completion": 10, "best_line": "I'll make sure it's covered.",
        "upgrades": [{"you_said": "Give me leave.", "better": "Could I take leave?", "why": "Polite request"}],
        "tip": "Start with a softener.",
    })

    out = ta.end_roleplay.invoke({"scenario": "leave_request", "user_transcript": "Give me leave."})

    assert out["rubric"]["grammar"] == 6
    assert out["overall"] == 78
    prog = et._load_progress()
    assert prog["mistakes"][0]["corrected"] == "Could I take leave?"
    assert prog["session_history"][-1]["type"] == "roleplay"


def test_end_roleplay_survives_model_outage(isolated_progress, fake_llm):
    fake_llm(RuntimeError("all providers down"))

    out = ta.end_roleplay.invoke({"scenario": "standup", "user_transcript": "Yesterday I fixed the login bug."})

    assert "error" not in out
    assert 0 <= out["overall"] <= 100


# ---------------------------------------------------------------------------
# Vocabulary Trainer
# ---------------------------------------------------------------------------

def test_learned_words_become_due_cards(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))
    et._load_progress()["vocabulary"]["learned"] = ["Grateful", "articulate"]

    out = ta.review_vocabulary.invoke({})

    assert out["due_count"] == 2
    assert set(out["words"]) == {"Grateful", "articulate"}


def test_grade_card_moves_through_boxes(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))
    prog = et._load_progress()

    card = ta.grade_card(prog, "lucid", True)
    assert card["box"] == 2 and card["due"] == "2026-03-03"

    card = ta.grade_card(prog, "lucid", False)
    assert card["box"] == 1 and card["due"] == "2026-03-02"


def test_grade_card_masters_after_top_box(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))
    prog = et._load_progress()
    for _ in range(6):
        ta.grade_card(prog, "lucid", True)

    assert "lucid" in prog["vocabulary"]["mastered"]
    ta.grade_card(prog, "lucid", False)
    assert "lucid" not in prog["vocabulary"]["mastered"]


def test_grade_vocabulary_adds_new_word(isolated_progress):
    ta.grade_vocabulary.invoke({"word": "concise", "remembered": True})

    prog = et._load_progress()
    assert "concise" in prog["vocabulary"]["learned"]
    assert prog["srs"]["concise"]["box"] == 2


def test_cards_not_due_until_their_date(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))
    prog = et._load_progress()
    ta.grade_card(prog, "lucid", True)        # due 3 March

    frozen_today(dt.date(2026, 3, 2))
    assert ta.due_words(prog) == []
    frozen_today(dt.date(2026, 3, 3))
    assert [c["word"] for c in ta.due_words(prog)] == ["lucid"]


# ---------------------------------------------------------------------------
# Writing Coach
# ---------------------------------------------------------------------------

def test_improve_writing_logs_changes(isolated_progress, fake_llm):
    fake_llm({
        "improved": "Hi Ravi, could you share the report by Friday?",
        "changes": [{"original": "do the needful", "better": "share the report", "why": "Be specific"}],
        "tone_feedback": "A bit stiff.",
        "score": "62",
    })

    out = ta.improve_writing.invoke({"text": "Kindly do the needful."})

    assert out["score"] == 62
    assert et._load_progress()["mistakes"][0]["category"] == "writing"


def test_improve_writing_reports_outage(isolated_progress, fake_llm):
    fake_llm("not json at all")

    out = ta.improve_writing.invoke({"text": "Kindly do the needful."})

    assert "error" in out
    assert et._load_progress()["session_history"] == []


# ---------------------------------------------------------------------------
# Progress Coach
# ---------------------------------------------------------------------------

_SAMPLE = ("My name is Rahul and I work as a data analyst in Pune. Every day I clean data, build "
           "dashboards and explain the numbers to managers. I enjoy finding patterns, but presenting "
           "to senior people still makes me nervous, so I want to speak more confidently.")


def test_assess_level_from_model(isolated_progress, fake_llm):
    fake_llm({"cefr": "b1", "strengths": ["clear"], "gaps": ["range"], "focus_areas": ["vocabulary"],
              "comment": "Good base."})

    out = ta.assess_speaking_level.invoke({"speaking_sample": _SAMPLE})

    assert out["cefr"] == "B1"
    assert out["estimated_by"] == "model"
    assert et._load_progress()["cefr"]["level"] == "B1"


def test_assess_level_falls_back_to_metrics(isolated_progress, fake_llm):
    fake_llm({"cefr": "Z9"})

    out = ta.assess_speaking_level.invoke({"speaking_sample": _SAMPLE})

    assert out["cefr"] in ta.CEFR_LEVELS
    assert out["estimated_by"] == "metrics"


def test_assess_level_rejects_short_sample(isolated_progress):
    assert "error" in ta.assess_speaking_level.invoke({"speaking_sample": "I am fine."})


def test_mistake_journal_dedupes_and_counts(isolated_progress):
    with et._lock:
        et._log_mistake("tense", "She go home", "She goes home")
        et._log_mistake("tense", "she go home", "She goes home")
        et._log_mistake("tense", "Same", "same")          # not a real correction

    journal = et._load_progress()["mistakes"]
    assert len(journal) == 1
    assert journal[0]["count"] == 2


def test_review_my_mistakes_prefers_repeated_unreviewed(isolated_progress):
    with et._lock:
        et._log_mistake("tense", "a1", "b1")
        for _ in range(3):
            et._log_mistake("article", "a2", "b2")

    out = ta.review_my_mistakes.invoke({"limit": 1})

    assert out["mistakes"][0]["original"] == "a2"
    assert et._load_progress()["mistakes"][1]["reviewed"] == 1


def test_review_my_mistakes_empty_journal(isolated_progress):
    assert ta.review_my_mistakes.invoke({})["mistakes"] == []


def test_daily_plan_for_new_learner(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))

    plan = ta.build_daily_plan(et._load_progress())
    agents = [step["agent"] for step in plan]

    assert agents[0] == "pronunciation"
    assert "roleplay" in agents             # never done a roleplay
    assert "writing" in agents
    assert plan[-1]["tool"] == "assess_speaking_level"


def test_daily_plan_uses_due_words_and_mistakes(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 1))
    prog = et._load_progress()
    prog["vocabulary"]["learned"] = ["lucid"]
    ta._sync_srs(prog)
    et._log_mistake("pronunciation:v_w", "wery", "very")

    plan = ta.build_daily_plan(prog)
    tools = [step["tool"] for step in plan]

    assert plan[0]["args"]["focus"] == "v_w"
    assert "review_vocabulary" in tools
    assert "review_my_mistakes" in tools


def test_daily_plan_skips_recent_roleplay(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 5))
    prog = et._load_progress()
    prog["session_history"] = [{"type": "roleplay", "score": 80, "date": "2026-03-04"}]

    agents = [step["agent"] for step in ta.build_daily_plan(prog)]

    assert "roleplay" not in agents
    assert "fluency" in agents


def test_weekly_report_compares_weeks(isolated_progress, frozen_today):
    frozen_today(dt.date(2026, 3, 15))
    prog = et._load_progress()
    prog["session_history"] = [
        {"type": "grammar", "score": 60, "date": "2026-03-03"},     # last week
        {"type": "grammar", "score": 80, "date": "2026-03-10"},     # this week
        {"type": "roleplay", "score": 90, "date": "2026-03-14"},
        {"type": "roleplay", "score": 70, "date": "2026-03-14"},
    ]

    report = ta.build_weekly_report(prog)

    assert report["sessions"] == 3
    assert report["active_days"] == 2
    assert report["avg_score"] == 80.0
    assert report["trend"] == 20.0
    assert report["by_type"]["roleplay"] == {"sessions": 2, "avg_score": 80.0}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def test_every_tool_maps_to_a_ui_agent():
    names = {t.name for t in ta.TEACHER_LANGCHAIN_TOOLS}

    assert names == set(ta.TEACHER_TOOL_AGENTS)
    assert set(ta.TEACHER_TOOL_AGENTS.values()) == {
        "pronunciation", "fluency", "roleplay", "vocab", "writing", "coach",
    }


def test_execute_teacher_function_dispatch(isolated_progress):
    assert ta.execute_teacher_function("start_roleplay", {"scenario": "restaurant"})["scenario"] == "restaurant"
    assert "error" in ta.execute_teacher_function("nope", {})


def test_tools_have_no_name_clash_with_tutor():
    tutor = {t.name for t in et.ENGLISH_LANGCHAIN_TOOLS}
    assert tutor.isdisjoint(ta.TEACHER_TOOL_AGENTS)


def test_grammar_check_feeds_mistake_journal(isolated_progress, monkeypatch):
    monkeypatch.setattr(et, "check_grammar", lambda s: {
        "corrected": "She went to the party yesterday.", "is_correct": False, "score": 60,
        "errors": [{"error": "wrong past tense", "explanation": "Yesterday = past"}],
    })

    et.check_english_grammar.invoke({"sentence": "She go to the party yesterday."})

    entry = et._load_progress()["mistakes"][0]
    assert entry["category"] == "tense"
    assert entry["corrected"] == "She went to the party yesterday."
