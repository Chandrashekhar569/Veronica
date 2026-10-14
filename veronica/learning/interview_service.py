"""
Interview Prep service for Veronica AI (Chanda AI).

Handles AI/ML interview preparation with:
- Chapter-wise question generation using hf_service + RAG
- Answer evaluation against book content via FAISS search
- Progress tracking persisted to data/interview_progress.json
- Difficulty auto-scaling based on performance
- Weak topic identification across all books
- Session history saved per day

Exposed as Gemini Live API function declarations.
"""

import json
import logging
import threading
from datetime import date, datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_lock = threading.Lock()

# ---------------------------------------------------------------------------
# Imports from sibling services (fail fast if not available)
# ---------------------------------------------------------------------------

try:
    from veronica.integrations.hf_service import generate_question, evaluate_answer, generate_text
except ImportError as exc:
    logger.error("hf_service import failed: %s", exc)
    raise RuntimeError("hf_service is required for interview prep. Please ensure it's installed.") from exc

try:
    from veronica.learning.knowledge_service import search_knowledge, list_books, get_book_chapters
except ImportError as exc:
    logger.error("knowledge_service import failed: %s", exc)
    raise RuntimeError("knowledge_service is required for interview prep. Please ensure it's installed.") from exc


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_PROJECT_DIR = PROJECT_ROOT
_DATA_DIR = _PROJECT_DIR / "data"
_PROGRESS_FILE = _DATA_DIR / "interview_progress.json"
_HISTORY_DIR = _DATA_DIR / "interview_history"

# Ensure directories exist
_DATA_DIR.mkdir(parents=True, exist_ok=True)
_HISTORY_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Default progress structure
# ---------------------------------------------------------------------------

_DEFAULT_PROGRESS: dict[str, Any] = {
    "role": "AI/ML Engineer",
    "total_interviews": 0,
    "total_questions": 0,
    "avg_score": 0,
    "streak_days": 0,
    "last_session_date": None,
    "books_progress": {},
    "skill_map": {
        "machine_learning": 0,
        "deep_learning": 0,
        "nlp": 0,
        "computer_vision": 0,
        "statistics": 0,
        "python_coding": 0,
    },
    "question_history": [],
    "weak_topics": [],
}

_DEFAULT_BOOK_PROGRESS: dict[str, Any] = {
    "total_chapters": 0,  # Will be set from actual book metadata
    "completed_chapters": [],
    "current_chapter": 1,
    "chapter_scores": {},
    "questions_asked": 0,
    "weak_topics": [],
}


# ---------------------------------------------------------------------------
# Topic → skill-map category mapping (prioritized - more specific first)
# ---------------------------------------------------------------------------

