"""
Teacher-mode specialist agents for Veronica AI.

english_teacher.py is the Tutor (lessons, grammar check, XP). This module adds
the rest of the teaching staff a communication coach would bring in, each one
a small set of tools the live model calls when it needs that specialist:

    pronunciation  Pronunciation Coach — sound drills, read-aloud checking
    fluency        Fluency Analyst     — fillers, pace, Indian-English habits,
                                         speaking topics (JAM, extempore, ...)
    roleplay       Roleplay Partner    — real-life scenarios + rubric feedback
    vocab          Vocabulary Trainer  — spaced repetition (Leitner boxes)
    writing        Writing Coach       — emails/messages rewritten with reasons
    coach          Progress Coach      — level check, mistake review,
                                         daily plan, weekly report

Everything is stored in the same data/english_progress.json, under the same
lock, so XP, streaks and the mistake journal stay shared across agents.
The checks that can be done without an LLM (read-aloud alignment, fluency
metrics, Indianism detection, SRS scheduling, plans, reports) are pure Python
so they are fast, free and work offline.
"""

import difflib
import json
import logging
import random
import re
from collections import Counter
from datetime import timedelta
from typing import Any

from langchain_core.tools import tool

from veronica.learning import english_teacher as et
from veronica.integrations.hf_service import generate_text

logger = logging.getLogger(__name__)

_TEACHER_SYSTEM = (
    "You are Veronica, a warm but exacting English communication coach for an Indian "
    "professional. Explain in simple Hinglish, give the better English version, be specific. "
)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text or "")]


def _today():
    # Through the english_teacher module so tests can freeze the date there.
    return et.date.today()


def _parse_json(raw: str) -> dict | None:
    """Pull a JSON object out of an LLM reply (handles ``` fences and chatter)."""
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group(0))
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None
    return None


def _ask_llm_json(prompt: str, role: str = "language", temperature: float = 0.3) -> dict | None:
    """One JSON-returning LLM call; None when the model is down or replies badly."""
    try:
        raw = generate_text(
            prompt=prompt,
            system_prompt=_TEACHER_SYSTEM + "Respond with valid JSON only, no markdown.",
            temperature=temperature,
            role=role,
            max_tokens=900,
        )
    except Exception as exc:
        logger.warning("Teacher LLM call failed: %s", exc)
        return None
    return _parse_json(raw)


def _as_int(value: Any, default: int, lo: int, hi: int) -> int:
    """Clamp an LLM-provided number (7, "7", 7.5, "7/10") into range."""
    try:
        if isinstance(value, str):
            value = re.match(r"\s*(\d+(?:\.\d+)?)", value).group(1)
        return max(lo, min(hi, round(float(value))))
    except (TypeError, ValueError, AttributeError):
        return default


def _finish_session(session_type: str, score: int, xp: int, details: str = "") -> dict[str, Any]:
    """Streak + XP + history in one go. Caller must hold et._lock."""
    et._update_streak()
    xp_info = et._award_xp(xp, session_type)
    et._record_session(session_type, int(score), details[:100])
    et._save_progress()
    return xp_info


def _xp_line(xp_info: dict) -> str:
    line = f"+{xp_info['xp_earned']} XP."
    if xp_info.get("leveled_up"):
        line += f" Level up — ab aap {xp_info['level']} ho!"
    return line


# ===========================================================================
# Pronunciation Coach
# ===========================================================================

# Sound areas Indian speakers most often need work on, with a drill for each.
PRONUNCIATION_DRILLS: dict[str, dict[str, Any]] = {
    "v_w": {
        "name": "V vs W",
        "tip": "V: upper teeth neeche wale lip ko halka touch karein, awaaz vibrate ho. "
               "W: lips gol karke aage, teeth touch nahi.",
        "minimal_pairs": ["vine / wine", "vest / west", "vet / wet", "verse / worse", "veil / whale"],
        "sentence": "We value very warm weather in the west village every winter.",
    },
    "th": {
        "name": "TH sounds",
        "tip": "Tongue ki tip ko upper teeth ke neeche halka bahar laayein. "
               "'Thin' ko 'tin' aur 'they' ko 'day' mat boliye.",
        "minimal_pairs": ["thin / tin", "three / tree", "they / day", "those / doze", "thank / tank"],
        "sentence": "I think these three things are worth thanking them for.",
    },
    "s_z": {
        "name": "S vs Z",
        "tip": "Z bolte waqt madhumakkhi jaisi buzz awaaz aaye. 'Zoo' ko 'joo' nahi bolna.",
        "minimal_pairs": ["sip / zip", "sue / zoo", "bus / buzz", "price / prize", "ice / eyes"],
        "sentence": "Please zip the bags, the prize is a trip to the zoo.",
    },
    "s_sh": {
        "name": "S vs SH",
        "tip": "SH ke liye lips thode gol aur aage; S ke liye smile jaisa, tongue upar ke daanton ke paas.",
        "minimal_pairs": ["sip / ship", "sea / she", "save / shave", "sort / short", "same / shame"],
        "sentence": "She sells seashells by the seashore, she surely does.",
    },
    "word_stress": {
        "name": "Word stress",
        "tip": "Har syllable barabar mat boliye. Capital wala hissa zor se aur lamba bolein.",
        "minimal_pairs": ["PREsent (noun) / preSENT (verb)", "REcord (noun) / reCORD (verb)",
                          "deVELop", "comPUter", "deTERmine", "hoTEL", "eVENT", "CATegory"],
        "sentence": "I want to deVELop a new comPUter for the hoTEL eVENT.",
    },
    "silent_letters": {
        "name": "Silent letters",
        "tip": "Spelling jaisa mat boliye: walk mein L, receipt mein P, Wednesday mein pehla D silent hai.",
        "minimal_pairs": ["walk", "talk", "salmon", "island", "Wednesday", "receipt", "debt", "honest", "hour", "knife"],
        "sentence": "I walked to the island on Wednesday with the receipt for the knife.",
    },
    "ending_sounds": {
        "name": "Word endings (-ed, -s)",
        "tip": "Last consonant mat chhodiye. asked = 'askt', worked = 'workt', wanted = 'wan-tid'.",
        "minimal_pairs": ["ask / asked", "work / worked", "want / wanted", "play / played", "cost / costs"],
        "sentence": "She asked why he worked late, and he said the costs needed checking.",
    },
}

