"""
Interview Studio — a multi-agent mock-interview engine for Veronica.

A session runs through five cooperating agents:

  ResearchAgent    searches the web for real, reported interview questions for
                   the target company/role (Glassdoor, LeetCode discuss, GfG
                   interview experiences, blogs) and a short company brief.
  ResumeAgent      reads the CV (CV/*.pdf) and data/profile/ABOUT_ME.md so the
                   interviewer can dig into the candidate's own projects.
  PlannerAgent     builds the interview plan: rounds, topics, difficulty, and
                   the key points a strong answer should hit. It mixes real
                   researched questions, resume deep-dives, the job
                   description and the user's loaded books.
  InterviewerAgent runs the conversation in a chosen persona and asks adaptive
                   follow-ups when an answer is vague or half-right.
  EvaluatorAgent   scores every answer on five rubric dimensions, grounded in
                   book passages (FAISS) and the researched sources.
  CoachAgent       writes the final report: hire signal, strengths, gaps, a
                   7-day improvement plan and study links; weak answers go to
                   a spaced-repetition review deck.

Everything is persisted as JSON under data/interview_studio/. The HTTP layer
lives in interview_api.py; this module has no web-server code.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT, CV_DIR, ABOUT_ME_FILE
from typing import Any, Callable

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_DATA_DIR = _PROJECT_DIR / "data" / "interview_studio"
_SESSIONS_DIR = _DATA_DIR / "sessions"
_RESEARCH_DIR = _DATA_DIR / "research_cache"
_DECK_FILE = _DATA_DIR / "review_deck.json"
_CV_DIR = CV_DIR
_ABOUT_ME = ABOUT_ME_FILE

_RESEARCH_TTL = timedelta(days=7)
_MAX_FOLLOWUPS_PER_QUESTION = 1

_lock = threading.RLock()

ROUND_TYPES = {
    "intro": "Introduction & motivation",
    "resume": "Resume / project deep-dive",
    "technical": "Technical fundamentals",
    "system_design": "System / ML design",
    "coding": "Coding & problem solving",
    "behavioral": "Behavioral (STAR)",
}

PERSONAS = {
    "friendly": "a warm, encouraging senior engineer who puts the candidate at ease "
                "but still expects precise answers",
    "neutral": "a professional, neutral interviewer at a top tech company who keeps "
               "a steady pace and gives little away",
    "tough": "a demanding bar-raiser who probes every claim, asks 'why' repeatedly "
             "and pushes on trade-offs and edge cases",
}

DIMENSIONS = ("accuracy", "depth", "structure", "communication", "relevance")

LEVELS = ("intern", "junior", "mid", "senior", "lead")


# ---------------------------------------------------------------------------
# LLM + tool adapters (patched in tests)
# ---------------------------------------------------------------------------

# gpt-oss-120b on Groq is fast, strong at rubric scoring, and (unlike the
# router's default Groq model) isn't capped at 1000 output tokens per minute
# on the free tier. Override with INTERVIEW_GROQ_MODEL; set it empty to skip.
_GROQ_MODEL = os.getenv("INTERVIEW_GROQ_MODEL", "openai/gpt-oss-120b")


def _groq_chat(prompt: str, system: str, max_tokens: int, temperature: float) -> str:
    try:
        from veronica.core.llm_router import get_groq_client
        client = get_groq_client()
    except Exception:
        return ""
    if client is None or not _GROQ_MODEL:
        return ""
    messages = ([{"role": "system", "content": system}] if system else []) + \
        [{"role": "user", "content": prompt}]
    extra = {"reasoning_effort": "medium"} if "gpt-oss" in _GROQ_MODEL else {}
    for attempt in range(2):
        try:
            resp = client.chat.completions.create(
                model=_GROQ_MODEL, messages=messages, temperature=temperature,
                # Reasoning tokens count against the completion budget.
                max_tokens=max_tokens + (2000 if extra else 0), **extra)
            return (resp.choices[0].message.content or "").strip()
        except Exception as exc:
            # Groq says e.g. "Please try again in 7.5s" or "in 1m2.5s". Per-minute
            # windows reset quickly, and waiting beats the much weaker fallbacks.
            wait = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", str(exc))
            secs = (int(wait.group(1) or 0) * 60 + float(wait.group(2))) if wait else None
            if attempt == 0 and "429" in str(exc) and secs is not None and secs <= 45:
                time.sleep(secs + 0.5)
                continue
            logger.warning("Groq %s failed: %s", _GROQ_MODEL, str(exc)[:200])
            return ""
    return ""


def _chat(prompt: str, system: str = "", max_tokens: int = 2048,
          temperature: float | None = None) -> str:
    text = _groq_chat(prompt, system, max_tokens, 0.4 if temperature is None else temperature)
    if text:
        return text
    from veronica.core.llm_router import fast_chat
    return fast_chat(prompt, task_type="interview", system_prompt=system,
                     max_tokens=max_tokens, temperature=temperature)


_DDGS_BACKENDS = "yahoo, mojeek, startpage, brave"
_ddgs_patched = False


def _ddgs_search(query: str, max_results: int) -> list[dict]:
    """ddgs with the OS DNS resolver and backends that don't bot-challenge.

    ddgs's Rust HTTP client (primp) ships its own DNS resolver, which on some
    Windows networks only tries an IPv6 link-local server and fails every
    lookup ("No results found"). dns_resolver="system" uses the OS resolver.
    DuckDuckGo itself often answers scripted requests with a 202 challenge, so
    we ask the other engines ddgs supports.
    """
    global _ddgs_patched
    import functools
    import primp
    from ddgs import DDGS
    if not _ddgs_patched:
        primp.Client = functools.partial(primp.Client, dns_resolver="system")
        _ddgs_patched = True
    rows = DDGS(timeout=12).text(query, max_results=max_results, backend=_DDGS_BACKENDS)
    return [{"title": r.get("title", ""), "snippet": r.get("body", ""),
             "link": r.get("href", "")} for r in rows]


def _web_search(query: str, max_results: int = 6) -> list[dict]:
    for attempt in range(2):  # the engines are flaky for scripted traffic
        try:
            rows = _ddgs_search(query, max_results)
            if rows:
                return rows
        except Exception as exc:
            logger.debug("search attempt %d failed for %r: %s", attempt + 1, query, exc)
        time.sleep(1.5)
    try:
        from veronica.integrations.web_tools import web_search
        res = web_search.invoke({"query": query, "max_results": max_results})
        rows = res.get("results", []) if isinstance(res, dict) else []
    except Exception as exc:  # offline, or every engine refused
        rows = []
        logger.debug("web_tools search failed for %r: %s", query, exc)
    if not rows:
        logger.warning("web search found nothing for %r", query)
    return rows


def _fetch_page_text(url: str, limit: int = 6000) -> str:
    """Download a page and return readable text. Best effort, never raises."""
    try:
        import requests
        resp = requests.get(url, timeout=8, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
        })
        if resp.status_code != 200 or "html" not in resp.headers.get("content-type", ""):
            return ""
        html = resp.text
    except Exception:
        return ""
    html = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", "\n", html)
    text = unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    text = "\n".join(ln for ln in lines if len(ln) > 25)
    return text[:limit]


def _search_books(query: str) -> list[dict]:
    try:
        from veronica.learning.knowledge_service import search_knowledge
        res = search_knowledge.invoke({"query": query})
    except Exception as exc:
        logger.debug("book search unavailable: %s", exc)
        return []
    out = []
    for r in res.get("results", [])[:3]:
        out.append({
            "book": r.get("book", ""),
            "chapter": r.get("chapter", ""),
            "text": (r.get("text") or "")[:900],
        })
    return out


def _list_books() -> list[dict]:
    try:
        from veronica.learning.knowledge_service import list_books
        return list_books.invoke({}).get("books", [])
    except Exception:
        return []


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------

def _strip_reasoning(text: str) -> str:
    text = re.sub(r"(?is)<think>.*?</think>", "", text or "")
    text = re.sub(r"(?is)^.*?</think>", "", text)  # unterminated opening tag
    return text.strip()


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of an LLM reply, or return None."""
    text = _strip_reasoning(text)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    pairs = [("{", "}"), ("[", "]")]
    # Try whichever bracket opens first, so a top-level array isn't read as its first item.
    pairs.sort(key=lambda p: text.find(p[0]) if p[0] in text else len(text))
    for opener, closer in pairs:
        start = text.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(text)):
                ch = text[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                elif ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        chunk = text[start:i + 1]
                        try:
                            return json.loads(chunk)
                        except json.JSONDecodeError:
                            try:  # trailing commas are the usual offender
                                return json.loads(re.sub(r",\s*([}\]])", r"\1", chunk))
                            except json.JSONDecodeError:
                                break
            start = text.find(opener, start + 1)
    return None


def _llm_json(prompt: str, system: str, max_tokens: int = 2048) -> Any:
    """Ask the LLM for JSON; retry once with a stricter reminder."""
    for attempt in range(2):
        suffix = "" if attempt == 0 else (
            "\n\nYour previous reply was not valid JSON. Reply with ONLY the JSON value.")
        try:
            raw = _chat(prompt + suffix, system=system, max_tokens=max_tokens)
        except Exception as exc:
            logger.warning("LLM call failed: %s", exc)
            return None
        if not raw or raw.startswith("[Error"):
            return None
        data = extract_json(raw)
        if data is not None:
            return data
    return None


def _str_list(value: Any, limit: int) -> list[str]:
    """LLM list fields sometimes come back as one string; never iterate its chars."""
    if isinstance(value, str):
        value = [value] if value.strip() else []
    if not isinstance(value, list):
        return []
    return [str(v) for v in value if str(v).strip()][:limit]


def _as_index(value: Any) -> int | None:
    """Accept 3, "3" or 3.0 as a list index."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "general"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _ensure_dirs() -> None:
    _SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    _RESEARCH_DIR.mkdir(parents=True, exist_ok=True)


def _session_path(session_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", session_id or ""):
        raise KeyError(session_id)
    return _SESSIONS_DIR / f"{session_id}.json"


def _write_json(path: Path, data: Any) -> None:
    """Atomic write. Readers share _lock with us; the retry covers other programs
    (antivirus, search indexer) that briefly hold the file open — on Windows an
    open file cannot be replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    with _lock:
        for attempt in range(20):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt == 19:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.05)