# Using list of tuples for priority order (first match wins)
_TOPIC_SKILL_MAP: list[tuple[str, str]] = [
    # Most specific first
    ("computer vision", "computer_vision"),
    ("natural language processing", "nlp"),
    ("machine learning", "machine_learning"),
    ("deep learning", "deep_learning"),
    ("data structure", "python_coding"),
    ("data structures", "python_coding"),

    # machine_learning - specific terms
    ("xgboost", "machine_learning"),
    ("random forest", "machine_learning"),
    ("decision tree", "machine_learning"),
    ("gradient boosting", "machine_learning"),
    ("support vector", "machine_learning"),
    ("feature engineering", "machine_learning"),
    ("feature selection", "machine_learning"),
    ("cross validation", "machine_learning"),
    ("dimensionality reduction", "machine_learning"),
    ("bias variance", "machine_learning"),
    ("regularization", "machine_learning"),
    ("ensemble", "machine_learning"),
    ("classification", "machine_learning"),
    ("regression", "machine_learning"),
    ("clustering", "machine_learning"),
    ("overfitting", "machine_learning"),
    ("underfitting", "machine_learning"),
    ("pca", "machine_learning"),
    ("svm", "machine_learning"),
    ("supervised", "machine_learning"),
    ("unsupervised", "machine_learning"),

    # deep_learning
    ("backpropagation", "deep_learning"),
    ("autoencoder", "deep_learning"),
    ("batch normalization", "deep_learning"),
    ("activation function", "deep_learning"),
    ("convolutional", "deep_learning"),
    ("recurrent", "deep_learning"),
    ("neural network", "deep_learning"),
    ("transformer", "deep_learning"),
    ("attention", "deep_learning"),
    ("lstm", "deep_learning"),
    ("gru", "deep_learning"),
    ("rnn", "deep_learning"),
    ("cnn", "deep_learning"),
    ("gan", "deep_learning"),
    ("generative", "deep_learning"),
    ("dropout", "deep_learning"),
    ("optimizer", "deep_learning"),
    ("loss function", "deep_learning"),
    ("adam", "deep_learning"),
    ("sgd", "deep_learning"),

    # nlp
    ("named entity", "nlp"),
    ("word2vec", "nlp"),
    ("tokenization", "nlp"),
    ("language model", "nlp"),
    ("text classification", "nlp"),
    ("sentiment", "nlp"),
    ("seq2seq", "nlp"),
    ("tfidf", "nlp"),
    ("bag of words", "nlp"),
    ("bert", "nlp"),
    ("gpt", "nlp"),
    ("embedding", "nlp"),
    ("nlp", "nlp"),

    # computer_vision
    ("object detection", "computer_vision"),
    ("image classification", "computer_vision"),
    ("segmentation", "computer_vision"),
    ("data augmentation", "computer_vision"),
    ("transfer learning", "computer_vision"),
    ("yolo", "computer_vision"),
    ("resnet", "computer_vision"),
    ("vgg", "computer_vision"),
    ("image processing", "computer_vision"),

    # statistics
    ("regression analysis", "statistics"),
    ("confidence interval", "statistics"),
    ("hypothesis", "statistics"),
    ("bayesian", "statistics"),
    ("anova", "statistics"),
    ("chi-square", "statistics"),
    ("p-value", "statistics"),
    ("correlation", "statistics"),
    ("distribution", "statistics"),
    ("sampling", "statistics"),
    ("normal distribution", "statistics"),
    ("probability", "statistics"),
    ("statistics", "statistics"),

    # python_coding
    ("scikit", "python_coding"),
    ("sklearn", "python_coding"),
    ("tensorflow", "python_coding"),
    ("pytorch", "python_coding"),
    ("keras", "python_coding"),
    ("numpy", "python_coding"),
    ("pandas", "python_coding"),
    ("matplotlib", "python_coding"),
    ("algorithm", "python_coding"),
    ("python", "python_coding"),
    ("coding", "python_coding"),
]


# ---------------------------------------------------------------------------
# Progress persistence (lazy load, auto-save)
# ---------------------------------------------------------------------------

_progress: dict[str, Any] | None = None


def _load_progress() -> dict[str, Any]:
    """Load progress from JSON, or create default."""
    global _progress
    if _progress is not None:
        return _progress

    if _PROGRESS_FILE.exists():
        try:
            data = json.loads(_PROGRESS_FILE.read_text(encoding="utf-8"))
            # Merge with defaults so new keys are always present
            merged = {**_DEFAULT_PROGRESS, **data}
            merged["skill_map"] = {**_DEFAULT_PROGRESS["skill_map"],
                                   **data.get("skill_map", {})}
            _progress = merged
        except (json.JSONDecodeError, Exception) as exc:
            logger.warning("Corrupted progress file, resetting: %s", exc)
            _progress = json.loads(json.dumps(_DEFAULT_PROGRESS))
    else:
        _progress = json.loads(json.dumps(_DEFAULT_PROGRESS))

    return _progress