# (expected first sound, heard first sound) -> drill focus.
_SOUND_CONFUSIONS = {
    ("v", "w"): "v_w", ("w", "v"): "v_w",
    ("th", "t"): "th", ("th", "d"): "th",
    ("z", "j"): "s_z", ("z", "s"): "s_z",
    ("sh", "s"): "s_sh", ("s", "sh"): "s_sh",
}
_ENDINGS = ("s", "d", "ed", "es", "t")


def _onset(word: str) -> str:
    for digraph in ("th", "sh", "ch"):
        if word.startswith(digraph):
            return digraph
    return word[:1]


def _guess_sound_issue(expected: str, heard: str) -> str | None:
    """Guess which sound drill a word substitution points to."""
    focus = _SOUND_CONFUSIONS.get((_onset(expected), _onset(heard)))
    if focus:
        return focus
    # A dropped or added ending: asked -> ask, costs -> cost.
    longer, shorter = (expected, heard) if len(expected) > len(heard) else (heard, expected)
    if shorter and longer.startswith(shorter) and longer[len(shorter):] in _ENDINGS:
        return "ending_sounds"
    return None


def compare_read_aloud(target: str, transcript: str) -> dict[str, Any]:
    """Align what the learner said against the target sentence, word by word."""
    expected = _words(target)
    heard = _words(transcript)
    matcher = difflib.SequenceMatcher(a=expected, b=heard, autojunk=False)

    matched = 0
    substitutions: list[dict[str, Any]] = []
    missed: list[str] = []
    extra: list[str] = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            matched += i2 - i1
        elif op == "replace":
            exp_chunk, heard_chunk = expected[i1:i2], heard[j1:j2]
            for k in range(max(len(exp_chunk), len(heard_chunk))):
                e = exp_chunk[k] if k < len(exp_chunk) else None
                h = heard_chunk[k] if k < len(heard_chunk) else None
                if e and h:
                    substitutions.append({"expected": e, "heard": h, "focus": _guess_sound_issue(e, h)})
                elif e:
                    missed.append(e)
                else:
                    extra.append(h)
        elif op == "delete":
            missed.extend(expected[i1:i2])
        elif op == "insert":
            extra.extend(heard[j1:j2])

    accuracy = round(100 * matched / len(expected)) if expected else 0
    focus_areas = sorted({s["focus"] for s in substitutions if s["focus"]})
    return {
        "accuracy": accuracy,
        "matched_words": matched,
        "total_words": len(expected),
        "substitutions": substitutions,
        "missed_words": missed,
        "extra_words": extra,
        "focus_areas": focus_areas,
    }


@tool
def get_pronunciation_drill(focus: str = "") -> dict[str, Any]:
    """
    Pronunciation Coach: get a sound drill (tip, minimal pairs, a sentence to read aloud).

    focus: v_w, th, s_z, s_sh, word_stress, silent_letters, ending_sounds.
    Leave empty to pick the learner's weakest sound (from past read-aloud checks)
    or a fresh one. After the learner reads the sentence, call check_read_aloud.
    """
    try:
        focus = (focus or "").strip().lower()
        if focus not in PRONUNCIATION_DRILLS:
            prog = et._load_progress()
            weak = Counter(
                m["category"].split(":", 1)[1]
                for m in prog["mistakes"]
                if m["category"].startswith("pronunciation:")
            )
            weak_known = [f for f, _ in weak.most_common() if f in PRONUNCIATION_DRILLS]
            focus = weak_known[0] if weak_known else random.choice(list(PRONUNCIATION_DRILLS))
        drill = PRONUNCIATION_DRILLS[focus]
        return {
            "focus": focus,
            **drill,
            "summary": (
                f"{drill['name']} drill. {drill['tip']} Pehle yeh pairs boliye: "
                f"{', '.join(drill['minimal_pairs'][:4])}. Phir yeh sentence padhiye: {drill['sentence']}"
            ),
        }
    except Exception as exc:
        logger.exception("get_pronunciation_drill failed")
        return {"error": str(exc)}


@tool
def check_read_aloud(target_sentence: str, what_user_said: str) -> dict[str, Any]:
    """
    Pronunciation Coach: compare the learner's spoken attempt with the sentence they
    were asked to read. Pass the exact target sentence and the transcript of what
    the learner said. Returns accuracy, words that came out wrong, and which sound
    to practise. Awards XP and logs mispronounced words to the mistake journal.
    """
    try:
        result = compare_read_aloud(target_sentence, what_user_said)
        with et._lock:
            for sub in result["substitutions"]:
                et._log_mistake(
                    f"pronunciation:{sub['focus'] or 'word'}",
                    sub["heard"],
                    sub["expected"],
                    f"'{sub['expected']}' was heard as '{sub['heard']}'",
                    source="read_aloud",
                )
            xp = 10 + (et._XP_PERFECT_BONUS if result["accuracy"] == 100 else 0)
            xp_info = _finish_session("pronunciation", result["accuracy"], xp, target_sentence)

        if result["accuracy"] == 100:
            verdict = "Perfect, har word clear aaya!"
        elif result["substitutions"]:
            pairs = ", ".join(f"{s['expected']} sounded like {s['heard']}" for s in result["substitutions"][:3])
            verdict = f"Yeh words clear nahi aaye: {pairs}."
        else:
            verdict = f"Kuch words chhoot gaye: {', '.join(result['missed_words'][:4])}."
        if result["focus_areas"]:
            verdict += f" Practise: {', '.join(PRONUNCIATION_DRILLS[f]['name'] for f in result['focus_areas'])}."

        return {
            **result,
            "xp_info": xp_info,
            "note": "Based on the speech transcript: it shows words that were not recognised, "
                    "not accent. Clear words are the goal.",
            "summary": f"Accuracy {result['accuracy']} percent. {verdict} {_xp_line(xp_info)}",
        }
    except Exception as exc:
        logger.exception("check_read_aloud failed")
        return {"error": str(exc)}


# ===========================================================================
# Fluency Analyst
# ===========================================================================

_FILLER_PATTERNS = {
    "um/uh": r"\b(?:u+m+|u+h+|e+r+m*|a+h+|hmm+)\b",
    "like": r"(?:,\s*like\b|\blike\s*,)",
    "you know": r"\byou know\b",
    "I mean": r"\bi mean\b",
    "basically": r"\bbasically\b",
    "actually": r"\bactually\b",
    "literally": r"\bliterally\b",
    "so yeah": r"\bso yeah\b",
    "kind of / sort of": r"\b(?:kind|sort) of\b",
    "matlab": r"\bmatlab\b",
    "yaar": r"\byaar\b",
    "achha": r"\ba(?:c)?chh?a\b",
}