def _read_json(path: Path) -> Any:
    with _lock:  # never read while a writer is replacing the file (Windows locking)
        return json.loads(path.read_text(encoding="utf-8"))


def load_session(session_id: str) -> dict:
    path = _session_path(session_id)
    if not path.exists():
        raise KeyError(session_id)
    return _read_json(path)


class SessionDeleted(KeyError):
    """The session file was removed while a background agent was still working."""


def save_session(session: dict, create: bool = False) -> None:
    session["updated_at"] = _now()
    path = _session_path(session["id"])
    with _lock:
        # Background agents hold their own copy; don't resurrect a deleted session.
        if not create and not path.exists():
            raise SessionDeleted(session["id"])
        _write_json(path, session)


def list_sessions() -> list[dict]:
    _ensure_dirs()
    out = []
    for p in _SESSIONS_DIR.glob("*.json"):
        try:
            s = _read_json(p)
        except (OSError, json.JSONDecodeError):
            continue
        out.append(s)
    out.sort(key=lambda s: s.get("created_at", ""), reverse=True)
    return out


def session_summary(s: dict) -> dict:
    report = s.get("report") or {}
    cfg = s.get("config", {})
    return {
        "id": s["id"],
        "created_at": s.get("created_at"),
        "status": s.get("status"),
        "company": cfg.get("company", ""),
        "role": cfg.get("role", ""),
        "level": cfg.get("level", ""),
        "mode": cfg.get("mode", ""),
        "persona": cfg.get("persona", ""),
        "questions": len([t for t in s.get("turns", []) if t.get("answer") is not None]),
        "planned": len(s.get("plan", [])),
        "score": report.get("overall_score"),
        "hire_signal": report.get("hire_signal"),
    }


def delete_session(session_id: str) -> bool:
    path = _session_path(session_id)
    with _lock:
        if path.exists():
            path.unlink()
            return True
    return False


def _log(session: dict, agent: str, message: str, tone: str = "info") -> None:
    session.setdefault("activity", []).append(
        {"at": _now(), "agent": agent, "message": message, "tone": tone})
    session["activity"] = session["activity"][-60:]
    save_session(session)


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

# Sites that refuse scripted page loads (login walls / bot checks). Their search
# snippets are still used; we just don't spend a full-page read on them.
_NO_FETCH = re.compile(r"glassdoor\.|linkedin\.com|quora\.com|youtube\.com|medium\.com|"
                       r"indeed\.|ambitionbox\.com|teamblind\.com", re.I)


