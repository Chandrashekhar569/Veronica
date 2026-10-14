"""
English Speaking Coach service for Veronica AI.

Provides interactive English lessons (vocabulary, grammar, conversation),
grammar checking, answer evaluation, vocabulary generation, and XP-based
progress tracking with streak support.  All progress is persisted to
D:\\Veronica\\data\\english_progress.json.
"""

import json
import logging
import re
import threading
from datetime import date, datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any

from veronica.integrations.hf_service import (
    check_grammar,
    evaluate_answer,
    generate_text,
    generate_vocabulary_word,
)
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_PROJECT_DIR = PROJECT_ROOT
_DATA_DIR = _PROJECT_DIR / "data"
_PROGRESS_PATH = _DATA_DIR / "english_progress.json"

# Level thresholds (XP) - used consistently for level calculation
_LEVEL_THRESHOLDS = {
    "beginner": (0, 500),
    "intermediate": (500, 2000),
    "advanced": (2000, float("inf")),
}

# XP awards - balanced for progression
_XP_VOCABULARY = 10
_XP_GRAMMAR = 15
_XP_CONVERSATION = 25
_XP_PERFECT_BONUS = 25

# Error categories for weak area tracking
_ERROR_CATEGORIES = {
    "tense": ["tense", "verb form", "past", "present", "future"],
    "article": ["article", "a ", "an ", "the "],
    "preposition": ["preposition", "in ", "on ", "at ", "to ", "for "],
    "subject_verb_agreement": ["agreement", "singular", "plural"],
    "word_order": ["word order", "syntax"],
    "spelling": ["spelling", "misspell"],
    "punctuation": ["punctuation", "comma", "period"],
    "pronoun": ["pronoun", "he ", "she ", "it ", "they "],
}

# ---------------------------------------------------------------------------
# Progress persistence (lazy-loaded singleton)
# ---------------------------------------------------------------------------

_progress: dict | None = None

_DEFAULT_PROGRESS: dict[str, Any] = {
    "level": "beginner",
    "xp": 0,
    "xp_to_next_level": 500,
    "total_sessions": 0,
    "streak_days": 0,
    "last_session_date": None,
    "vocabulary": {"learned": [], "mastered": []},
    "grammar_scores": [],
    "weak_areas": [],
    "strong_areas": [],
    "session_history": [],
    # Teacher-mode agents (teacher_agents.py)
    "mistakes": [],          # mistake journal, see _log_mistake()
    "srs": {},               # spaced-repetition boxes per vocabulary word
    "cefr": None,            # {"level": "B1", "date": "..."} from assess_speaking_level
    "recent_topics": [],     # speaking topics already given, to avoid repeats
}


def _load_progress() -> dict[str, Any]:
    """Load progress from disk, creating defaults if absent."""
    global _progress
    if _progress is not None:
        return _progress

    _DATA_DIR.mkdir(parents=True, exist_ok=True)

    if _PROGRESS_PATH.exists():
        try:
            _progress = json.loads(_PROGRESS_PATH.read_text(encoding="utf-8"))
            # Back-fill any keys added in newer versions
            for key, default in _DEFAULT_PROGRESS.items():
                _progress.setdefault(key, default)
            return _progress
        except Exception:
            logger.warning("Corrupt progress file — resetting to defaults")

    _progress = json.loads(json.dumps(_DEFAULT_PROGRESS))  # deep copy
    _save_progress()
    return _progress