# Common Indian-English habits: (pattern, better English, why).
INDIANISMS: list[tuple[str, str, str]] = [
    (r"\bdiscuss(?:ed|ing)? about\b", "discuss (no 'about')", "'Discuss' already means talk about."),
    (r"\brevert(?:ed|ing)? back\b", "reply / get back to you", "'Revert' means go back to an old state, not reply."),
    (r"\breturn(?:ed|ing)? back\b", "return", "'Return' already means go back."),
    (r"\bprepone(?:d|s)?\b", "move earlier / bring forward", "'Prepone' is understood only in India."),
    (r"\bdo the needful\b", "please take care of this", "Sounds old-fashioned; say exactly what you need."),
    (r"\b(?:have|having|has|had) (?:a |one |small )doubt\b", "have a question",
     "In global English a 'doubt' means you don't believe something."),
    (r"\bcousin[- ](?:brother|sister)\b", "cousin", "'Cousin' covers both."),
    (r"\bout of station\b", "out of town", "'Out of station' is an Indian phrase."),
    (r"\bpass(?:ed)? out (?:from|of)\b", "graduated from", "'Passed out' means fainted."),
    (r"\btoday (?:morning|evening)\b", "this morning / this evening", "Use 'this' with parts of today."),
    (r"\btoday night\b", "tonight", "Say 'tonight'."),
    (r"\byesterday night\b", "last night", "Say 'last night'."),
    (r"\bsince (?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|many|few) "
     r"(?:years?|months?|weeks?|days?|hours?)\b", "for N years", "'Since' takes a point in time; use 'for' with a duration."),
    (r"(?:^|[.!?]\s*)myself [a-z]+", "I am ... / My name is ...", "'Myself' can't start an introduction."),
    (r"\bwhat is your good name\b", "May I know your name?", "'Good name' is a translation of 'shubh naam'."),
    (r"\bupdation\b", "update", "'Updation' isn't standard English."),
    (r"\bsame to same\b", "exactly the same", "'Same to same' is a direct translation."),
    (r"\bgive (?:an |the |my )?exams?\b", "take an exam", "You take (or sit) an exam; the examiner gives it."),
    (r"\b(?:am|is|are|was|were) (?:knowing|understanding|wanting|liking|believing|owning|needing|preferring)\b",
     "know / understand / want ...", "These verbs aren't used in -ing form for states."),
    (r"\bkindly\b", "please", "'Please' sounds more natural; 'kindly' can sound stiff."),
]

_IDEAL_WPM = (110, 170)


def analyze_fluency_text(transcript: str, duration_seconds: float = 0) -> dict[str, Any]:
    """Pure-Python fluency metrics for a spoken transcript."""
    text = transcript or ""
    lowered = text.lower()
    words = _words(text)
    n = len(words)

    fillers = {
        name: len(re.findall(pat, lowered))
        for name, pat in _FILLER_PATTERNS.items()
    }
    fillers = {k: v for k, v in fillers.items() if v}
    filler_total = sum(fillers.values())

    indianisms = []
    for pat, better, why in INDIANISMS:
        for m in re.finditer(pat, lowered):
            indianisms.append({"found": m.group(0).strip(" .!?"), "better": better, "why": why})

    repeats = [words[i] for i in range(1, n) if words[i] == words[i - 1] and len(words[i]) > 1]
    sentences = [s for s in re.split(r"[.!?]+", text) if _words(s)]
    avg_sentence = round(n / len(sentences), 1) if sentences else float(n)
    diversity = round(len(set(words)) / n, 2) if n else 0.0
    wpm = round(n / duration_seconds * 60) if duration_seconds and duration_seconds > 0 else None

    score = 100.0
    if n:
        score -= min(30, filler_total / n * 300)          # 10% fillers costs 30 points
    score -= min(20, 5 * len(indianisms))
    score -= min(10, 2 * len(repeats))
    if n >= 40 and diversity < 0.4:
        score -= 10
    if wpm is not None and not (_IDEAL_WPM[0] <= wpm <= _IDEAL_WPM[1]):
        score -= 10
    if n < 10:
        score = min(score, 60)                             # too short to call fluent
    score = max(0, round(score))

    tips = []
    if filler_total:
        top = max(fillers, key=fillers.get)
        tips.append(f"'{top}' {fillers[top]} baar aaya. Filler ki jagah ek second ka pause lijiye, pause confident lagta hai.")
    if indianisms:
        tips.append(f"'{indianisms[0]['found']}' ki jagah '{indianisms[0]['better']}' boliye.")
    if wpm is not None and wpm > _IDEAL_WPM[1]:
        tips.append(f"Aap {wpm} words per minute bol rahe ho, thoda slow kariye, around 140 best hai.")
    elif wpm is not None and wpm < _IDEAL_WPM[0]:
        tips.append(f"{wpm} words per minute thoda slow hai. Short sentences mein sochiye, phir bina rukke boliye.")
    if repeats:
        tips.append("Kuch words repeat hue. Bolne se pehle sentence ka pehla hissa mann mein ready rakhiye.")
    if n >= 40 and diversity < 0.4:
        tips.append("Same words baar baar aa rahe hain, synonyms use kariye.")
    if avg_sentence > 28:
        tips.append("Sentences bahut lambe hain. Ek idea, ek sentence.")
    if not tips:
        tips.append("Bahut smooth! Ab linking words try kariye: however, on top of that, that said.")

    return {
        "score": score,
        "word_count": n,
        "words_per_minute": wpm,
        "fillers": fillers,
        "filler_count": filler_total,
        "indianisms": indianisms,
        "repeated_words": repeats,
        "avg_sentence_length": avg_sentence,
        "lexical_diversity": diversity,
        "tips": tips,
    }


@tool
def analyze_fluency(transcript: str, duration_seconds: int = 0) -> dict[str, Any]:
    """
    Fluency Analyst: analyse a spoken answer for filler words, pace, repetition,
    vocabulary range and Indian-English habits (e.g. 'discuss about', 'revert back',
    'I have a doubt'). Pass the learner's full transcript and, if known, how many
    seconds they spoke. Use after JAM/extempore/storytelling turns or any long answer.
    """
    try:
        result = analyze_fluency_text(transcript, duration_seconds)
        with et._lock:
            for item in result["indianisms"]:
                et._log_mistake("indianism", item["found"], item["better"], item["why"], source="fluency")
            xp = 20 + (et._XP_PERFECT_BONUS if result["score"] >= 95 else 0)
            xp_info = _finish_session("fluency", result["score"], xp, transcript[:100])

        pace = f" {result['words_per_minute']} words per minute." if result["words_per_minute"] else ""
        return {
            **result,
            "xp_info": xp_info,
            "summary": (
                f"Fluency score {result['score']} out of 100. Fillers: {result['filler_count']}.{pace} "
                f"{result['tips'][0]} {_xp_line(xp_info)}"
            ),
        }
    except Exception as exc:
        logger.exception("analyze_fluency failed")
        return {"error": str(exc)}