class ResearchAgent:
    """Finds real interview questions and a company brief on the internet."""

    name = "researcher"

    def queries(self, cfg: dict) -> list[str]:
        role, company = cfg.get("role", ""), cfg.get("company", "")
        year = date.today().year
        qs = []
        if company:
            qs += [
                f"{company} {role} interview questions",
                f"{company} {role} interview experience {year}",
                f"{company} interview process rounds {role}",
                f"site:glassdoor.com {company} {role} interview questions",
            ]
        qs += [
            f"{role} interview questions asked {year}",
            f"{cfg.get('level', '')} {role} technical interview questions with answers".strip(),
        ]
        for skill in cfg.get("focus_skills", [])[:3]:
            qs.append(f"{skill} interview questions for {role}")
        return qs

    def run(self, cfg: dict, log: Callable[[str], None]) -> dict:
        key = _slug(f"{cfg.get('company', '')}-{cfg.get('role', '')}-{cfg.get('level', '')}-"
                    f"{'-'.join(cfg.get('focus_skills', [])[:3])}")
        cache = _RESEARCH_DIR / f"{key}.json"
        if cache.exists():
            try:
                cached = _read_json(cache)
                if datetime.now() - datetime.fromisoformat(cached["at"]) < _RESEARCH_TTL:
                    log(f"Using research from {cached['at'][:10]} "
                        f"({len(cached.get('questions', []))} real questions)")
                    return cached
            except (OSError, ValueError, KeyError):
                pass

        sources: list[dict] = []
        seen: set[str] = set()
        for q in self.queries(cfg):
            log(f"Searching: {q}")
            for r in _web_search(q, max_results=6):
                link = r.get("link", "")
                if not link or link in seen:
                    continue
                seen.add(link)
                sources.append({"title": r.get("title", ""), "url": link,
                                "snippet": r.get("snippet", "")})
        if not sources:
            log("No web results (offline?) — interview will rely on generated questions")
            return {"at": _now(), "questions": [], "sources": [], "company_brief": "",
                    "process": [], "focus_areas": []}

        # Read the most promising pages in full; snippets alone rarely hold questions.
        ranked = sorted(sources, key=lambda s: -self._page_score(s, cfg))
        corpus_parts, fetched = [], 0
        for i, src in enumerate(ranked[:14]):
            body = ""
            if fetched < 5 and not _NO_FETCH.search(src["url"]):
                log(f"Reading {src['url'][:90]}")
                body = _fetch_page_text(src["url"], limit=3500)
                fetched += 1 if body else 0
            corpus_parts.append(f"[{i}] {src['title']}\nURL: {src['url']}\n"
                                f"{src['snippet']}\n{body}")
        corpus = "\n\n".join(corpus_parts)[:24000]

        log("Extracting real questions and the interview process from sources")
        data = _llm_json(
            f"Target: {cfg.get('level', '')} {cfg.get('role', '')} at "
            f"{cfg.get('company') or 'a typical tech company'}.\n\n"
            f"SOURCES:\n{corpus}\n\n"
            "From the sources ONLY, return JSON:\n"
            '{"company_brief": "3-4 sentences on the company, product and engineering culture '
            '(empty if no company)",\n'
            ' "process": ["round 1 description", ...],\n'
            ' "focus_areas": ["topics these interviews emphasise", ...],\n'
            ' "questions": [{"question": "verbatim or lightly cleaned question actually reported",'
            ' "type": "technical|behavioral|system_design|coding|resume|intro",'
            ' "topic": "short topic", "source": <source index number>}]}\n'
            "Include up to 30 questions. Do not invent questions that are not in the sources.",
            system="You are a meticulous research analyst. You extract facts from provided "
                   "sources and never fabricate. Output JSON only.",
            max_tokens=4096,
        ) or {}

        questions = []
        raw_qs = data.get("questions") if isinstance(data, dict) else None
        for q in raw_qs if isinstance(raw_qs, list) else []:
            if not isinstance(q, dict) or not str(q.get("question", "")).strip():
                continue
            idx = _as_index(q.get("source"))
            src = ranked[idx] if idx is not None and 0 <= idx < len(ranked) else None
            if src is None:  # uncited => possibly invented; only keep grounded questions
                continue
            questions.append({
                "question": str(q["question"]).strip(),
                "type": q.get("type") if q.get("type") in ROUND_TYPES else "technical",
                "topic": str(q.get("topic", ""))[:60],
                "source_title": src["title"],
                "source_url": src["url"],
            })
        if not isinstance(data, dict):
            data = {}
        result = {
            "at": _now(),
            "company_brief": str(data.get("company_brief") or ""),
            "process": _str_list(data.get("process"), 8),
            "focus_areas": _str_list(data.get("focus_areas"), 10),
            "questions": questions,
            "sources": ranked[:20],
        }
        log(f"Found {len(questions)} real questions across {len(sources)} sources")
        # Only cache a useful result: a failed extraction must not stick for a week.
        if questions:
            _write_json(cache, result)
        return result

    @staticmethod
    def _page_score(src: dict, cfg: dict) -> int:
        text = f"{src['title']} {src['url']} {src['snippet']}".lower()
        score = 0
        for kw in ("interview question", "interview experience", "asked", "glassdoor",
                   "leetcode", "geeksforgeeks", "ambitionbox", "reddit", "blind"):
            score += 2 if kw in text else 0
        company = cfg.get("company", "").lower()
        if company and company in text:
            score += 3
        if "youtube.com" in text:
            score -= 5  # video pages have no text to extract
        return score


class ResumeAgent:
    """Summarises the candidate's CV and profile for resume deep-dive questions."""

    name = "resume"
    _cache: dict[str, Any] = {}

    def read_resume_text(self) -> str:
        parts = []
        for pdf in sorted(_CV_DIR.glob("*.pdf")) if _CV_DIR.exists() else []:
            try:
                import pymupdf
                with pymupdf.open(pdf) as doc:
                    parts.append("\n".join(page.get_text() for page in doc))
            except Exception as exc:
                logger.warning("could not read CV %s: %s", pdf, exc)
        if _ABOUT_ME.exists():
            parts.append(_ABOUT_ME.read_text(encoding="utf-8"))
        return "\n\n".join(parts)[:12000]

    def run(self, log: Callable[[str], None]) -> dict:
        text = self.read_resume_text()
        if not text.strip():
            log("No CV or profile found — skipping resume deep-dive")
            return {"name": "", "headline": "", "skills": [], "projects": [], "experience": []}
        key = str(hash(text))
        if key in self._cache:
            return self._cache[key]
        log("Reading CV and profile")
        data = _llm_json(
            f"RESUME AND PROFILE:\n{text}\n\nReturn JSON: "
            '{"name": "", "headline": "", "years_experience": "as written or UNKNOWN", '
            '"skills": ["..."], "projects": [{"name": "", "summary": "", "tech": ["..."], '
            '"claims": ["specific measurable claims an interviewer would probe"]}], '
            '"experience": [{"company": "", "title": "", "highlights": ["..."]}]}',
            system="Extract facts from the resume only. Never invent. JSON only.",
            max_tokens=2500,
        )
        if not isinstance(data, dict):
            # Not cached, so the next session retries; the planner still gets the raw text.
            return {"name": "", "headline": "", "skills": [], "projects": [], "experience": [],
                    "raw_excerpt": text[:2000]}
        self._cache[key] = data
        log(f"Profile: {len(data.get('projects', []))} projects, "
            f"{len(data.get('skills', []))} skills")
        return data


# Used when the LLM is unreachable, so a session still runs end to end.
_FALLBACK_BANK = {
    "intro": ["Walk me through your background and why you're interested in this role."],
    "resume": ["Pick the project on your resume you're proudest of. What was your exact "
               "contribution, and what would you do differently now?"],
    "technical": [
        "Explain the bias-variance trade-off and how you diagnose which one is hurting a model.",
        "How does self-attention work in a transformer, and why does it scale quadratically?",
        "What is retrieval-augmented generation and how do you evaluate a RAG system?",
        "Explain overfitting and three concrete ways you have prevented it.",
    ],
    "system_design": ["Design a system that answers employee questions over 10 million internal "
                      "documents with an LLM. Cover ingestion, retrieval, serving and evaluation."],
    "coding": ["Given a list of intervals, merge all overlapping intervals. Explain your approach "
               "and its time complexity, then write the code."],
    "behavioral": ["Tell me about a time you disagreed with a teammate on a technical decision. "
                   "What happened?"],
}