def _save_progress() -> None:
    """Persist current progress to disk."""
    if _progress is None:
        return
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    _PROGRESS_PATH.write_text(
        json.dumps(_progress, indent=4, ensure_ascii=False, default=str),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _today_str() -> str:
    return date.today().isoformat()


def _update_streak() -> None:
    """Update the daily streak counter."""
    prog = _load_progress()
    today = _today_str()
    last = prog.get("last_session_date")

    if last == today:
        return  # already updated today

    if last:
        try:
            last_date = date.fromisoformat(last)
            delta = (date.today() - last_date).days
            if delta == 1:
                prog["streak_days"] += 1
            elif delta > 1:
                prog["streak_days"] = 1  # streak broken
        except ValueError:
            logger.warning("Invalid last_session_date format: %s, resetting streak", last)
            prog["streak_days"] = 1
    else:
        prog["streak_days"] = 1

    prog["last_session_date"] = today
    _save_progress()


def _award_xp(amount: int, reason: str = "") -> dict[str, Any]:
    """Add XP and handle level-ups. Returns level info."""
    prog = _load_progress()
    old_level = prog["level"]
    prog["xp"] += amount

    # Determine new level using _LEVEL_THRESHOLDS
    xp = prog["xp"]
    new_level = "beginner"
    xp_to_next = 500

    for level_name, (min_xp, max_xp) in _LEVEL_THRESHOLDS.items():
        if min_xp <= xp < max_xp:
            new_level = level_name
            if max_xp != float("inf"):
                xp_to_next = max_xp - xp
            else:
                xp_to_next = 0
            break

    prog["level"] = new_level
    prog["xp_to_next_level"] = xp_to_next

    leveled_up = prog["level"] != old_level
    _save_progress()

    return {
        "xp_earned": amount,
        "total_xp": prog["xp"],
        "level": prog["level"],
        "xp_to_next_level": prog["xp_to_next_level"],
        "leveled_up": leveled_up,
    }


def _record_session(session_type: str, score: int, details: str = "") -> None:
    """Append a session to history (keep last 100)."""
    prog = _load_progress()
    entry = {
        "type": session_type,
        "score": score,
        "date": _today_str(),
        "time": datetime.now().strftime("%H:%M"),
        "details": details,
    }
    prog["session_history"].append(entry)
    prog["session_history"] = prog["session_history"][-100:]
    prog["total_sessions"] += 1
    _save_progress()


_MAX_MISTAKES = 200


def _log_mistake(
    category: str,
    original: str,
    corrected: str,
    explanation: str = "",
    source: str = "",
) -> None:
    """
    Add a mistake to the journal, or bump its count if it was made before.

    The journal is what makes practice personal: review_my_mistakes() and the
    daily plan drill the errors this learner actually repeats.
    """
    original = (original or "").strip()
    corrected = (corrected or "").strip()
    if not original or not corrected or original.lower() == corrected.lower():
        return

    prog = _load_progress()
    journal = prog["mistakes"]
    for entry in journal:
        if (entry["original"].lower() == original.lower()
                and entry["corrected"].lower() == corrected.lower()):
            entry["count"] += 1
            entry["last_seen"] = _today_str()
            break
    else:
        journal.append({
            "category": category or "unknown",
            "original": original[:200],
            "corrected": corrected[:200],
            "explanation": (explanation or "")[:300],
            "source": source,
            "count": 1,
            "reviewed": 0,
            "first_seen": _today_str(),
            "last_seen": _today_str(),
        })
    prog["mistakes"] = journal[-_MAX_MISTAKES:]


def _categorize_error(error_desc: str) -> str:
    """Map a free-text grammar error description onto _ERROR_CATEGORIES."""
    error_desc = error_desc.lower()
    for category, keywords in _ERROR_CATEGORIES.items():
        if any(kw in error_desc for kw in keywords):
            return category
    return "unknown"


# ---------------------------------------------------------------------------
# Tool functions
# ---------------------------------------------------------------------------

@tool
def start_english_lesson(topic: str = "vocabulary") -> dict[str, Any]:
    """
    Start an English lesson on the given topic.

    Topics: vocabulary, grammar, conversation.
    Returns lesson content appropriate for the user's current level.
    """
    with _lock:
        try:
            prog = _load_progress()
            _update_streak()
            level = prog["level"]

            if topic == "vocabulary":
                prompt = (
                    f"Create a short English vocabulary lesson for a {level} level Indian student. "
                    f"Include 3 new words with meanings in Hinglish, example sentences, and a quick quiz. "
                    f"Keep it fun and conversational."
                )
            elif topic == "grammar":
                prompt = (
                    f"Create a short English grammar lesson for a {level} level Indian student. "
                    f"Pick ONE grammar rule (articles, tenses, prepositions, etc). "
                    f"Explain with examples in Hinglish, then give 2 practice sentences to correct."
                )
            elif topic == "conversation":
                prompt = (
                    f"Create a short English conversation practice for a {level} level Indian student. "
                    f"Give a real-life scenario (job interview, restaurant, meeting) and "
                    f"a sample dialogue. Then ask the student to respond to a prompt."
                )
            else:
                return {
                    "error": f"Unknown topic '{topic}'. Choose: vocabulary, grammar, conversation.",
                    "summary": f"Unknown topic '{topic}'. Vocabulary, grammar, ya conversation mein se choose karo.",
                }

            content = generate_text(
                prompt=prompt,
                system_prompt=(
                    "You are Veronica, a friendly English teacher for Indian students, inspired by Iron Man's systems. "
                    "Teach in Hinglish (Hindi-English mix). Be encouraging and call the user 'Boss' or 'Sir'."
                ),
                max_tokens=800,
                temperature=0.8,
                role="language",
            )

            return {
                "topic": topic,
                "level": level,
                "lesson_content": content,
                "streak": prog["streak_days"],
                "xp": prog["xp"],
                "summary": (
                    f"English {topic} lesson shuru! Aapka level hai {level}, "
                    f"streak {prog['streak_days']} din. Let's learn!"
                ),
            }
        except Exception as exc:
            logger.exception("start_english_lesson failed")
            return {"error": str(exc)}


@tool
def check_english_grammar(sentence: str) -> dict[str, Any]:
    """
    Check the grammar of an English sentence.

    Uses hf_service.check_grammar() and saves the result to progress.
    Awards XP for the exercise.
    """
    with _lock:
        try:
            _update_streak()
            result = check_grammar(sentence)

            score = result.get("score", 70)
            is_correct = result.get("is_correct", False)

            # Award XP
            xp_amount = _XP_GRAMMAR
            if score == 100 or is_correct:
                xp_amount += _XP_PERFECT_BONUS
            xp_info = _award_xp(xp_amount, "grammar exercise")

            # Save grammar score
            prog = _load_progress()
            prog["grammar_scores"].append(score)
            prog["grammar_scores"] = prog["grammar_scores"][-50:]  # keep last 50

            # Track weak/strong areas based on errors - categorize errors
            errors = result.get("errors", [])
            if errors:
                for err in errors:
                    category = _categorize_error(err.get("error", ""))
                    if category not in prog["weak_areas"]:
                        prog["weak_areas"].append(category)
                    _log_mistake(
                        category,
                        sentence,
                        result.get("corrected", ""),
                        err.get("explanation", "") or err.get("error", ""),
                        source="grammar",
                    )
                prog["weak_areas"] = prog["weak_areas"][-20:]
            elif is_correct and score >= 90:
                if "grammar" not in prog["strong_areas"]:
                    prog["strong_areas"].append("grammar")
                prog["strong_areas"] = list(set(prog["strong_areas"]))

            _record_session("grammar", score, sentence[:100])
            _save_progress()

            # Build voice-friendly summary
            if is_correct:
                summary = (
                    f"Perfect! Aapka sentence bilkul sahi hai. Score: {score}/100. "
                    f"+{xp_info['xp_earned']} XP mila!"
                )
            else:
                corrections = result.get("corrected", sentence)
                summary = (
                    f"Score: {score}/100. Corrected: '{corrections}'. "
                    f"+{xp_info['xp_earned']} XP mila!"
                )

            return {
                "grammar_result": result,
                "score": score,
                "is_correct": is_correct,
                "xp_info": xp_info,
                "summary": summary,
            }
        except Exception as exc:
            logger.exception("check_english_grammar failed")
            return {"error": str(exc)}

@tool
def evaluate_english_response(question: str, answer: str) -> dict[str, Any]:
    """
    Evaluate the user's spoken English response to a question.

    Uses hf_service.evaluate_answer() for scoring.
    Awards XP based on performance.
    """
    with _lock:
        try:
            _update_streak()
            result = evaluate_answer(
                question=question,
                user_answer=answer,
            )

            score = result.get("score", 50)
            rating = result.get("rating", "average")

            # Award XP
            xp_amount = _XP_CONVERSATION
            if score >= 95:
                xp_amount += _XP_PERFECT_BONUS
            xp_info = _award_xp(xp_amount, "conversation practice")

            _record_session("conversation", score, f"Q: {question[:60]}")
            _save_progress()

            feedback = result.get("feedback", "Good effort!")
            summary = (
                f"Score: {score}/100 — {rating}. {feedback[:150]} "
                f"+{xp_info['xp_earned']} XP mila!"
            )

            return {
                "evaluation": result,
                "score": score,
                "rating": rating,
                "xp_info": xp_info,
                "summary": summary,
            }
        except Exception as exc:
            logger.exception("evaluate_english_response failed")
            return {"error": str(exc)}

@tool
def get_english_progress() -> dict[str, Any]:
    """Return the full progress stats for display."""
    try:
        prog = _load_progress()

        # Compute average grammar score
        scores = prog.get("grammar_scores", [])
        avg_grammar = round(sum(scores) / len(scores), 1) if scores else 0

        # Recent sessions
        recent = prog.get("session_history", [])[-5:]

        return {
            "level": prog["level"],
            "xp": prog["xp"],
            "xp_to_next_level": prog["xp_to_next_level"],
            "total_sessions": prog["total_sessions"],
            "streak_days": prog["streak_days"],
            "last_session_date": prog["last_session_date"],
            "vocabulary_learned": len(prog["vocabulary"]["learned"]),
            "vocabulary_mastered": len(prog["vocabulary"]["mastered"]),
            "average_grammar_score": avg_grammar,
            "weak_areas": prog["weak_areas"][:5],
            "strong_areas": prog["strong_areas"][:5],
            "recent_sessions": recent,
            "summary": (
                f"Level: {prog['level']} | XP: {prog['xp']} | "
                f"Streak: {prog['streak_days']} din | "
                f"Sessions: {prog['total_sessions']} | "
                f"Words learned: {len(prog['vocabulary']['learned'])} | "
                f"Avg grammar: {avg_grammar}/100"
            ),
        }
    except Exception as exc:
        logger.exception("get_english_progress failed")
        return {"error": str(exc)}


@tool
def get_vocabulary_word() -> dict[str, Any]:
    """
    Get a new vocabulary word using hf_service.generate_vocabulary_word().

    Adds the word to the learned list and awards XP.
    """
    with _lock:
        try:
            _update_streak()
            prog = _load_progress()
            level = prog["level"]
            known = prog["vocabulary"]["learned"]

            word_data = generate_vocabulary_word(level=level, known_words=known)

            word = word_data.get("word", "unknown")

            # Check if generation was successful (not a fallback)
            is_fallback = word_data.get("word") == "articulate" and "raw_response" not in word_data

            # Add to learned list (avoid duplicates) only if not a fallback failure
            if word.lower() not in [w.lower() for w in known] and not is_fallback:
                prog["vocabulary"]["learned"].append(word)

            # Award XP only for successful generations
            if not is_fallback:
                xp_info = _award_xp(_XP_VOCABULARY, "vocabulary word")
                _record_session("vocabulary", 100, word)
                _save_progress()
            else:
                xp_info = {"xp_earned": 0, "total_xp": prog["xp"], "level": prog["level"], "xp_to_next_level": prog["xp_to_next_level"], "leveled_up": False}

            meaning = word_data.get("meaning", "")
            pronunciation = word_data.get("pronunciation", "")
            examples = word_data.get("example_sentences", [])
            usage = word_data.get("usage_tip", "")

            summary = (
                f"New word: '{word}' ({pronunciation}). "
                f"Meaning: {meaning}. "
                f"+{xp_info['xp_earned']} XP!"
            )

            return {
                "word_data": word_data,
                "xp_info": xp_info,
                "total_learned": len(prog["vocabulary"]["learned"]),
                "summary": summary,
            }
        except Exception as exc:
            logger.exception("get_vocabulary_word failed")
            return {"error": str(exc)}

@tool
def update_english_session(session_type: str, score: int) -> dict[str, Any]:
    """
    Save a completed session manually.

    Updates streak, awards XP, and potentially upgrades the level.
    session_type: 'vocabulary', 'grammar', or 'conversation'
    score: 0-100
    """
    with _lock:
        try:
            _update_streak()

            # Validate score range
            if not isinstance(score, int) or score < 0 or score > 100:
                return {"error": f"Invalid score: {score}. Must be integer 0-100.", "summary": f"Score {score} invalid. Must be 0-100."}

            # Validate session type
            valid_types = {"vocabulary", "grammar", "conversation"}
            if session_type not in valid_types:
                return {"error": f"Invalid session_type: {session_type}. Must be one of: {valid_types}", "summary": f"Invalid session type: {session_type}."}

            # Determine XP based on session type
            xp_map = {
                "vocabulary": _XP_VOCABULARY,
                "grammar": _XP_GRAMMAR,
                "conversation": _XP_CONVERSATION,
            }
            base_xp = xp_map.get(session_type, _XP_GRAMMAR)
            xp_amount = base_xp
            if score == 100:
                xp_amount += _XP_PERFECT_BONUS

            xp_info = _award_xp(xp_amount, f"{session_type} session")
            _record_session(session_type, score)
            _save_progress()

            prog = _load_progress()
            level_msg = ""
            if xp_info["leveled_up"]:
                level_msg = f" Congratulations! Level up ho gaya — ab aap {prog['level']} level pe ho!"

            summary = (
                f"{session_type.capitalize()} session done! Score: {score}/100. "
                f"+{xp_info['xp_earned']} XP.{level_msg} "
                f"Streak: {prog['streak_days']} din."
            )

            return {
                "session_type": session_type,
                "score": score,
                "xp_info": xp_info,
                "streak": prog["streak_days"],
                "total_sessions": prog["total_sessions"],
                "summary": summary,
            }
        except Exception as exc:
            logger.exception("update_english_session failed")
            return {"error": str(exc)}

ENGLISH_LANGCHAIN_TOOLS = [
    start_english_lesson,
    check_english_grammar,
    evaluate_english_response,
    get_english_progress,
    get_vocabulary_word,
    update_english_session
]

def get_english_tools() -> list[dict]:
    """Return the tools list ready to pass into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(ENGLISH_LANGCHAIN_TOOLS)

def execute_english_function(name: str, args: dict) -> dict[str, Any]:
    """
    Dispatch a function call from the Gemini model to the right handler.
    Returns a dict that will be sent back as the function response.
    """
    for t in ENGLISH_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown English function: {name}"}