SPEAKING_TOPICS: dict[str, dict[str, Any]] = {
    "jam": {
        "label": "Just A Minute",
        "seconds": 60,
        "structure": "PREP: Point, Reason, Example, Point again. No stopping, no repeating.",
        "topics": [
            "Your favourite festival", "Work from home vs office", "A habit you want to change",
            "Mobile phones in schools", "The best advice you ever got", "Your hometown",
            "Why tea is better than coffee (or not)", "A skill everyone should learn",
            "Traffic in Indian cities", "Your dream holiday", "Social media: good or bad",
            "The last movie you watched",
        ],
    },
    "extempore": {
        "label": "Extempore",
        "seconds": 120,
        "structure": "Intro with a hook, two or three points with examples, a one-line conclusion.",
        "topics": [
            "AI will create more jobs than it removes", "Is a degree still necessary?",
            "Startups vs MNCs for freshers", "Should voting be compulsory?",
            "Remote work and team culture", "Electric vehicles in India",
            "Is online learning as good as classroom learning?", "Work-life balance",
        ],
    },
    "storytelling": {
        "label": "Storytelling",
        "seconds": 90,
        "structure": "STAR: Situation, Task, Action, Result. Use past tense consistently.",
        "topics": [
            "A time you solved a difficult problem", "Your first day at college or work",
            "A time you helped a stranger", "A mistake that taught you something",
            "The proudest moment of your life", "A trip that went wrong",
        ],
    },
    "opinion": {
        "label": "Opinion / Debate",
        "seconds": 90,
        "structure": "Take a side, give two reasons, address the other side, conclude.",
        "topics": [
            "Should companies track employee screen time?", "Is cricket over-hyped in India?",
            "Exams test memory, not knowledge", "Weekends should be three days",
            "Children should learn coding before English grammar",
        ],
    },
    "describe": {
        "label": "Describe",
        "seconds": 60,
        "structure": "General to specific: what it is, what it looks like, why it matters to you.",
        "topics": [
            "Your workplace or college", "Your best friend", "Your morning routine",
            "A market near your home", "Your favourite dish and how it is made",
        ],
    },
}


@tool
def get_speaking_topic(kind: str = "jam") -> dict[str, Any]:
    """
    Fluency Analyst: give a speaking-practice topic with a time limit and a structure.

    kind: jam (1 minute), extempore (2 minutes), storytelling, opinion, describe.
    Let the learner speak, then pass their transcript to analyze_fluency.
    """
    try:
        kind = (kind or "jam").strip().lower()
        if kind not in SPEAKING_TOPICS:
            kind = "jam"
        bank = SPEAKING_TOPICS[kind]
        with et._lock:
            prog = et._load_progress()
            recent = set(prog["recent_topics"])
            fresh = [t for t in bank["topics"] if t not in recent] or bank["topics"]
            topic = random.choice(fresh)
            prog["recent_topics"] = (prog["recent_topics"] + [topic])[-20:]
            et._save_progress()
        return {
            "kind": kind,
            "label": bank["label"],
            "topic": topic,
            "seconds": bank["seconds"],
            "structure": bank["structure"],
            "summary": (
                f"{bank['label']}! Topic: {topic}. Aapke paas {bank['seconds']} seconds hain. "
                f"Structure: {bank['structure']} Ready? Start!"
            ),
        }
    except Exception as exc:
        logger.exception("get_speaking_topic failed")
        return {"error": str(exc)}


# ===========================================================================
# Roleplay Partner
# ===========================================================================

ROLEPLAY_SCENARIOS: dict[str, dict[str, Any]] = {
    "hr_interview": {
        "title": "HR interview round",
        "veronica_plays": "Priya, a friendly but sharp HR manager at a product company",
        "user_plays": "a candidate for a software role",
        "goal": "Introduce yourself well, explain why you want the job, and ask one good question.",
        "useful_phrases": ["I'd describe myself as ...", "What drew me to this role is ...",
                           "Could you tell me more about ...?"],
        "opening_line": "Hi, thanks for coming in! So, tell me a little about yourself.",
    },
    "standup": {
        "title": "Daily stand-up meeting",
        "veronica_plays": "Rahul, the team lead running a quick stand-up",
        "user_plays": "a developer on the team",
        "goal": "Say what you did yesterday, what you'll do today, and any blocker, in under a minute.",
        "useful_phrases": ["Yesterday I wrapped up ...", "Today I'm planning to ...",
                           "I'm blocked on ..., could someone help?"],
        "opening_line": "Morning everyone! Let's go around. You're up first, what's your update?",
    },
    "client_call": {
        "title": "Client call about a delay",
        "veronica_plays": "Sarah, a slightly impatient client from the US",
        "user_plays": "the project contact who must explain a one-week delay",
        "goal": "Apologise, explain the reason briefly, give a new date and a plan. Stay polite and confident.",
        "useful_phrases": ["I'd like to give you a quick update on ...", "I understand this is frustrating.",
                           "Here's what we're doing to make sure ..."],
        "opening_line": "Hi, I was expecting the delivery today. What's going on?",
    },
    "leave_request": {
        "title": "Asking your manager for leave",
        "veronica_plays": "Mr. Mehta, a busy manager",
        "user_plays": "an employee who needs three days off next week",
        "goal": "Ask politely, give the reason, and offer a handover plan.",
        "useful_phrases": ["Do you have a minute?", "I was hoping to take ...",
                           "I'll make sure ... is covered while I'm away."],
        "opening_line": "Yes, come in. What can I do for you?",
    },
    "salary_negotiation": {
        "title": "Salary negotiation",
        "veronica_plays": "Anita, a recruiter making an offer",
        "user_plays": "a candidate who wants a higher package",
        "goal": "Thank them, state your expected number with a reason, and stay positive.",
        "useful_phrases": ["I'm really excited about this offer.", "Based on my experience and the market, I was expecting ...",
                           "Is there any flexibility on ...?"],
        "opening_line": "Great news! We'd like to offer you the role at eight lakhs per annum. How does that sound?",
    },
    "small_talk": {
        "title": "Networking small talk",
        "veronica_plays": "Alex, a stranger at a tech meetup",
        "user_plays": "someone attending the meetup",
        "goal": "Start a conversation, ask follow-up questions, and end it politely.",
        "useful_phrases": ["What brings you here?", "Oh, that sounds interesting, how did you get into that?",
                           "It was great talking to you, let's stay in touch."],
        "opening_line": "Hey! Good crowd tonight, isn't it?",
    },
    "customer_complaint": {
        "title": "Complaining to customer care",
        "veronica_plays": "a customer care agent at an electronics store",
        "user_plays": "a customer whose new laptop stopped working",
        "goal": "Explain the problem clearly, stay firm but polite, and get a replacement or repair date.",
        "useful_phrases": ["I'm calling about ...", "I'd appreciate it if ...", "Could you confirm when ...?"],
        "opening_line": "Thank you for calling. How may I help you today?",
    },
    "restaurant": {
        "title": "Ordering at a restaurant abroad",
        "veronica_plays": "a waiter at a cafe in London",
        "user_plays": "a customer",
        "goal": "Order food, ask about an ingredient, and ask for the bill.",
        "useful_phrases": ["Could I get ...?", "Does this have ... in it?", "Could we have the bill, please?"],
        "opening_line": "Hi there, are you ready to order, or do you need a minute?",
    },
}