class PlannerAgent:
    """Turns config + research + resume + books into an ordered question plan."""

    name = "planner"

    def run(self, cfg: dict, research: dict, resume: dict, books: list[dict],
            log: Callable[[str], None]) -> list[dict]:
        n = int(cfg.get("num_questions", 8))
        rounds = cfg.get("rounds") or ["intro", "technical", "behavioral"]
        real = research.get("questions", [])
        log(f"Planning {n} questions across {', '.join(rounds)}")
        book_titles = [b.get("name") or b.get("book_name", "") for b in books][:8]

        data = _llm_json(
            f"Build a {n}-question mock interview.\n"
            f"Candidate target: {cfg.get('level')} {cfg.get('role')} at "
            f"{cfg.get('company') or 'a top tech company'}.\n"
            f"Rounds in order: {rounds} ({', '.join(ROUND_TYPES[r] for r in rounds)}).\n"
            f"Focus skills: {cfg.get('focus_skills') or 'infer from role/JD'}.\n"
            f"Job description:\n{(cfg.get('job_description') or 'not provided')[:3000]}\n\n"
            f"Company brief: {research.get('company_brief') or 'n/a'}\n"
            f"Known interview process: {research.get('process') or 'n/a'}\n"
            f"Emphasised areas: {research.get('focus_areas') or 'n/a'}\n\n"
            "REAL QUESTIONS reported by past candidates (index: question):\n"
            + "\n".join(f"{i}: [{q['type']}] {q['question']}" for i, q in enumerate(real[:30]))
            + f"\n\nCANDIDATE RESUME (JSON): {json.dumps(resume)[:3500]}\n"
            f"Books the candidate studies from: {book_titles or 'none'}\n\n"
            "Rules:\n"
            "- Prefer real questions (cite their index in real_index) — at least half of the "
            "technical/behavioral questions should be real ones when available.\n"
            "- Resume round: probe specific projects/claims from the resume by name.\n"
            "- Tailor to the job description; ramp difficulty from easier to harder.\n"
            "- Keep each question to what an interviewer would actually say out loud.\n"
            'Return a JSON array of objects: {"round": one of ' + json.dumps(rounds) + ', '
            '"topic": "short", "question": "...", "difficulty": "easy|medium|hard", '
            '"real_index": number or null, "rationale": "why ask this", '
            '"expected_points": ["3-6 points a strong answer covers"]}',
            system="You are a hiring manager who designs rigorous, realistic interview loops. "
                   "Output JSON only.",
            max_tokens=4096,
        )
        plan = []
        if isinstance(data, dict):
            data = data.get("questions") or data.get("plan") or []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict) or not str(item.get("question", "")).strip():
                continue
            idx = _as_index(item.get("real_index"))
            src = real[idx] if idx is not None and 0 <= idx < len(real) else None
            # Only the rounds the candidate selected.
            rnd = item.get("round") if item.get("round") in rounds else rounds[0]
            if rnd == "resume":
                src = None  # resume questions come from the CV, not from research
            plan.append({
                "round": rnd,
                "topic": str(item.get("topic", ""))[:60],
                "question": str(item["question"]).strip(),
                "difficulty": item.get("difficulty") if item.get("difficulty") in
                ("easy", "medium", "hard") else "medium",
                "origin": "real" if src else ("resume" if rnd == "resume" else "generated"),
                "source_title": src["source_title"] if src else "",
                "source_url": src["source_url"] if src else "",
                "rationale": str(item.get("rationale", "")),
                "expected_points": _str_list(item.get("expected_points"), 6),
            })
        if not plan:
            log("Planner LLM unavailable — using researched + fallback questions")
            plan = self._fallback(rounds, n, real)
        plan = plan[:n]
        for i, item in enumerate(plan):
            item["id"] = f"q{i + 1}"
        return plan

    @staticmethod
    def _fallback(rounds: list[str], n: int, real: list[dict]) -> list[dict]:
        pools = {r: [] for r in rounds}
        for q in real:
            if q["type"] in pools:
                pools[q["type"]].append(dict(q, origin="real"))
        for r in rounds:
            pools[r] += [{"question": q, "topic": "", "origin": "generated",
                          "source_title": "", "source_url": ""} for q in _FALLBACK_BANK[r]]
        plan, i = [], 0
        while len(plan) < n and any(pools.values()):
            r = rounds[i % len(rounds)]
            if pools[r]:
                q = pools[r].pop(0)
                plan.append({"round": r, "topic": q.get("topic", ""), "question": q["question"],
                             "difficulty": "medium", "origin": q["origin"],
                             "source_title": q.get("source_title", ""),
                             "source_url": q.get("source_url", ""),
                             "rationale": "", "expected_points": []})
            i += 1
        plan.sort(key=lambda p: rounds.index(p["round"]))
        return plan