def _save_progress() -> None:
    """Persist current progress to disk."""
    if _progress is None:
        return
    try:
        _PROGRESS_FILE.write_text(
            json.dumps(_progress, indent=4, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
    except Exception as exc:
        logger.exception("Failed to save interview progress: %s", exc)


def _get_book_progress(book_name: str) -> dict[str, Any]:
    """Get or initialise progress for a specific book."""
    prog = _load_progress()
    key = book_name.strip().lower()
    if key not in prog["books_progress"]:
        prog["books_progress"][key] = json.loads(json.dumps(_DEFAULT_BOOK_PROGRESS))
    return prog["books_progress"][key]


# ---------------------------------------------------------------------------
# Streak tracking
# ---------------------------------------------------------------------------

def _update_streak() -> None:
    """Update the daily practice streak."""
    prog = _load_progress()
    today = date.today().isoformat()
    last = prog.get("last_session_date")

    if last == today:
        return  # Already counted today

    if last:
        try:
            last_date = date.fromisoformat(last)
            delta = (date.today() - last_date).days
            if delta == 1:
                prog["streak_days"] = prog.get("streak_days", 0) + 1
            elif delta > 1:
                prog["streak_days"] = 1  # Reset streak
        except (ValueError, TypeError):
            prog["streak_days"] = 1
    else:
        prog["streak_days"] = 1

    prog["last_session_date"] = today


# ---------------------------------------------------------------------------
# Skill map & weak-topic helpers
# ---------------------------------------------------------------------------

def _map_topic_to_skill(topic: str) -> str | None:
    """Map a question topic to a skill category using priority order."""
    topic_lower = topic.lower()
    for keyword, skill in _TOPIC_SKILL_MAP:
        if keyword in topic_lower:
            return skill
    return None


def _update_skill_map(topic: str, score: int) -> None:
    """Update skill map with an exponential moving average."""
    prog = _load_progress()
    skill = _map_topic_to_skill(topic)
    if skill is None:
        return

    old = prog["skill_map"].get(skill, 0)
    if old == 0:
        prog["skill_map"][skill] = score
    else:
        # Exponential moving average (alpha = 0.3)
        prog["skill_map"][skill] = round(0.7 * old + 0.3 * score)


def _refresh_weak_topics() -> None:
    """Recalculate global weak topics from all books (clears old ones first)."""
    prog = _load_progress()
    weak: list[str] = []

    for book_key, bp in prog.get("books_progress", {}).items():
        weak.extend(bp.get("weak_topics", []))

    # Also check skill map
    for skill, score in prog.get("skill_map", {}).items():
        if 0 < score < 60:
            label = skill.replace("_", " ").title()
            if label not in weak:
                weak.append(label)

    # Also check for skills that are no longer weak (score >= 60) and remove them
    # This is handled by rebuilding the list from scratch each time
    prog["weak_topics"] = list(set(weak))


def _update_book_weak_topics(book_name: str) -> None:
    """Recalculate weak topics for a specific book."""
    bp = _get_book_progress(book_name)
    weak: list[str] = []

    for ch_key, scores in bp.get("chapter_scores", {}).items():
        if isinstance(scores, list) and scores:
            avg = sum(scores) / len(scores)
            if avg < 60:
                weak.append(f"Chapter {ch_key}")
        elif isinstance(scores, (int, float)) and scores < 60:
            weak.append(f"Chapter {ch_key}")

    bp["weak_topics"] = weak


def _check_chapter_completion(book_name: str, chapter: str) -> None:
    """Mark a chapter as completed if >= 3 questions answered with avg >= 60."""
    bp = _get_book_progress(book_name)
    ch_key = str(chapter)
    scores = bp.get("chapter_scores", {}).get(ch_key, [])

    if isinstance(scores, list) and len(scores) >= 3:
        avg = sum(scores) / len(scores)
        if avg >= 60 and ch_key not in bp.get("completed_chapters", []):
            bp.setdefault("completed_chapters", []).append(ch_key)
    elif isinstance(scores, (int, float)) and scores >= 60:
        # Handle single score case
        if ch_key not in bp.get("completed_chapters", []):
            bp.setdefault("completed_chapters", []).append(ch_key)


def _auto_advance_chapter(book_name: str, chapter: str) -> str | None:
    """Auto-advance to next chapter if avg score > 80. Return new chapter or None."""
    bp = _get_book_progress(book_name)
    ch_key = str(chapter)
    scores = bp.get("chapter_scores", {}).get(ch_key, [])

    if isinstance(scores, list) and len(scores) >= 3:
        avg = sum(scores) / len(scores)
        if avg > 80:
            # Try to parse chapter number
            try:
                # Handle "Chapter 1", "1", "1. Introduction" etc.
                import re
                match = re.search(r'(\d+)', ch_key)
                if match:
                    current_num = int(match.group(1))
                    next_ch = current_num + 1
                    if next_ch <= bp.get("total_chapters", 16):
                        bp["current_chapter"] = next_ch
                        return str(next_ch)
            except (ValueError, AttributeError):
                pass
    return None


def _get_difficulty_for_chapter(book_name: str, chapter: str) -> str:
    """Determine difficulty based on chapter performance."""
    bp = _get_book_progress(book_name)
    ch_key = str(chapter)
    scores = bp.get("chapter_scores", {}).get(ch_key, [])

    if not scores or not isinstance(scores, list):
        return "medium"

    avg = sum(scores) / len(scores)
    if avg > 80:
        return "hard"
    elif avg < 50:
        return "easy"
    return "medium"


# ---------------------------------------------------------------------------
# Session history
# ---------------------------------------------------------------------------

def _save_session_entry(book_name: str, chapter: str, question: str,
                        answer: str, score: int, feedback: str) -> Path:
    """Append a Q&A entry to today's session file. Return file path.

    Uses atomic write with temp file to avoid race conditions.
    """
    today = date.today().isoformat()
    timestamp = datetime.now().isoformat()

    # Create session file name with timestamp for uniqueness
    session_file = _HISTORY_DIR / f"session_{today}_{timestamp.replace(':', '-').replace('.', '-')}.json"

    data = {
        "date": today,
        "book": book_name,
        "entries": [{
            "timestamp": timestamp,
            "book": book_name,
            "chapter": chapter,
            "question": question,
            "answer": answer,
            "score": score,
            "feedback": feedback,
        }]
    }

    # Atomic write: write to temp file then rename
    temp_file = session_file.with_suffix('.tmp')
    try:
        temp_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        temp_file.rename(session_file)
    except Exception as exc:
        logger.error("Failed to save session entry: %s", exc)
        if temp_file.exists():
            temp_file.unlink(missing_ok=True)
        raise

    return session_file


# ---------------------------------------------------------------------------
# Tool functions (called by the Gemini model via function calling)
# ---------------------------------------------------------------------------

@tool
def start_interview(book_name: str = "", chapter: str = "",
                    difficulty: str = "medium") -> dict[str, Any]:
    """
    Begin an interview session.

    If no book specified, pick from loaded books based on progress.
    Retrieve context via search_knowledge(), generate question via
    hf_service.generate_question(). Return the question.
    """
    with _lock:
        try:
            prog = _load_progress()

            # --- Resolve book ---
            if not book_name:
                books_resp = list_books.invoke({})
                available = books_resp.get("books", [])
                if not available:
                    return {
                        "error": "No books loaded. Please load a book first using the knowledge service.",
                        "summary": "No books available for interview prep.",
                    }
                # Pick book with least progress
                best_book = None
                min_questions = float("inf")
                for b in available:
                    b_name = b if isinstance(b, str) else b.get("name", str(b))
                    bp = prog.get("books_progress", {}).get(b_name.strip().lower(), {})
                    asked = bp.get("questions_asked", 0)
                    if asked < min_questions:
                        min_questions = asked
                        best_book = b_name
                book_name = best_book or (available[0] if isinstance(available[0], str)
                                          else available[0].get("name", str(available[0])))

            # --- Resolve chapter ---
            bp = _get_book_progress(book_name)
            if not chapter:
                chapter = str(bp.get("current_chapter", 1))

            # --- Auto-adjust difficulty based on past performance ---
            auto_diff = _get_difficulty_for_chapter(book_name, chapter)
            if difficulty == "medium":
                difficulty = auto_diff

            # --- Fetch context from FAISS via search_knowledge ---
            search_query = f"{book_name} chapter {chapter}"
            search_resp = search_knowledge.invoke({"query": search_query, "book_name": book_name})
            results = search_resp.get("results", [])

            if results:
                # Combine top chunks as context (knowledge_service returns "text" field)
                context_parts = []
                for r in results[:5]:
                    chunk = r.get("text", "") if isinstance(r, dict) else str(r)
                    if chunk:
                        context_parts.append(chunk)
                context = "\n\n".join(context_parts)
            else:
                context = f"AI/ML Engineering interview — Book: {book_name}, Chapter: {chapter}"

            # --- Generate question ---
            q_data = generate_question(
                context=context,
                topic=f"{book_name} - Chapter {chapter}",
                difficulty=difficulty,
                question_type="conceptual",
            )

            question = q_data.get("question", "Could not generate question.")
            topic = q_data.get("topic", f"Chapter {chapter}")
            # Provider failures come back as text like "[Gemini fallback error: ...]";
            # never read that out as an interview question.
            if not question or (question.startswith("[") and "error" in question[:40].lower()):
                logger.warning("start_interview: question generation failed: %s", question[:300])
                return {"error": "Could not generate an interview question right now: all AI providers are "
                                 "busy or out of quota. Try again in a few minutes."}

            # Update streak
            _update_streak()
            prog["total_interviews"] = prog.get("total_interviews", 0) + 1
            _save_progress()

            return {
                "status": "started",
                "book": book_name,
                "chapter": chapter,
                "difficulty": difficulty,
                "question": question,
                "topic": topic,
                "hint": q_data.get("hint", ""),
                "expected_points": q_data.get("expected_answer_points", []),
                "summary": f"Interview question from '{book_name}', Chapter {chapter} ({difficulty}): {question}",
            }

        except Exception as exc:
            logger.exception("start_interview failed")
            return {"error": str(exc)}

@tool
def evaluate_interview_answer(question: str, answer: str,
                              book_name: str = "") -> dict[str, Any]:
    """
    Evaluate an interview answer using hf_service.evaluate_answer()
    with book context as reference.
    """
    with _lock:
        try:
            # --- Fetch reference context from FAISS ---
            reference_text = ""
            if book_name:
                search_resp = search_knowledge.invoke({"query": question, "book_name": book_name})
            else:
                search_resp = search_knowledge.invoke({"query": question})

            results = search_resp.get("results", [])
            if results:
                parts = []
                for r in results[:3]:
                    chunk = r.get("text", "") if isinstance(r, dict) else str(r)
                    if chunk:
                        parts.append(chunk)
                reference_text = "\n\n".join(parts)

            # --- Evaluate via hf_service ---
            eval_result = evaluate_answer(
                question=question,
                user_answer=answer,
                reference_text=reference_text,
            )

            score = eval_result.get("score", 50)
            feedback = eval_result.get("feedback", "No feedback available.")
            rating = eval_result.get("rating", "average")

            # Update progress
            prog = _load_progress()
            prog["total_questions"] = prog.get("total_questions", 0) + 1

            # Update running average score
            total_q = prog["total_questions"]
            old_avg = prog.get("avg_score", 0)
            prog["avg_score"] = round(((old_avg * (total_q - 1)) + score) / total_q, 1)

            # Add to question history (keep last 100)
            prog.setdefault("question_history", []).append({
                "date": datetime.now().isoformat(),
                "book": book_name,
                "question": question[:200],
                "score": score,
                "rating": rating,
            })
            prog["question_history"] = prog["question_history"][-100:]

            # Update skill map from the question topic (only once, using topic from evaluation)
            topic = eval_result.get("topic", question[:50])
            _update_skill_map(topic, score)
            # Don't double-update with full question text - it causes keyword overcounting

            _save_progress()

            return {
                "score": score,
                "feedback": feedback,
                "rating": rating,
                "correct_points": eval_result.get("correct_points", []),
                "missed_points": eval_result.get("missed_points", []),
                "improvement_tip": eval_result.get("improvement_tip", ""),
                "avg_score": prog["avg_score"],
                "total_questions": prog["total_questions"],
                "summary": (
                    f"Score: {score}/100 ({rating}). {feedback[:200]}"
                ),
            }

        except Exception as exc:
            logger.exception("evaluate_interview_answer failed")
            return {"error": str(exc)}

@tool
def get_interview_progress() -> dict[str, Any]:
    """Return full interview stats."""
    try:
        prog = _load_progress()

        # Count books with progress
        books_started = len(prog.get("books_progress", {}))
        books_info = {}
        for bk, bp in prog.get("books_progress", {}).items():
            completed = len(bp.get("completed_chapters", []))
            total = bp.get("total_chapters", 16)
            books_info[bk] = {
                "progress": f"{completed}/{total} chapters",
                "questions_asked": bp.get("questions_asked", 0),
                "current_chapter": bp.get("current_chapter", 1),
            }

        return {
            "role": prog.get("role", "AI/ML Engineer"),
            "total_interviews": prog.get("total_interviews", 0),
            "total_questions": prog.get("total_questions", 0),
            "avg_score": prog.get("avg_score", 0),
            "streak_days": prog.get("streak_days", 0),
            "last_session": prog.get("last_session_date", "Never"),
            "books_started": books_started,
            "books": books_info,
            "skill_map": prog.get("skill_map", {}),
            "weak_topics": prog.get("weak_topics", []),
            "summary": (
                f"Total interviews: {prog.get('total_interviews', 0)}, "
                f"Questions answered: {prog.get('total_questions', 0)}, "
                f"Average score: {prog.get('avg_score', 0)}, "
                f"Streak: {prog.get('streak_days', 0)} day(s). "
                f"Books started: {books_started}."
            ),
        }

    except Exception as exc:
        logger.exception("get_interview_progress failed")
        return {"error": str(exc)}


@tool
def get_book_progress(book_name: str) -> dict[str, Any]:
    """Return detailed progress for one book."""
    try:
        bp = _get_book_progress(book_name)
        completed = bp.get("completed_chapters", [])
        total = bp.get("total_chapters", 16)

        # Calculate per-chapter averages
        chapter_avgs = {}
        for ch, scores in bp.get("chapter_scores", {}).items():
            if isinstance(scores, list) and scores:
                chapter_avgs[ch] = round(sum(scores) / len(scores), 1)
            elif isinstance(scores, (int, float)):
                chapter_avgs[ch] = scores

        return {
            "book": book_name,
            "total_chapters": total,
            "completed_chapters": completed,
            "completed_count": len(completed),
            "current_chapter": bp.get("current_chapter", 1),
            "questions_asked": bp.get("questions_asked", 0),
            "chapter_averages": chapter_avgs,
            "weak_topics": bp.get("weak_topics", []),
            "progress_percent": round((len(completed) / total) * 100, 1) if total > 0 else 0,
            "summary": (
                f"Book '{book_name}': {len(completed)}/{total} chapters completed, "
                f"{bp.get('questions_asked', 0)} questions asked. "
                f"Current chapter: {bp.get('current_chapter', 1)}."
            ),
        }

    except Exception as exc:
        logger.exception("get_book_progress failed")
        return {"error": str(exc)}


@tool
def get_weak_topics() -> dict[str, Any]:
    """List topics needing revision across all books."""
    try:
        _refresh_weak_topics()
        prog = _load_progress()

        weak = prog.get("weak_topics", [])

        # Also gather per-book weak topics
        book_weak: dict[str, list[str]] = {}
        for bk, bp in prog.get("books_progress", {}).items():
            bw = bp.get("weak_topics", [])
            if bw:
                book_weak[bk] = bw

        # Identify weak skills (score < 60 and > 0)
        weak_skills = {
            skill.replace("_", " ").title(): score
            for skill, score in prog.get("skill_map", {}).items()
            if 0 < score < 60
        }

        if not weak and not book_weak and not weak_skills:
            return {
                "weak_topics": [],
                "weak_skills": {},
                "book_weak_topics": {},
                "summary": "No weak topics identified yet. Keep practising!",
            }

        return {
            "weak_topics": weak,
            "weak_skills": weak_skills,
            "book_weak_topics": book_weak,
            "total_weak": len(weak),
            "summary": (
                f"{len(weak)} weak topic(s) found. "
                f"Weak skills: {', '.join(weak_skills.keys()) if weak_skills else 'none'}. "
                f"Focus on these areas to improve."
            ),
        }

    except Exception as exc:
        logger.exception("get_weak_topics failed")
        return {"error": str(exc)}


@tool
def save_interview_result(book_name: str, chapter: str, question: str,
                          score: int, feedback: str) -> dict[str, Any]:
    """
    Persist a Q&A result. Update chapter scores, skill map, weak topics.
    Also save to interview_history/ as session files.
    """
    with _lock:
        try:
            prog = _load_progress()
            bp = _get_book_progress(book_name)
            ch_key = str(chapter)

            # Update chapter scores (list of scores per chapter)
            bp.setdefault("chapter_scores", {})
            bp["chapter_scores"].setdefault(ch_key, [])
            if isinstance(bp["chapter_scores"][ch_key], (int, float)):
                bp["chapter_scores"][ch_key] = [bp["chapter_scores"][ch_key]]
            bp["chapter_scores"][ch_key].append(score)

            # Increment questions asked for this book
            bp["questions_asked"] = bp.get("questions_asked", 0) + 1

            # Check chapter completion (>= 5 questions, avg >= 60)
            _check_chapter_completion(book_name, chapter)

            # Auto-advance chapter if avg > 80
            new_chapter = _auto_advance_chapter(book_name, chapter)

            # Update book weak topics
            _update_book_weak_topics(book_name)

            # Update skill map from question text
            _update_skill_map(question, score)

            # Refresh global weak topics
            _refresh_weak_topics()

            # Update streak
            _update_streak()

            # Save session history file
            session_file = _save_session_entry(
                book_name=book_name,
                chapter=chapter,
                question=question,
                answer="",  # Answer not passed here; stored via evaluate_interview_answer
                score=score,
                feedback=feedback,
            )

            _save_progress()

            result: dict[str, Any] = {
                "status": "saved",
                "book": book_name,
                "chapter": ch_key,
                "score": score,
                "questions_in_chapter": len(bp["chapter_scores"][ch_key]),
                "chapter_avg": round(
                    sum(bp["chapter_scores"][ch_key]) / len(bp["chapter_scores"][ch_key]), 1
                ),
                "session_file": str(session_file),
                "summary": (
                    f"Result saved for '{book_name}' Chapter {ch_key}: "
                    f"Score {score}/100. "
                    f"Chapter avg: {round(sum(bp['chapter_scores'][ch_key]) / len(bp['chapter_scores'][ch_key]), 1)}."
                ),
            }

            if new_chapter:
                result["auto_advanced"] = True
                result["new_chapter"] = new_chapter
                result["summary"] += f" Auto-advanced to Chapter {new_chapter}!"

            # Difficulty recommendation for next question
            next_diff = _get_difficulty_for_chapter(book_name, ch_key)
            result["next_difficulty"] = next_diff

            return result

        except Exception as exc:
            logger.exception("save_interview_result failed")
            return {"error": str(exc)}

INTERVIEW_LANGCHAIN_TOOLS = [
    start_interview,
    evaluate_interview_answer,
    get_interview_progress,
    get_book_progress,
    get_weak_topics,
    save_interview_result
]

def get_interview_tools() -> list[dict]:
    """Return the tools list ready to pass into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(INTERVIEW_LANGCHAIN_TOOLS)

def execute_interview_function(name: str, args: dict) -> dict[str, Any]:
    """
    Dispatch a function call from the Gemini model to the right handler.
    Returns a dict that will be sent back as the function response.
    """
    for t in INTERVIEW_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown interview function: {name}"}