@tool
def start_roleplay(scenario: str = "") -> dict[str, Any]:
    """
    Roleplay Partner: start a real-life speaking roleplay. You then PLAY the character
    described in 'veronica_plays' and stay in character, starting with 'opening_line'.
    Do not correct mid-scene; note mistakes and give feedback with end_roleplay.

    scenario: hr_interview, standup, client_call, leave_request, salary_negotiation,
    small_talk, customer_complaint, restaurant. Leave empty for a random one.
    """
    try:
        key = (scenario or "").strip().lower()
        if key not in ROLEPLAY_SCENARIOS:
            key = random.choice(list(ROLEPLAY_SCENARIOS))
        sc = ROLEPLAY_SCENARIOS[key]
        return {
            "scenario": key,
            **sc,
            "instructions_for_veronica": (
                "Stay in character. Keep turns short so the learner talks most. "
                "Push back a little to make it realistic. When the goal is met or the learner "
                "says stop, call end_roleplay with everything they said."
            ),
            "summary": (
                f"Roleplay: {sc['title']}. Main {sc['veronica_plays']} hoon, aap {sc['user_plays']}. "
                f"Goal: {sc['goal']} Let's begin. {sc['opening_line']}"
            ),
        }
    except Exception as exc:
        logger.exception("start_roleplay failed")
        return {"error": str(exc)}


_ROLEPLAY_RUBRIC = ("clarity", "grammar", "vocabulary", "politeness", "fluency", "task_completion")


@tool
def end_roleplay(scenario: str, user_transcript: str) -> dict[str, Any]:
    """
    Roleplay Partner: finish a roleplay and give feedback. Pass the scenario id and
    everything the LEARNER said during the scene. Scores clarity, grammar, vocabulary,
    politeness, fluency and task completion, and suggests better versions of their lines.
    """
    try:
        sc = ROLEPLAY_SCENARIOS.get((scenario or "").strip().lower(), {
            "title": scenario or "conversation", "goal": "communicate clearly and politely",
        })
        fluency = analyze_fluency_text(user_transcript)

        data = _ask_llm_json(f"""A learner just did a speaking roleplay: "{sc['title']}".
Their goal: {sc['goal']}
Everything the learner said:
\"\"\"{user_transcript[:3000]}\"\"\"

Return JSON:
{{
  "clarity": <0-10>, "grammar": <0-10>, "vocabulary": <0-10>,
  "politeness": <0-10>, "fluency": <0-10>, "task_completion": <0-10>,
  "best_line": "<their strongest line>",
  "upgrades": [{{"you_said": "<their line>", "better": "<more natural / professional version>", "why": "<short Hinglish reason>"}}],
  "tip": "<the one thing to do differently next time, in Hinglish>"
}}""", role="evaluation")

        if data:
            rubric = {k: _as_int(data.get(k), 5, 0, 10) for k in _ROLEPLAY_RUBRIC}
            upgrades = [u for u in data.get("upgrades", []) if isinstance(u, dict)][:5]
            tip = data.get("tip") or fluency["tips"][0]
            best_line = data.get("best_line", "")
        else:
            # Model unavailable: grade what can be measured locally.
            f10 = round(fluency["score"] / 10)
            rubric = {k: (f10 if k == "fluency" else 6) for k in _ROLEPLAY_RUBRIC}
            upgrades, tip, best_line = [], fluency["tips"][0], ""

        overall = round(sum(rubric.values()) / len(rubric) * 10)
        with et._lock:
            for u in upgrades:
                et._log_mistake("register", u.get("you_said", ""), u.get("better", ""),
                                u.get("why", ""), source=f"roleplay:{scenario}")
            for item in fluency["indianisms"]:
                et._log_mistake("indianism", item["found"], item["better"], item["why"], source="roleplay")
            xp = et._XP_CONVERSATION + 10 + (et._XP_PERFECT_BONUS if overall >= 90 else 0)
            xp_info = _finish_session("roleplay", overall, xp, sc["title"])

        weakest = min(rubric, key=rubric.get).replace("_", " ")
        upgrade_line = (f" Example: '{upgrades[0]['you_said']}' ki jagah '{upgrades[0]['better']}'."
                        if upgrades else "")
        return {
            "scenario": scenario,
            "overall": overall,
            "rubric": rubric,
            "best_line": best_line,
            "upgrades": upgrades,
            "fluency": fluency,
            "tip": tip,
            "xp_info": xp_info,
            "summary": (
                f"Roleplay done! Overall {overall} out of 100. Sabse kamzor: {weakest}.{upgrade_line} "
                f"{tip} {_xp_line(xp_info)}"
            ),
        }
    except Exception as exc:
        logger.exception("end_roleplay failed")
        return {"error": str(exc)}


# ===========================================================================
# Vocabulary Trainer (spaced repetition)
# ===========================================================================

# Days until the next review for Leitner boxes 1..6; leaving box 6 = mastered.
SRS_INTERVALS = {1: 1, 2: 2, 3: 4, 4: 7, 5: 15, 6: 30}
_MASTERED_BOX = 6