class EvaluatorAgent:
    """Scores an answer on a 5-dimension rubric, grounded in books and sources."""

    name = "evaluator"

    def run(self, cfg: dict, item: dict, question: str, answer: str,
            log: Callable[[str], None], allow_followup: bool) -> dict:
        refs = []
        if cfg.get("use_books", True) and item.get("round") in ("technical", "system_design",
                                                                "coding"):
            refs = _search_books(question)
            if refs:
                log(f"Grounding with {len(refs)} book passages")
        ref_text = "\n".join(f"- ({r['book']} / {r['chapter']}) {r['text']}" for r in refs)
        is_behavioral = item.get("round") in ("behavioral", "intro")
        rubric_hint = ("Judge structure with STAR (Situation, Task, Action, Result) and look for "
                       "measurable results and the candidate's own role."
                       if is_behavioral else
                       "Judge technical correctness first; reward trade-offs, edge cases, "
                       "complexity analysis and real-world experience.")
        followup_rule = (
            'If the answer is incomplete, vague or partly wrong, set "follow_up" to ONE short '
            "probing question a real interviewer would ask next; otherwise null."
            if allow_followup else 'Set "follow_up" to null.')
        data = _llm_json(
            f"Role: {cfg.get('level')} {cfg.get('role')} at {cfg.get('company') or 'a tech company'}\n"
            f"Round: {ROUND_TYPES.get(item.get('round'), item.get('round'))}\n"
            f"QUESTION: {question}\n"
            f"KEY POINTS EXPECTED: {item.get('expected_points') or 'use your expertise'}\n"
            f"REFERENCE MATERIAL:\n{ref_text or 'none'}\n\n"
            f"CANDIDATE ANSWER:\n{answer or '(no answer)'}\n\n"
            f"{rubric_hint}\n{followup_rule}\n"
            "Return JSON: {\"scores\": {\"accuracy\": 0-10, \"depth\": 0-10, \"structure\": 0-10, "
            "\"communication\": 0-10, \"relevance\": 0-10}, "
            "\"overall\": 0-100, \"verdict\": \"strong|good|fair|weak\", "
            "\"strengths\": [\"...\"], \"gaps\": [\"specific missing or wrong points\"], "
            "\"ideal_answer\": \"a concise model answer (120-200 words) a top candidate would give. "
            "If the question is about the candidate's own experience, build ONLY on facts from "
            "their answer and write [your example/metric] where a specific is missing — never "
            "invent their projects, numbers or employers\", "
            "\"tip\": \"one actionable coaching tip\", "
            "\"acknowledgement\": \"what the interviewer says aloud before moving on — brief, in "
            "persona, never reveals the score\", \"follow_up\": string or null}",
            system=f"You are {PERSONAS.get(cfg.get('persona'), PERSONAS['neutral'])}. You are also "
                   "a calibrated evaluator: a 70 means 'would pass this question at the target "
                   "level'. Be honest, specific and fair. Output JSON only.",
            max_tokens=2500,
        )
        return self._normalise(data, answer, refs)

    @staticmethod
    def _normalise(data: Any, answer: str, refs: list[dict]) -> dict:
        if not isinstance(data, dict):
            words = len((answer or "").split())
            base = 0 if words == 0 else min(55, 15 + words // 4)
            return {
                "scores": {d: round(base / 10, 1) for d in DIMENSIONS},
                "overall": base, "verdict": "fair" if base >= 40 else "weak",
                "strengths": [], "gaps": ["Evaluator offline — score is a length-based estimate."],
                "ideal_answer": "", "tip": "", "acknowledgement": "Okay, thank you.",
                "follow_up": None, "references": refs, "offline": True,
            }
        raw_scores = data.get("scores") if isinstance(data.get("scores"), dict) else {}
        scores = {d: round(_clamp(raw_scores.get(d), 0, 10, 5), 1) for d in DIMENSIONS}
        overall = data.get("overall")
        overall = round(_clamp(overall, 0, 100, sum(scores.values()) * 2))
        if not (answer or "").strip():
            overall, scores = 0, {d: 0 for d in DIMENSIONS}
        verdict = data.get("verdict")
        if verdict not in ("strong", "good", "fair", "weak"):
            verdict = ("strong" if overall >= 85 else "good" if overall >= 70
                       else "fair" if overall >= 45 else "weak")
        fu = data.get("follow_up")
        return {
            "scores": scores, "overall": overall, "verdict": verdict,
            "strengths": _str_list(data.get("strengths"), 5),
            "gaps": _str_list(data.get("gaps"), 6),
            "ideal_answer": str(data.get("ideal_answer", "")),
            "tip": str(data.get("tip", "")),
            "acknowledgement": str(data.get("acknowledgement", "")) or "Thanks.",
            "follow_up": fu.strip() if isinstance(fu, str) and fu.strip() else None,
            "references": refs,
        }


class CoachAgent:
    """Writes the final report and an improvement plan."""

    name = "coach"

    def run(self, session: dict, log: Callable[[str], None]) -> dict:
        cfg = session["config"]
        turns = [t for t in session.get("turns", []) if t.get("evaluation")]
        if not turns:
            return {"overall_score": 0, "hire_signal": "no_data", "summary":
                    "The interview ended before any question was answered.",
                    "dimension_scores": {d: 0 for d in DIMENSIONS}, "round_scores": {},
                    "strengths": [], "improvements": [], "action_plan": [], "resources": [],
                    "question_breakdown": [], "generated_at": _now()}

        dims = {d: round(sum(t["evaluation"]["scores"][d] for t in turns) / len(turns), 1)
                for d in DIMENSIONS}
        overall = round(sum(t["evaluation"]["overall"] for t in turns) / len(turns))
        rounds: dict[str, list[int]] = {}
        for t in turns:
            rounds.setdefault(t["round"], []).append(t["evaluation"]["overall"])
        round_scores = {r: round(sum(v) / len(v)) for r, v in rounds.items()}
        answered_secs = [t.get("duration_s") or 0 for t in turns]

        log("Writing the hiring-committee summary")
        transcript = "\n\n".join(
            f"[{t['round']}] Q: {t['question']}\nA: {(t.get('answer') or '')[:1200]}\n"
            f"Score {t['evaluation']['overall']} — gaps: {t['evaluation']['gaps']}"
            for t in turns)
        data = _llm_json(
            f"Mock interview for {cfg.get('level')} {cfg.get('role')} at "
            f"{cfg.get('company') or 'a tech company'}. Average score {overall}/100.\n"
            f"Dimension averages (0-10): {dims}\nRound averages: {round_scores}\n\n"
            f"TRANSCRIPT:\n{transcript[:14000]}\n\n"
            "Return JSON: {\"summary\": \"4-6 sentence hiring-committee style write-up\", "
            "\"hire_signal\": \"strong_hire|hire|lean_hire|lean_no_hire|no_hire\", "
            "\"strengths\": [\"specific, evidence-based\"], "
            "\"improvements\": [{\"area\": \"\", \"why\": \"evidence from transcript\", "
            "\"how\": \"concrete practice\"}], "
            "\"action_plan\": [{\"day\": 1, \"focus\": \"\", \"tasks\": [\"...\"]}] (7 days), "
            "\"study_topics\": [\"precise search-able topics to study\"], "
            "\"communication_notes\": \"clarity, structure, concision and confidence as visible "
            "in the answer TEXT. Answers may be typed, so only mention filler words or pacing if "
            "they actually appear in the transcript; quote an example when you do\"}",
            system="You are an experienced interview coach and hiring-committee member. "
                   "Be candid and specific; tie every point to the transcript. JSON only.",
            max_tokens=3500,
        )
        # No usable coach reply (provider down / rate-limited): the scores still
        # stand, but flag the write-up so the UI offers to regenerate it.
        partial = not isinstance(data, dict) or not data.get("summary")
        if not isinstance(data, dict):
            data = {}

        # The coach may weigh context, but must stay within one level of the score.
        ladder = ["no_hire", "lean_no_hire", "lean_hire", "hire", "strong_hire"]
        by_score = (4 if overall >= 85 else 3 if overall >= 72 else 2 if overall >= 60
                    else 1 if overall >= 45 else 0)
        llm_level = ladder.index(data["hire_signal"]) if data.get("hire_signal") in ladder \
            else by_score
        signal = ladder[max(by_score - 1, min(by_score + 1, llm_level))]

        resources = []
        topics = _str_list(data.get("study_topics"), 4)
        if not topics:
            topics = [t.get("topic") or t["question"][:60] for t in
                      sorted(turns, key=lambda t: t["evaluation"]["overall"])[:3]]
        if cfg.get("use_web", True) and topics:
            log(f"Finding study material for {len(topics)} topics")
            # Searches are slow and independent: run them side by side.
            with ThreadPoolExecutor(max_workers=4) as pool:
                found = pool.map(lambda t: _web_search(f"{t} explained tutorial", max_results=2),
                                 topics)
                for topic, rows in zip(topics, found):
                    resources += [{"topic": topic, "title": r.get("title", ""),
                                   "url": r.get("link", "")} for r in rows]
        for topic in topics[:3]:
            for ref in _search_books(topic)[:1]:
                resources.append({"topic": topic, "title": f"{ref['book']} — {ref['chapter']}",
                                  "url": "", "book": True})

        return {
            "overall_score": overall,
            "hire_signal": signal,
            "summary": str(data.get("summary", "")) or
            f"Average {overall}/100 across {len(turns)} questions.",
            "dimension_scores": dims,
            "round_scores": round_scores,
            "strengths": _str_list(data.get("strengths"), 6),
            "improvements": [
                {"area": str(i.get("area", "")), "why": str(i.get("why", "")),
                 "how": str(i.get("how", ""))}
                for i in (data.get("improvements") or []) if isinstance(i, dict)][:6],
            "action_plan": [
                {"day": n + 1, "focus": str(p.get("focus", "")),
                 "tasks": _str_list(p.get("tasks"), 6)}
                for n, p in enumerate(p for p in (data.get("action_plan") or [])
                                      if isinstance(p, dict))][:7],
            "communication_notes": str(data.get("communication_notes", "")),
            "resources": resources,
            "avg_answer_seconds": round(sum(answered_secs) / max(1, len(answered_secs))),
            "question_breakdown": [
                {"question": t["question"], "round": t["round"], "score":
                 t["evaluation"]["overall"], "verdict": t["evaluation"]["verdict"],
                 "is_followup": t.get("is_followup", False)} for t in turns],
            "generated_at": _now(),
            "partial": partial,
        }


# ---------------------------------------------------------------------------
# Review deck (spaced repetition, SM-2 lite)
# ---------------------------------------------------------------------------

def _load_deck() -> list[dict]:
    if not _DECK_FILE.exists():
        return []
    try:
        return _read_json(_DECK_FILE)
    except (OSError, json.JSONDecodeError):
        return []


def _save_deck(deck: list[dict]) -> None:
    with _lock:
        _write_json(_DECK_FILE, deck)


def add_to_deck(session: dict) -> int:
    """Queue every answer under 70 for review. Returns how many were added."""
    deck = _load_deck()
    known = {c["question"] for c in deck}
    added = 0
    for t in session.get("turns", []):
        ev = t.get("evaluation")
        if not ev or ev["overall"] >= 70 or t["question"] in known:
            continue
        deck.append({
            "id": uuid.uuid4().hex[:10],
            "question": t["question"], "round": t["round"], "topic": t.get("topic", ""),
            "ideal_answer": ev.get("ideal_answer", ""), "gaps": ev.get("gaps", []),
            "your_answer": t.get("answer", ""), "last_score": ev["overall"],
            "session_id": session["id"], "company": session["config"].get("company", ""),
            "ease": 2.5, "interval": 0, "reps": 0, "due": date.today().isoformat(),
            "added_at": _now(),
        })
        known.add(t["question"])
        added += 1
    _save_deck(deck)
    return added


def get_deck(due_only: bool = False) -> list[dict]:
    deck = _load_deck()
    today = date.today().isoformat()
    if due_only:
        deck = [c for c in deck if c["due"] <= today]
    return sorted(deck, key=lambda c: (c["due"], c["last_score"]))


def grade_card(card_id: str, quality: int) -> dict:
    """quality 0-5 (0 = forgot, 5 = perfect). Updates SM-2 schedule."""
    quality = int(_clamp(quality, 0, 5, 3))
    deck = _load_deck()
    for c in deck:
        if c["id"] != card_id:
            continue
        if quality < 3:
            c["reps"], c["interval"] = 0, 1
        else:
            c["reps"] += 1
            c["interval"] = 1 if c["reps"] == 1 else 3 if c["reps"] == 2 else \
                round(c["interval"] * c["ease"])
        c["ease"] = max(1.3, c["ease"] + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
        c["due"] = (date.today() + timedelta(days=c["interval"])).isoformat()
        c["last_reviewed"] = _now()
        _save_deck(deck)
        return c
    raise KeyError(card_id)


def delete_card(card_id: str) -> bool:
    deck = _load_deck()
    kept = [c for c in deck if c["id"] != card_id]
    _save_deck(kept)
    return len(kept) != len(deck)


# ---------------------------------------------------------------------------
# Session orchestration
# ---------------------------------------------------------------------------

DEFAULT_CONFIG = {
    "company": "", "role": "AI Engineer", "level": "mid", "job_description": "",
    "rounds": ["intro", "resume", "technical", "system_design", "behavioral"],
    "persona": "neutral", "mode": "real", "num_questions": 8, "focus_skills": [],
    "use_web": True, "use_books": True, "use_resume": True, "time_per_question": 180,
}


def normalise_config(raw: dict) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    for k in DEFAULT_CONFIG:
        if k in raw and raw[k] is not None:
            cfg[k] = raw[k]
    cfg["company"] = str(cfg["company"]).strip()[:80]
    cfg["role"] = str(cfg["role"]).strip()[:80] or DEFAULT_CONFIG["role"]
    cfg["job_description"] = str(cfg["job_description"])[:8000]
    cfg["level"] = cfg["level"] if cfg["level"] in LEVELS else "mid"
    cfg["persona"] = cfg["persona"] if cfg["persona"] in PERSONAS else "neutral"
    cfg["mode"] = cfg["mode"] if cfg["mode"] in ("practice", "real") else "real"
    rounds = [r for r in cfg["rounds"] if r in ROUND_TYPES] if isinstance(cfg["rounds"], list) else []
    cfg["rounds"] = list(dict.fromkeys(rounds)) or ["technical"]
    if not cfg["use_resume"] and "resume" in cfg["rounds"] and len(cfg["rounds"]) > 1:
        cfg["rounds"].remove("resume")
    cfg["num_questions"] = int(_clamp(cfg["num_questions"], 3, 20, 8))
    cfg["time_per_question"] = int(_clamp(cfg["time_per_question"], 30, 900, 180))
    skills = cfg["focus_skills"]
    if isinstance(skills, str):
        skills = [s.strip() for s in skills.split(",")]
    cfg["focus_skills"] = [str(s)[:40] for s in skills if str(s).strip()][:8]
    for k in ("use_web", "use_books", "use_resume"):
        cfg[k] = bool(cfg[k])
    return cfg


def _intro_line(cfg: dict) -> str:
    company = cfg["company"] or "our team"
    tone = {"friendly": "Hi! Thanks so much for making the time today.",
            "neutral": "Hello, thanks for joining.",
            "tough": "Let's get started — we have a lot to cover."}[cfg["persona"]]
    return (f"{tone} I'll be interviewing you for the {cfg['level']} {cfg['role']} role at "
            f"{company}. We'll go through {cfg['num_questions']} questions "
            f"covering {', '.join(ROUND_TYPES[r].lower() for r in cfg['rounds'])}. "
            "Think out loud — I care about your reasoning as much as the answer.")


def create_session(raw_config: dict, background: bool = True) -> dict:
    _ensure_dirs()
    cfg = normalise_config(raw_config or {})
    session = {
        "id": uuid.uuid4().hex[:12], "created_at": _now(), "status": "preparing",
        "config": cfg, "research": None, "resume": None, "plan": [], "turns": [],
        "cursor": 0, "pending_followup": None, "activity": [], "report": None,
        "error": None, "busy": "preparing",
    }
    save_session(session, create=True)
    if background:
        threading.Thread(target=_prepare, args=(session["id"],), daemon=True,
                         name=f"interview-prep-{session['id']}").start()
    else:
        _prepare(session["id"])
    return load_session(session["id"])


def _prepare(session_id: str) -> None:
    session = load_session(session_id)
    cfg = session["config"]
    try:
        research = {"questions": [], "sources": [], "company_brief": "", "process": [],
                    "focus_areas": []}
        if cfg["use_web"]:
            _log(session, "researcher", "Researching real interview questions online", "agent")
            research = ResearchAgent().run(cfg, lambda m: _log(session, "researcher", m))
        session["research"] = research
        save_session(session)

        resume: dict = {}
        if cfg["use_resume"]:
            _log(session, "resume", "Analysing your CV", "agent")
            resume = ResumeAgent().run(lambda m: _log(session, "resume", m))
        session["resume"] = resume

        books = _list_books() if cfg["use_books"] else []
        _log(session, "planner", "Designing the interview loop", "agent")
        plan = PlannerAgent().run(cfg, research, resume, books,
                                  lambda m: _log(session, "planner", m))
        session["plan"] = plan
        session["status"] = "active"
        session["busy"] = None
        session["started_at"] = _now()
        session["intro"] = _intro_line(cfg)
        _log(session, "interviewer", f"Ready — {len(plan)} questions planned", "success")
    except SessionDeleted:
        return
    except Exception as exc:  # surface to the UI instead of dying silently
        logger.exception("interview preparation failed")
        session["status"], session["busy"], session["error"] = "error", None, str(exc)
        _log(session, "system", f"Preparation failed: {exc}", "error")


def recover_interrupted() -> int:
    """Resume sessions whose background agent died with the previous process.

    Called when the API starts. Without this a restart (crash, auto-restart,
    code reload) leaves a session "busy" forever and the candidate stuck.
    """
    resumed = 0
    for s in list_sessions():
        busy, sid = s.get("busy"), s["id"]
        if busy == "preparing":
            target = _prepare
        elif busy == "evaluating" and s.get("turns") and not s["turns"][-1].get("evaluation"):
            target = _evaluate
        elif busy == "reporting":
            target = _finish_by_id
        else:
            if busy:  # unknown/stale marker: unblock the session
                s["busy"] = None
                save_session(s)
            continue
        logger.info("resuming interrupted session %s (%s)", sid, busy)
        threading.Thread(target=target, args=(sid,), daemon=True,
                         name=f"interview-resume-{sid}").start()
        resumed += 1
    return resumed


def _finish_by_id(session_id: str) -> None:
    try:
        _finish(load_session(session_id))
    except KeyError:
        pass  # deleted meanwhile


def current_question(session: dict) -> dict | None:
    """The question the candidate should answer now (a follow-up or the next plan item)."""
    if session.get("status") != "active":
        return None
    if session.get("pending_followup"):
        return session["pending_followup"]
    idx = session.get("cursor", 0)
    if idx >= len(session.get("plan", [])):
        return None
    item = session["plan"][idx]
    return {"plan_id": item["id"], "question": item["question"], "round": item["round"],
            "topic": item.get("topic", ""), "difficulty": item.get("difficulty", "medium"),
            "origin": item.get("origin", "generated"), "source_url": item.get("source_url", ""),
            "source_title": item.get("source_title", ""), "is_followup": False,
            "number": idx + 1, "total": len(session["plan"])}


def submit_answer(session_id: str, answer: str, duration_s: float | None = None,
                  background: bool = True) -> dict:
    with _lock:  # check-and-set atomically: a double click must not add two turns
        session = load_session(session_id)
        if session.get("busy"):
            raise RuntimeError("The interviewer is still working — wait a moment.")
        q = current_question(session)
        if q is None:
            raise RuntimeError("No question is waiting for an answer.")
        session["busy"] = "evaluating"
        session["draft"] = None
        turn = {"plan_id": q["plan_id"], "question": q["question"], "round": q["round"],
                "topic": q.get("topic", ""), "is_followup": q["is_followup"],
                "answer": (answer or "").strip()[:8000], "answered_at": _now(),
                "duration_s": round(duration_s) if duration_s else None, "evaluation": None}
        session["turns"].append(turn)
        save_session(session)
    if background:
        threading.Thread(target=_evaluate, args=(session_id,), daemon=True).start()
    else:
        _evaluate(session_id)
    return load_session(session_id)


def _evaluate(session_id: str) -> None:
    session = load_session(session_id)
    turn = session["turns"][-1]
    cfg = session["config"]
    item = next((p for p in session["plan"] if p["id"] == turn["plan_id"]), {})
    try:
        _log(session, "evaluator", "Scoring your answer", "agent")
        followups_done = sum(1 for t in session["turns"]
                             if t["plan_id"] == turn["plan_id"] and t["is_followup"])
        allow = (not turn["is_followup"] and followups_done < _MAX_FOLLOWUPS_PER_QUESTION
                 and bool(turn["answer"]))
        ev = EvaluatorAgent().run(cfg, item, turn["question"], turn["answer"],
                                  lambda m: _log(session, "evaluator", m), allow)
        turn["evaluation"] = ev
        # Ask a follow-up only for middling answers: strong ones don't need it and
        # very weak ones are better served by moving on.
        if allow and ev.get("follow_up") and 35 <= ev["overall"] < 80:
            session["pending_followup"] = {
                "plan_id": turn["plan_id"], "question": ev["follow_up"],
                "round": turn["round"], "topic": turn.get("topic", ""),
                "difficulty": item.get("difficulty", "medium"), "origin": "follow-up",
                "source_url": "", "source_title": "", "is_followup": True,
                "number": session["cursor"] + 1, "total": len(session["plan"])}
            _log(session, "interviewer", "Asking a follow-up", "agent")
        else:
            session["pending_followup"] = None
            session["cursor"] += 1
        session["busy"] = None
        _log(session, "evaluator", f"Scored {ev['overall']}/100 ({ev['verdict']})", "success")
        if current_question(session) is None:
            _finish(session)
    except SessionDeleted:
        return
    except Exception as exc:
        logger.exception("evaluation failed")
        session["busy"] = None
        failed = session["turns"].pop()  # let the candidate resubmit...
        session["draft"] = failed["answer"]  # ...without retyping it
        try:
            _log(session, "system", f"Evaluation failed: {exc}. Your answer was kept, "
                                    "submit it again.", "error")
        except SessionDeleted:
            pass


def skip_question(session_id: str) -> dict:
    with _lock:
        return _skip_locked(session_id)


def _skip_locked(session_id: str) -> dict:
    session = load_session(session_id)
    if session.get("busy"):
        raise RuntimeError("The interviewer is still working — wait a moment.")
    q = current_question(session)
    if q is None:
        raise RuntimeError("Nothing to skip")
    if q["is_followup"]:
        session["pending_followup"] = None
        session["cursor"] += 1
        _log(session, "interviewer", "Follow-up skipped")
    else:
        session["turns"].append({
            "plan_id": q["plan_id"], "question": q["question"], "round": q["round"],
            "topic": q.get("topic", ""), "is_followup": False, "answer": "",
            "answered_at": _now(), "duration_s": 0, "skipped": True,
            "evaluation": EvaluatorAgent._normalise(
                {"scores": {d: 0 for d in DIMENSIONS}, "overall": 0, "verdict": "weak",
                 "gaps": ["Skipped"], "acknowledgement": "No problem, let's move on."}, "", [])})
        session["cursor"] += 1
        _log(session, "interviewer", "Question skipped")
    if current_question(session) is None:
        session["busy"] = "reporting"
        save_session(session)
        threading.Thread(target=_finish_by_id, args=(session_id,), daemon=True).start()
    return load_session(session_id)


def get_hint(session_id: str) -> str:
    with _lock:
        session = load_session(session_id)
        if session.get("busy"):  # saving now could overwrite the evaluator's result
            raise RuntimeError("The interviewer is still working — wait a moment.")
        q = current_question(session)
        if q is None:
            raise RuntimeError("No active question")
        item = next((p for p in session["plan"] if p["id"] == q["plan_id"]), {})
        session["hints_used"] = session.get("hints_used", 0) + 1
        save_session(session)
    raw = _chat(f"Question: {q['question']}\nKey points: {item.get('expected_points')}\n"
                "Give ONE sentence of at most 25 words that names the concept or angle to think "
                "about. Do not list steps, tools or the answer itself.",
                system="You are a supportive interviewer giving a hint.", max_tokens=300)
    hint = _strip_reasoning(raw or "")
    if not hint or hint.startswith("[Error"):
        pts = item.get("expected_points") or []
        hint = f"Think about: {pts[0]}" if pts else "Start with a definition, then an example " \
                                                   "from your own work, then trade-offs."
    return hint


def end_session(session_id: str, background: bool = True) -> dict:
    """End the interview and write the report (also retries a failed report)."""
    with _lock:
        session = load_session(session_id)
        report = session.get("report")
        if session.get("status") == "completed" and report and not report.get("partial"):
            return session
        if session.get("status") in ("preparing", "error"):
            raise RuntimeError("The interview has not started yet.")
        if session.get("busy"):
            raise RuntimeError("Wait for the interviewer to finish first.")
        session["busy"] = "reporting"
        session["error"] = None
        save_session(session)
    if background:
        threading.Thread(target=_finish_by_id, args=(session_id,), daemon=True).start()
    else:
        _finish_by_id(session_id)
    return load_session(session_id)


def _finish(session: dict) -> None:
    session["busy"] = "reporting"
    _log(session, "coach", "Interview over — preparing your report", "agent")
    try:
        report = CoachAgent().run(session, lambda m: _log(session, "coach", m))
        session["report"] = report
        session["status"] = "completed"
        session["ended_at"] = _now()
        session["busy"] = None
        added = add_to_deck(session)
        _log(session, "coach", f"Report ready. {added} questions added to your review deck.",
             "success")
    except SessionDeleted:
        return
    except Exception as exc:
        logger.exception("report failed")
        session["busy"] = None
        session["status"] = "completed"  # report stays None; end_session() retries it
        session["error"] = f"Report failed: {exc}"
        try:
            _log(session, "system", f"Report failed: {exc}", "error")
        except SessionDeleted:
            pass


def improve_answer(session_id: str, turn_index: int) -> str:
    """Rewrite the candidate's own answer into a stronger version, keeping their facts."""
    session = load_session(session_id)
    try:
        turn = session["turns"][turn_index]
    except (IndexError, TypeError):
        raise KeyError(turn_index)
    ev = turn.get("evaluation") or {}
    behavioral = turn["round"] in ("behavioral", "intro", "resume")
    cv = session.get("resume") or {}
    cv_facts = json.dumps({k: cv[k] for k in ("headline", "projects", "experience")
                           if cv.get(k)}, ensure_ascii=False)[:2500]
    raw = _chat(
        f"QUESTION: {turn['question']}\nCANDIDATE ANSWER: {turn.get('answer') or '(blank)'}\n"
        f"GAPS FOUND: {ev.get('gaps')}\n"
        f"CANDIDATE CV FACTS: {cv_facts if cv_facts != '{}' else 'none'}\n\n"
        "Rewrite the answer as the candidate, in first person, so it would score 90+. "
        "Technical explanations may be added freely. Personal details (employers, products, "
        "projects, dates, team sizes, metrics, outcomes) may come ONLY from the CANDIDATE "
        "ANSWER or CANDIDATE CV FACTS. Write any missing personal detail as a bracketed "
        "placeholder like [your metric] or [project name]; never invent one. "
        + ("Use clear STAR structure. " if behavioral else
           "Lead with the core idea, then mechanism, trade-offs and a real-world example. ")
        + "Keep it speakable in about 90 seconds.",
        system="You are an expert interview coach who never fabricates a candidate's "
               "experience.", max_tokens=1200, temperature=0.3)
    text = _strip_reasoning(raw or "")
    if not text or text.startswith("[Error"):
        raise RuntimeError("The coach is offline right now — try again shortly.")
    turn["improved_answer"] = text
    save_session(session)
    return text


def public_view(session: dict) -> dict:
    """Session as sent to the UI. Hides scores during a 'real' interview."""
    view = json.loads(json.dumps(session))
    view["current"] = current_question(session)
    view["round_labels"] = ROUND_TYPES
    real_mode = session["config"]["mode"] == "real" and session["status"] != "completed"
    for t in view.get("turns", []):
        ev = t.get("evaluation")
        if real_mode and ev:
            t["evaluation"] = {"acknowledgement": ev.get("acknowledgement", ""),
                               "hidden": True}
    if session["status"] != "completed":
        # The plan and the researched questions would reveal what is coming next.
        view["plan"] = [{"id": p["id"], "round": p["round"]} for p in session.get("plan", [])]
        if view.get("research"):
            view["research"]["questions"] = []
    return view


# ---------------------------------------------------------------------------
# Dashboard analytics
# ---------------------------------------------------------------------------

def dashboard() -> dict:
    sessions = list_sessions()
    done = [s for s in sessions if s.get("report") and s["report"].get("question_breakdown")]
    done_chrono = sorted(done, key=lambda s: s["created_at"])
    trend = [{"date": s["created_at"][:10], "score": s["report"]["overall_score"],
              "company": s["config"].get("company") or s["config"].get("role"),
              "id": s["id"]} for s in done_chrono]

    dims = {d: 0.0 for d in DIMENSIONS}
    rounds: dict[str, list[int]] = {}
    topics: dict[str, list[int]] = {}
    total_q = 0
    for s in done:
        for d in DIMENSIONS:
            dims[d] += s["report"]["dimension_scores"].get(d, 0)
        for t in s.get("turns", []):
            ev = t.get("evaluation")
            if not ev:
                continue
            total_q += 1
            rounds.setdefault(t["round"], []).append(ev["overall"])
            topic = (t.get("topic") or "").strip().lower()
            if topic:
                topics.setdefault(topic, []).append(ev["overall"])
    if done:
        dims = {d: round(v / len(done), 1) for d, v in dims.items()}

    weak = sorted(([k, round(sum(v) / len(v)), len(v)] for k, v in topics.items()),
                  key=lambda x: x[1])
    days = sorted({s["created_at"][:10] for s in sessions if s.get("turns")}, reverse=True)
    streak, cursor = 0, date.today()
    if days and days[0] < cursor.isoformat():
        cursor -= timedelta(days=1)  # nothing yet today: the streak is alive until midnight
    for d in days:
        if d == cursor.isoformat():
            streak += 1
            cursor -= timedelta(days=1)
        elif d < cursor.isoformat():
            break

    scores = [s["report"]["overall_score"] for s in done_chrono]
    recent, prior = scores[-3:], scores[-6:-3]
    deck = _load_deck()
    today = date.today().isoformat()
    return {
        "kpis": {
            "interviews": len(done),
            "questions_answered": total_q,
            "average_score": round(sum(scores) / len(scores)) if scores else None,
            "best_score": max(scores) if scores else None,
            "improvement": (round(sum(recent) / len(recent) - sum(prior) / len(prior))
                            if recent and prior else None),
            "streak_days": streak,
            "review_due": sum(1 for c in deck if c["due"] <= today),
            "review_total": len(deck),
        },
        "trend": trend,
        "dimensions": dims,
        "rounds": {r: round(sum(v) / len(v)) for r, v in rounds.items()},
        "weak_topics": [{"topic": t, "score": s, "count": c} for t, s, c in weak[:8]],
        "strong_topics": [{"topic": t, "score": s, "count": c} for t, s, c in weak[::-1][:5]
                          if s >= 70],
        "recent_sessions": [session_summary(s) for s in sessions[:12]],
        "round_labels": ROUND_TYPES,
    }


def question_bank() -> list[dict]:
    """Every real question gathered by research, newest first."""
    _ensure_dirs()
    out, seen = [], set()
    for p in sorted(_RESEARCH_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = _read_json(p)
        except (OSError, json.JSONDecodeError):
            continue
        for q in data.get("questions", []):
            key = q["question"].lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(dict(q, research=p.stem, found_at=data.get("at", "")))
    return out


def profile_hint() -> dict:
    """Prefill for the setup form from ABOUT_ME.md."""
    text = _ABOUT_ME.read_text(encoding="utf-8") if _ABOUT_ME.exists() else ""
    m = re.search(r"Target roles[^:]*:\s*(.+)", text)
    roles = [r.strip() for r in m.group(1).split(",")] if m else []
    return {"target_roles": roles[:6], "has_cv": any(_CV_DIR.glob("*.pdf")) if _CV_DIR.exists()
            else False, "books": [b.get("name") or b.get("book_name", "") for b in _list_books()]}