def _sync_srs(prog: dict) -> None:
    """Every learned word gets an SRS card, due today if it is new."""
    today = _today().isoformat()
    for word in prog["vocabulary"]["learned"]:
        key = word.lower()
        if key not in prog["srs"]:
            prog["srs"][key] = {"word": word, "box": 1, "due": today, "reviews": 0, "correct": 0}


def due_words(prog: dict) -> list[dict]:
    today = _today().isoformat()
    cards = [c for c in prog["srs"].values() if c["due"] <= today]
    return sorted(cards, key=lambda c: (c["due"], c["box"]))


def grade_card(prog: dict, word: str, remembered: bool) -> dict:
    """Move a card between Leitner boxes and schedule its next review."""
    key = word.strip().lower()
    card = prog["srs"].get(key)
    if card is None:
        card = prog["srs"][key] = {"word": word.strip(), "box": 1, "due": _today().isoformat(),
                                    "reviews": 0, "correct": 0}
    card["reviews"] += 1
    if remembered:
        card["correct"] += 1
        card["box"] = min(card["box"] + 1, _MASTERED_BOX + 1)
    else:
        card["box"] = 1

    mastered = prog["vocabulary"]["mastered"]
    if card["box"] > _MASTERED_BOX:
        if card["word"] not in mastered:
            mastered.append(card["word"])
        card["due"] = (_today() + timedelta(days=60)).isoformat()   # occasional refresher
    else:
        if card["word"] in mastered:
            mastered.remove(card["word"])
        card["due"] = (_today() + timedelta(days=SRS_INTERVALS[card["box"]])).isoformat()
    return card


@tool
def review_vocabulary(limit: int = 5) -> dict[str, Any]:
    """
    Vocabulary Trainer: get the words due for review today (spaced repetition).
    Quiz the learner on each word (ask the meaning, or ask them to use it in a
    sentence), then call grade_vocabulary with whether they remembered it.
    """
    try:
        with et._lock:
            prog = et._load_progress()
            _sync_srs(prog)
            et._save_progress()
            due = due_words(prog)
        batch = due[:max(1, min(int(limit or 5), 15))]
        words = [c["word"] for c in batch]
        if not words:
            summary = "Aaj koi word review ke liye due nahi hai. Ek naya word seekhein? get_vocabulary_word try kariye."
        else:
            summary = (
                f"{len(due)} words review ke liye due hain. Shuru karte hain: {', '.join(words)}. "
                f"Pehla word: {words[0]}. Iska meaning batayiye ya ek sentence banaiye."
            )
        return {"due_count": len(due), "words": words, "cards": batch,
                "mastered_count": len(prog["vocabulary"]["mastered"]), "summary": summary}
    except Exception as exc:
        logger.exception("review_vocabulary failed")
        return {"error": str(exc)}


@tool
def grade_vocabulary(word: str, remembered: bool) -> dict[str, Any]:
    """
    Vocabulary Trainer: record whether the learner remembered a word in review.
    remembered=True moves it to a longer interval; False brings it back tomorrow.
    Also use this to add a new word the learner picked up in conversation
    (remembered=True).
    """
    try:
        with et._lock:
            prog = et._load_progress()
            card = grade_card(prog, word, bool(remembered))
            if card["word"] not in prog["vocabulary"]["learned"]:
                prog["vocabulary"]["learned"].append(card["word"])
            xp_info = _finish_session("vocabulary_review", 100 if remembered else 0,
                                      5 if remembered else 2, card["word"])
            remaining = len(due_words(prog))

        if card["word"] in prog["vocabulary"]["mastered"]:
            msg = f"'{card['word']}' mastered! Ab yeh aapka word hai."
        elif remembered:
            msg = f"Sahi! '{card['word']}' ab {SRS_INTERVALS[card['box']]} din baad aayega."
        else:
            msg = f"Koi baat nahi, '{card['word']}' kal phir aayega."
        return {"card": card, "remaining_due": remaining, "xp_info": xp_info,
                "summary": f"{msg} {remaining} words baaki. {_xp_line(xp_info)}"}
    except Exception as exc:
        logger.exception("grade_vocabulary failed")
        return {"error": str(exc)}


# ===========================================================================
# Writing Coach
# ===========================================================================

@tool
def improve_writing(text: str, purpose: str = "email", tone: str = "professional") -> dict[str, Any]:
    """
    Writing Coach: rewrite an email, WhatsApp/Slack message, LinkedIn post or cover
    note so it reads natural and clear, and explain each change.

    purpose: email, chat message, linkedin post, cover letter, report, other.
    tone: professional, friendly, formal, persuasive, apologetic, concise.
    """
    try:
        data = _ask_llm_json(f"""Improve this {purpose} written by an Indian professional. Target tone: {tone}.
Keep their meaning. Fix grammar, Indian-English phrases, unclear or overly long sentences.

Text:
\"\"\"{text[:4000]}\"\"\"

Return JSON:
{{
  "improved": "<the rewritten text>",
  "changes": [{{"original": "<phrase>", "better": "<replacement>", "why": "<short Hinglish reason>"}}],
  "tone_feedback": "<one line on how the original tone came across>",
  "score": <0-100 for the original>
}}""")
        if not data or not data.get("improved"):
            return {"error": "Writing coach model is unavailable right now.",
                    "summary": "Writing coach abhi available nahi hai, thodi der baad try kariye."}

        changes = [c for c in data.get("changes", []) if isinstance(c, dict)][:10]
        score = _as_int(data.get("score"), 70, 0, 100)
        with et._lock:
            for c in changes:
                et._log_mistake("writing", c.get("original", ""), c.get("better", ""),
                                c.get("why", ""), source=f"writing:{purpose}")
            xp_info = _finish_session("writing", score, 20, f"{purpose}: {text[:80]}")

        return {
            "improved": data["improved"],
            "changes": changes,
            "tone_feedback": data.get("tone_feedback", ""),
            "score": score,
            "xp_info": xp_info,
            "summary": (
                f"Original score {score}. {len(changes)} changes kiye. {data.get('tone_feedback', '')} "
                f"Improved version screen pe hai. {_xp_line(xp_info)}"
            ),
        }
    except Exception as exc:
        logger.exception("improve_writing failed")
        return {"error": str(exc)}


# ===========================================================================
# Progress Coach
# ===========================================================================

CEFR_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")


def _heuristic_cefr(metrics: dict) -> str:
    """Rough level from measurable features, used only when the model is down."""
    n, div, avg = metrics["word_count"], metrics["lexical_diversity"], metrics["avg_sentence_length"]
    if n < 15:
        return "A1"
    points = (div >= 0.5) + (div >= 0.6) + (avg >= 10) + (avg >= 15) + (metrics["score"] >= 80)
    return CEFR_LEVELS[min(1 + points, 4)]  # A2..C1; C2 needs a human (or model) judgement


@tool
def assess_speaking_level(speaking_sample: str) -> dict[str, Any]:
    """
    Progress Coach: estimate the learner's CEFR level (A1 to C2) from a speaking
    sample of at least 60 words, e.g. their answer to 'Tell me about yourself and
    your work'. Run this at the start and every few weeks to show real progress.
    """
    try:
        metrics = analyze_fluency_text(speaking_sample)
        if metrics["word_count"] < 30:
            return {"error": "Sample too short",
                    "summary": "Level check ke liye kam se kam 30 seconds boliye. Apne aur apne kaam ke baare mein bataiye."}

        data = _ask_llm_json(f"""Estimate the CEFR speaking level of this transcript of an Indian learner.
Transcript:
\"\"\"{speaking_sample[:3000]}\"\"\"

Return JSON:
{{
  "cefr": "<A1|A2|B1|B2|C1|C2>",
  "strengths": ["<short>"],
  "gaps": ["<short>"],
  "focus_areas": ["<what to practise next, choose from: grammar, vocabulary, pronunciation, fluency, roleplay, writing>"],
  "comment": "<two lines in Hinglish>"
}}""", role="evaluation")

        level = str((data or {}).get("cefr", "")).upper().strip()
        if level not in CEFR_LEVELS:
            level = _heuristic_cefr(metrics)
            data = None
        previous = None
        with et._lock:
            prog = et._load_progress()
            previous = (prog.get("cefr") or {}).get("level")
            prog["cefr"] = {"level": level, "date": et._today_str()}
            xp_info = _finish_session("assessment", metrics["score"], 30, f"CEFR {level}")

        change = ""
        if previous and previous != level:
            moved_up = CEFR_LEVELS.index(level) > CEFR_LEVELS.index(previous)
            change = f" Pichli baar {previous} tha — {'badhiya improvement!' if moved_up else 'koi baat nahi, practice continue.'}"
        return {
            "cefr": level,
            "previous_cefr": previous,
            "strengths": (data or {}).get("strengths", []),
            "gaps": (data or {}).get("gaps", []),
            "focus_areas": (data or {}).get("focus_areas", []),
            "metrics": metrics,
            "estimated_by": "model" if data else "metrics",
            "xp_info": xp_info,
            "summary": f"Aapka speaking level approx {level} hai.{change} {(data or {}).get('comment', metrics['tips'][0])}",
        }
    except Exception as exc:
        logger.exception("assess_speaking_level failed")
        return {"error": str(exc)}


def top_mistakes(prog: dict, limit: int = 5) -> list[dict]:
    """Most repeated and least reviewed first; ties go to the most recent."""
    by_recency = sorted(prog["mistakes"], key=lambda m: m["last_seen"], reverse=True)
    return sorted(by_recency, key=lambda m: m.get("reviewed", 0) - m["count"])[:limit]


@tool
def review_my_mistakes(limit: int = 3) -> dict[str, Any]:
    """
    Progress Coach: drill the learner's own most repeated mistakes from the journal
    (grammar, pronunciation, Indian-English phrases, roleplay and writing). For each,
    have them say the correct version out loud.
    """
    try:
        with et._lock:
            prog = et._load_progress()
            picks = top_mistakes(prog, max(1, min(int(limit or 3), 10)))
            for m in picks:
                m["reviewed"] = m.get("reviewed", 0) + 1
            if picks:
                _finish_session("review", 100, 10, f"{len(picks)} mistakes")
            else:
                et._save_progress()

        if not picks:
            return {"mistakes": [], "summary": "Journal abhi khali hai. Thodi practice kariye, phir main aapke mistakes yaad rakhungi."}
        first = picks[0]
        return {
            "mistakes": picks,
            "total_in_journal": len(prog["mistakes"]),
            "summary": (
                f"Aapke top {len(picks)} repeat mistakes. Pehla: aapne kaha '{first['original']}', "
                f"sahi hai '{first['corrected']}'. Ise teen baar boliye."
            ),
        }
    except Exception as exc:
        logger.exception("review_my_mistakes failed")
        return {"error": str(exc)}


def _days_since(prog: dict, session_type: str) -> int | None:
    for entry in reversed(prog["session_history"]):
        if entry["type"] == session_type:
            try:
                return (_today() - et.date.fromisoformat(entry["date"])).days
            except ValueError:
                return None
    return None


def build_daily_plan(prog: dict) -> list[dict]:
    """A ~15 minute plan: warm-up, review, one main speaking activity, extras."""
    plan: list[dict] = []

    # 1. Pronunciation warm-up: weakest sound if known, else rotate by day.
    weak = Counter(m["category"].split(":", 1)[1] for m in prog["mistakes"]
                   if m["category"].startswith("pronunciation:"))
    known = [f for f, _ in weak.most_common() if f in PRONUNCIATION_DRILLS]
    drills = list(PRONUNCIATION_DRILLS)
    focus = known[0] if known else drills[_today().toordinal() % len(drills)]
    plan.append({"agent": "pronunciation", "minutes": 3, "tool": "get_pronunciation_drill",
                 "args": {"focus": focus}, "what": f"Warm-up: {PRONUNCIATION_DRILLS[focus]['name']} drill"})

    # 2. Spaced-repetition vocabulary.
    due = len(due_words(prog))
    if due:
        plan.append({"agent": "vocab", "minutes": 3, "tool": "review_vocabulary", "args": {},
                     "what": f"Review {due} vocabulary word{'s' if due != 1 else ''}"})
    else:
        plan.append({"agent": "teacher", "minutes": 2, "tool": "get_vocabulary_word", "args": {},
                     "what": "Learn one new word and use it in two sentences"})

    # 3. Own mistakes.
    if prog["mistakes"]:
        plan.append({"agent": "coach", "minutes": 2, "tool": "review_my_mistakes", "args": {"limit": 3},
                     "what": "Fix your top 3 repeated mistakes"})

    # 4. Main speaking activity: roleplay at least every 3 days, otherwise a timed talk.
    since_roleplay = _days_since(prog, "roleplay")
    if since_roleplay is None or since_roleplay >= 3:
        scenario = list(ROLEPLAY_SCENARIOS)[_today().toordinal() % len(ROLEPLAY_SCENARIOS)]
        plan.append({"agent": "roleplay", "minutes": 6, "tool": "start_roleplay",
                     "args": {"scenario": scenario},
                     "what": f"Roleplay: {ROLEPLAY_SCENARIOS[scenario]['title']}"})
    else:
        kinds = list(SPEAKING_TOPICS)
        kind = kinds[_today().toordinal() % len(kinds)]
        plan.append({"agent": "fluency", "minutes": 4, "tool": "get_speaking_topic", "args": {"kind": kind},
                     "what": f"{SPEAKING_TOPICS[kind]['label']} speaking round"})

    # 5. Writing once a week; a level check once a month.
    since_writing = _days_since(prog, "writing")
    if since_writing is None or since_writing >= 7:
        plan.append({"agent": "writing", "minutes": 3, "tool": "improve_writing", "args": {},
                     "what": "Write one real work email or message and polish it"})
    cefr = prog.get("cefr") or {}
    try:
        stale = not cefr or (_today() - et.date.fromisoformat(cefr["date"])).days >= 30
    except (KeyError, ValueError):
        stale = True
    if stale:
        plan.append({"agent": "coach", "minutes": 2, "tool": "assess_speaking_level", "args": {},
                     "what": "Level check: talk for one minute about yourself and your work"})
    return plan


@tool
def get_daily_plan() -> dict[str, Any]:
    """
    Progress Coach: build today's ~15 minute practice plan from the learner's weak
    sounds, due vocabulary, repeated mistakes and what they haven't practised lately.
    Use when the learner says 'what should I practise', 'start my English class', etc.
    Then run the steps in order using each step's tool.
    """
    try:
        with et._lock:
            prog = et._load_progress()
            _sync_srs(prog)
            et._save_progress()
            plan = build_daily_plan(prog)
        minutes = sum(step["minutes"] for step in plan)
        steps = "; ".join(f"{i}. {s['what']}" for i, s in enumerate(plan, 1))
        return {
            "plan": plan,
            "total_minutes": minutes,
            "streak": prog["streak_days"],
            "summary": f"Aaj ka {minutes} minute plan: {steps}. Shuru karein?",
        }
    except Exception as exc:
        logger.exception("get_daily_plan failed")
        return {"error": str(exc)}


def build_weekly_report(prog: dict) -> dict[str, Any]:
    today = _today()

    def window(start_days_ago: int, end_days_ago: int) -> list[dict]:
        out = []
        for e in prog["session_history"]:
            try:
                age = (today - et.date.fromisoformat(e["date"])).days
            except (KeyError, ValueError):
                continue
            if end_days_ago <= age < start_days_ago:
                out.append(e)
        return out

    this_week, last_week = window(7, 0), window(14, 7)

    def avg(entries: list[dict]) -> float | None:
        return round(sum(e["score"] for e in entries) / len(entries), 1) if entries else None

    by_type: dict[str, dict] = {}
    for e in this_week:
        slot = by_type.setdefault(e["type"], {"sessions": 0, "scores": []})
        slot["sessions"] += 1
        slot["scores"].append(e["score"])
    by_type = {k: {"sessions": v["sessions"], "avg_score": round(sum(v["scores"]) / len(v["scores"]), 1)}
               for k, v in by_type.items()}

    recent_mistakes = [m for m in prog["mistakes"]
                       if (today - et.date.fromisoformat(m["last_seen"])).days < 7]
    categories = Counter(m["category"].split(":")[0] for m in recent_mistakes)

    this_avg, last_avg = avg(this_week), avg(last_week)
    trend = None if this_avg is None or last_avg is None else round(this_avg - last_avg, 1)
    return {
        "sessions": len(this_week),
        "sessions_last_week": len(last_week),
        "active_days": len({e["date"] for e in this_week}),
        "avg_score": this_avg,
        "avg_score_last_week": last_avg,
        "trend": trend,
        "by_type": by_type,
        "top_mistake_areas": categories.most_common(3),
        "streak_days": prog["streak_days"],
        "cefr": (prog.get("cefr") or {}).get("level"),
        "words_mastered": len(prog["vocabulary"]["mastered"]),
    }


@tool
def get_weekly_report() -> dict[str, Any]:
    """
    Progress Coach: this week's report card — sessions, active days, average score
    vs last week, practice by type, most common mistake areas and next focus.
    """
    try:
        with et._lock:
            report = build_weekly_report(et._load_progress())

        if not report["sessions"]:
            summary = "Is hafte abhi tak koi practice nahi hui. Aaj sirf 10 minute se shuru karte hain?"
        else:
            trend = ""
            if report["trend"] is not None:
                trend = (f" Score last week se {abs(report['trend'])} points "
                         f"{'upar' if report['trend'] >= 0 else 'neeche'}.")
            focus = (f" Focus area: {report['top_mistake_areas'][0][0]}."
                     if report["top_mistake_areas"] else "")
            summary = (
                f"Is hafte {report['sessions']} sessions, {report['active_days']} din active, "
                f"average score {report['avg_score']}.{trend}{focus} Streak {report['streak_days']} din."
            )
        return {**report, "summary": summary}
    except Exception as exc:
        logger.exception("get_weekly_report failed")
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

# Tool name -> UI agent id (UI/src/lib/agents/registry.ts).
TEACHER_TOOL_AGENTS: dict[str, str] = {
    "get_pronunciation_drill": "pronunciation",
    "check_read_aloud": "pronunciation",
    "analyze_fluency": "fluency",
    "get_speaking_topic": "fluency",
    "start_roleplay": "roleplay",
    "end_roleplay": "roleplay",
    "review_vocabulary": "vocab",
    "grade_vocabulary": "vocab",
    "improve_writing": "writing",
    "assess_speaking_level": "coach",
    "review_my_mistakes": "coach",
    "get_daily_plan": "coach",
    "get_weekly_report": "coach",
}

TEACHER_LANGCHAIN_TOOLS = [
    get_pronunciation_drill,
    check_read_aloud,
    analyze_fluency,
    get_speaking_topic,
    start_roleplay,
    end_roleplay,
    review_vocabulary,
    grade_vocabulary,
    improve_writing,
    assess_speaking_level,
    review_my_mistakes,
    get_daily_plan,
    get_weekly_report,
]


def get_teacher_tools() -> list[dict]:
    """Return the tools list ready to pass into LiveConnectConfig."""
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain
    return get_gemini_tools_from_langchain(TEACHER_LANGCHAIN_TOOLS)


def execute_teacher_function(name: str, args: dict) -> dict[str, Any]:
    """Dispatch a function call from the live model to a teacher agent."""
    for t in TEACHER_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown teacher function: {name}"}
