"""
Daily YouTube Shorts service for Veronica AI.

Once a day (on startup, then re-checked every hour while Veronica runs) it:

  1. picks the next unused "Python (Basic)" problem from HackerRank,
  2. writes a solution and test cases with the LLM, RUNS them locally and only
     continues when every case passes (NotebookLM cannot run code, so the real
     output is handed to it),
  3. creates a Google NotebookLM notebook from that lesson and generates a
     Video Overview that teaches the solution step by step (when Gemini Notebook
     queues it, "Scheduled for after 4am", that time is saved, the browser is
     closed and the scheduler reopens the same notebook at that time),
  4. downloads the video, converts it to a vertical 1080x1920 Short (<= 3 min),
  5. asks Gemini (gemini.google.com) for a thumbnail image (best-effort),
  6. uploads it with that thumbnail to the YouTube channel through YouTube Studio.

Steps 3, 5 and 6 drive the Shorts Edge profile (browser_service), so Boss must be
signed in to Google (NotebookLM, Gemini thumbnails, YouTube) there once. Progress lives in data/shorts/state.json and
every run keeps its files in data/shorts/<date>-<slug>/.
"""

import atexit
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Callable, Optional

import requests
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_PROJECT_DIR = PROJECT_ROOT
_SHORTS_DIR = _PROJECT_DIR / "data" / "shorts"
_STATE_PATH = _SHORTS_DIR / "state.json"
_CONFIG_PATH = _SHORTS_DIR / "config.json"

_DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "channel_id": "UCPMf0PGmGgqSFo2wff5GzTA",
    "visibility": "public",  # public | unlisted | private
    "max_seconds": 90,  # target length of the posted Short (YouTube allows up to 180)
    "max_attempts_per_day": 3,
    "video_format": "short",  # Gemini Notebook format: short (vertical) | explainer | cinematic
    "thumbnail": True,  # Gemini draws a custom thumbnail (skipped if it fails)
    "facebook": False,  # also post each Short on Boss's Facebook Page as a Reel (Graph API)
    "x": False,  # also post the YouTube/Facebook links of each Short on Boss's X account (x.com, Shorts Edge)
}

_HR_BASE = "https://www.hackerrank.com"
_HR_LIST = _HR_BASE + "/rest/contests/master/tracks/python/challenges"
_HR_SKILL = "Python (Basic)"
_HR_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# Boss's audience is Indian: every video (daily Short, topic and Story Vault
# videos) is NARRATED IN HINDI. YouTube then auto-translates the Hindi captions
# (and can auto-dub) for English viewers; youtube_api.localize_video marks the
# audio as Hindi and adds Hindi + English titles.
VIDEO_LANGUAGE = os.environ.get("VERONICA_VIDEO_LANGUAGE", "Hindi")
INDIAN_TONE = (
    f"LANGUAGE: narrate the WHOLE video in simple, spoken {VIDEO_LANGUAGE} (everyday Hindi as Indians speak it, "
    "not heavy Sanskrit words). Keep technical words, code, variable names and program outputs in English exactly "
    "as in the source. Audience: Indian students and freshers; sound like a friendly Indian teacher ('chaliye', "
    "'dekhiye', 'samjhe?', 'bas itna sa'). Use Indian examples (rupees, UPI, Flipkart orders, IPL scores, Indian "
    "names and cities)."
)
# Boss's request: every video sounds engaging and attractive, like a happy Indian woman.
NARRATOR_VOICE = (
    "VOICE: a single narrator, a young Indian woman with a happy, warm, smiling and energetic voice - expressive, "
    "lively, friendly, like a favourite didi explaining to you; vary the pace, add small natural reactions "
    "('wah!', 'arre!', 'hai na?'), and end on an upbeat note asking viewers to like, comment and follow."
)
INDIAN_TONE = INDIAN_TONE + " " + NARRATOR_VOICE


def style_note(kind: str) -> str:
    """INDIAN_TONE plus what the growth agent learned works for this kind of
    video ('hackerrank', 'story', 'topic'); never fails."""
    try:
        from veronica.content.growth_agent import content_rules_text

        rules = content_rules_text(kind)
    except Exception:
        rules = ""
    return INDIAN_TONE + (f" WHAT OUR AUDIENCE RESPONDS TO: {rules}" if rules else "")


_NOTEBOOKLM_URL = "https://notebook.google.com/"  # "Gemini Notebook", formerly NotebookLM
_CHECK_INTERVAL_S = 3600
_STARTUP_DELAY_S = 60
_VIDEO_POLL_S = 90
_VIDEO_WAIT_S = 45 * 60
_QUEUED_CHECK_S = 10 * 60  # "Generate later": look for a while, then come back hourly
_MAX_VIDEO_WAIT_H = 36
_UPLOAD_WAIT_S = 15 * 60
_SOLVE_ATTEMPTS = 3
_TEST_TIMEOUT_S = 10

_lock = threading.Lock()  # guards state.json
_run_lock = threading.Lock()  # one pipeline at a time
_scheduler_started = False
_current_step = ""


class _NeedsUser(RuntimeError):
    """Something only Boss can fix (sign in to Google, a captcha, ...)."""


class _VideoPending(RuntimeError):
    """The video was started but isn't ready yet; the hourly check resumes it."""


class _Interrupted(RuntimeError):
    """Veronica is shutting down; the run resumes from its saved files next time."""


class _VideoNotStarted(RuntimeError):
    """Starting the video failed before Generate was clicked: no video exists."""


# ---------------------------------------------------------------------------
# The Shorts job's own browser
# ---------------------------------------------------------------------------
# A run takes 15-45 minutes. On the shared Edge window any new browser request
# from Boss cancelled it (and two tasks can't drive one tab), so the job gets a
# separate Edge with its own profile, owner thread and window. Nothing else
# touches it; it is only stopped when the run ends or Veronica shuts down.

_SHORTS_PROFILE = Path(os.environ.get("LOCALAPPDATA", str(_PROJECT_DIR / "data"))) / "VeronicaShortsProfile"
_shutdown = threading.Event()
_browser = None
_browser_lock = threading.Lock()

# Copying these is pointless (caches) or impossible while Edge runs (locks).
_PROFILE_SKIP = shutil.ignore_patterns(
    "Cache", "Code Cache", "GPUCache", "GrShaderCache", "ShaderCache", "DawnCache", "DawnGraphiteCache",
    "CacheStorage", "ScriptCache", "Crashpad", "Singleton*", "*.lock", "LOCK", "lockfile", "*.tmp",
    "BrowserMetrics*", "component_crx_cache", "extensions_crx_cache",
)


def _seed_profile() -> None:
    """First run: start from a copy of Veronica's main Edge profile so the Google
    sign-in (Gemini Notebook, YouTube Studio) usually carries over. Files Edge
    keeps locked are skipped; if the sign-in doesn't carry over, Boss signs in
    once in the Shorts window."""
    from veronica.integrations import browser_service as bs

    main = Path(bs.EDGE_USER_DATA)
    if _SHORTS_PROFILE.exists() or not main.is_dir():
        return
    try:
        shutil.copytree(main, _SHORTS_PROFILE, ignore=_PROFILE_SKIP, ignore_dangling_symlinks=True)
    except shutil.Error as exc:  # some files locked by the running Edge: fine
        logger.info("Shorts profile seeded with %d file(s) skipped", len(exc.args[0]) if exc.args else 0)
    except Exception as exc:
        logger.warning("Could not seed the Shorts browser profile (%s); Boss will sign in there once.", exc)
    logger.info("Shorts browser profile created at %s", _SHORTS_PROFILE)


def _get_browser():
    """The Shorts job's own BrowserSession (separate Edge, separate thread)."""
    global _browser
    with _browser_lock:
        if _browser is None:
            from veronica.integrations import browser_service as bs

            _seed_profile()
            _browser = bs.BrowserSession(str(_SHORTS_PROFILE), name="shorts-browser")
        return _browser


def _goto(sess, url: str) -> None:
    def _go():
        sess._page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        sess._settle()

    sess.submit(_go)


def _check_shutdown() -> None:
    if _shutdown.is_set():
        raise _Interrupted("Veronica is shutting down.")


class _UploadStuck(RuntimeError):
    """Studio refused to move on; the upload form is left open for Boss."""


def _close_browser() -> None:
    _shutdown.set()
    if _browser is not None and _browser.is_running:
        _browser.stop()


atexit.register(_close_browser)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _load_json(path: Path, default: dict) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            for key, value in default.items():
                data.setdefault(key, value)
            return data
    except Exception:
        logger.warning("Corrupt %s - using defaults", path.name)
    return json.loads(json.dumps(default))


def _save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _config() -> dict:
    cfg = _load_json(_CONFIG_PATH, _DEFAULT_CONFIG)
    if not _CONFIG_PATH.exists():
        _save_json(_CONFIG_PATH, cfg)
    return cfg


def _state() -> dict:
    return _load_json(_STATE_PATH, {"used": [], "runs": [], "progress": {}})


# ---------------------------------------------------------------------------
# Per-problem progress: never start the same notebook, video or upload twice
# ---------------------------------------------------------------------------
# Run records are per day, but the work for one problem can span attempts and
# days (a failure, a restart, a slow video). Everything that creates something
# outside this PC is recorded here per problem *before* it is created, so a
# retry reopens the same notebook and waits for the same video instead of
# making a duplicate:
#   notebook_url      the Gemini Notebook created for this problem
#   source_added      the lesson text is in that notebook
#   video_started_at  Generate was clicked (or about to be) for the video
#   video_attempts    how many videos were deliberately started (cap: 2)
#   upload_started_at the file was handed to YouTube Studio
#   uploaded_url      the Short is published

_MAX_VIDEO_ATTEMPTS = 2


def _progress(slug: str) -> dict:
    return dict(_state().get("progress", {}).get(slug) or {})


def _set_progress(slug: str, **fields) -> dict:
    """Merge fields into the problem's progress (None removes a key) and persist."""
    with _lock:
        state = _state()
        prog = state.setdefault("progress", {}).setdefault(slug, {})
        for key, value in fields.items():
            if value is None:
                prog.pop(key, None)
            else:
                prog[key] = value
        _save_json(_STATE_PATH, state)
        return dict(prog)


def _unfinished_slug(state: dict) -> Optional[str]:
    """A problem whose notebook/video/upload was started but never posted."""
    for slug, prog in (state.get("progress") or {}).items():
        if slug.startswith(("topic-", "story-")):
            continue  # topic / Story Vault videos are not HackerRank problems
        if slug not in state["used"] and not prog.get("uploaded_url") and prog:
            return slug
    return None


def _problem_dir(slug: str) -> Path:
    """One folder per problem (not per day), so a run continued the next day
    reuses the verified lesson and any downloaded video. Older per-day folders
    (<date>-<slug>) are folded in once."""
    folder = _SHORTS_DIR / slug
    folder.mkdir(parents=True, exist_ok=True)
    for old in sorted(_SHORTS_DIR.glob(f"????-??-??-{slug}"), reverse=True):  # newest first
        for name in ("lesson.json", "solution.py", "notebooklm.mp4", "short.mp4"):
            if (old / name).exists() and not (folder / name).exists():
                shutil.copy2(old / name, folder / name)
    return folder


class _ProcessLock:
    """One pipeline across processes too (e.g. two Veronica windows open): an
    OS lock on a file, released automatically if the process dies."""

    def __init__(self, path: Path):
        self.path = path
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None


def _today_run(state: dict) -> Optional[dict]:
    today = date.today().isoformat()
    for run in reversed(state["runs"]):
        if run.get("date") == today:
            return run
    return None


def _update_run(run: dict, **fields) -> None:
    """Merge fields into today's run record and persist it."""
    with _lock:
        state = _state()
        for i, existing in enumerate(state["runs"]):
            if existing.get("date") == run["date"] and existing.get("slug") == run["slug"]:
                run.update(fields)
                state["runs"][i] = run
                break
        else:
            run.update(fields)
            state["runs"].append(run)
        if fields.get("status") == "uploaded" and run["slug"] not in state["used"]:
            state["used"].append(run["slug"])
        state["runs"] = state["runs"][-200:]
        _save_json(_STATE_PATH, state)


# ---------------------------------------------------------------------------
# Dashboard (UI/CONNECT.md: agent id "youtube", threads.shorts)
# ---------------------------------------------------------------------------

_UI_AGENT = "youtube"


def _ui(*events: dict) -> None:
    try:
        from veronica.core.veronica_ui_bridge import emit

        for event in events:
            emit(event)
    except Exception:
        pass


def _threads_event() -> dict:
    """Today's Short for the dashboard's Threads panel."""
    cfg = _config()
    state = _state()
    run = _today_run(state) or {}
    status = run.get("status") or ("idle" if cfg.get("enabled") else "off")
    if _run_lock.locked():
        status = "running"
    shorts = {"status": status, "posted": len(state["used"])}
    for key, value in (("step", _current_step or run.get("step")), ("problem", run.get("name")),
                       ("url", run.get("youtube_url"))):
        if value:
            shorts[key] = value
    return {"type": "threads", "threads": {"shorts": shorts}}


def _agent_snapshot() -> Optional[dict]:
    """Keep the node lit for a dashboard that connects while a run is going."""
    if not _run_lock.locked():
        return None
    return {"type": "agent", "id": _UI_AGENT, "status": "active",
            "task": "Making today's YouTube Short", "action": _current_step}


def _step(run: dict, name: str) -> None:
    global _current_step
    _current_step = name
    logger.info("Daily short [%s]: %s", run.get("slug"), name)
    _update_run(run, step=name)
    _ui(
        {"type": "agent", "id": _UI_AGENT, "status": "active",
         "task": f"Short: {run.get('name') or run.get('slug')}", "action": name},
        {"type": "log", "label": f"YouTube Short: {name}", "tone": "agent"},
        _threads_event(),
    )


# ---------------------------------------------------------------------------
# 1. HackerRank problem
# ---------------------------------------------------------------------------

def _html_to_text(body: str) -> str:
    body = re.sub(r"(?is)<(style|script|svg)[^>]*>.*?</\1>", "", body or "")
    body = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|pre|tr)>", "\n", body)
    text = html.unescape(re.sub(r"<[^>]+>", "", body))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _list_basic_slugs() -> list[str]:
    """All Python (Basic) problems in HackerRank's own (easiest-first) order."""
    slugs: list[str] = []
    offset = 0
    while True:
        resp = requests.get(
            _HR_LIST,
            params={"offset": offset, "limit": 50, "filters[skills][]": _HR_SKILL},
            headers=_HR_HEADERS,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        models = data.get("models") or []
        slugs.extend(m["slug"] for m in models if m.get("slug"))
        offset += len(models)
        if not models or offset >= int(data.get("total") or 0):
            return slugs


def _parse_samples(text: str) -> list[dict]:
    """Sample Input N / Sample Output N pairs from the statement text."""
    pattern = re.compile(
        r"Sample Input\s*\d*\s*\n(.*?)\n\s*Sample Output\s*\d*\s*\n(.*?)(?=\n\s*(?:Explanation|Sample Input)|\Z)",
        re.S,
    )
    return [
        {"input": inp.strip("\n") + "\n", "expected": out.strip()}
        for inp, out in pattern.findall(text)
        if out.strip()
    ]


def fetch_problem(slug: str) -> dict:
    resp = requests.get(f"{_HR_BASE}/rest/contests/master/challenges/{slug}", headers=_HR_HEADERS, timeout=30)
    resp.raise_for_status()
    m = resp.json()["model"]
    body_text = _html_to_text(m.get("body_html", ""))
    return {
        "slug": slug,
        "name": m.get("name") or slug,
        "difficulty": m.get("difficulty_name") or "",
        "url": f"{_HR_BASE}/challenges/{slug}/problem",
        "statement": m.get("problem_statement") or body_text,
        "input_format": m.get("input_format") or "",
        "output_format": m.get("output_format") or "",
        "constraints": m.get("constraints") or "",
        "body_text": body_text,
        "template": "\n".join(
            p for p in (m.get("python3_template_head"), m.get("python3_template"), m.get("python3_template_tail")) if p
        ),
        "samples": _parse_samples(body_text),
    }


def pick_next_problem(used: list[str]) -> dict:
    for slug in _list_basic_slugs():
        if slug not in used:
            return fetch_problem(slug)
    raise RuntimeError("Every HackerRank Python (Basic) problem has already been posted.")


# ---------------------------------------------------------------------------
# 2. Solve and verify locally
# ---------------------------------------------------------------------------

_SOLVE_SYSTEM = (
    "You are a patient Python teacher who writes clean, beginner-friendly HackerRank solutions. "
    "Reply with ONE JSON object only, no markdown fences."
)


def _solve_prompt(problem: dict, feedback: str) -> str:
    samples = json.dumps(problem["samples"], ensure_ascii=False)
    return f"""Solve this HackerRank problem in Python 3 for a teaching video aimed at beginners.

PROBLEM: {problem['name']} ({problem['difficulty']})
STATEMENT (markdown, $..$ is LaTeX):
{problem['statement'][:4000]}

INPUT FORMAT: {problem['input_format'][:1500]}
OUTPUT FORMAT: {problem['output_format'][:1500]}
CONSTRAINTS: {problem['constraints'][:800]}

FULL PAGE TEXT (for examples):
{problem['body_text'][:3000]}

HACKERRANK CODE STUB (keep its function names; your program must also include the stub's input/print part):
{problem['template'] or '(none - read stdin, print to stdout)'}

SAMPLE TESTS (must pass): {samples}
{feedback}
Return JSON with keys:
  "code": a COMPLETE runnable Python 3 program that reads stdin and prints the answer, simple and readable, with short comments,
  "idea": 2-3 sentences explaining the key idea in plain English,
  "steps": list of 3-6 short strings, the approach step by step,
  "line_by_line": list of {{"line": "<code line>", "why": "<what it does>"}} for the important lines,
  "tests": list of 4-6 extra test cases {{"input": "<exact stdin>", "expected": "<exact stdout>"}} including edge cases within the constraints,
  "common_mistake": one common beginner mistake for this problem.
"""


def _extract_json(raw: str) -> dict:
    raw = re.sub(r"(?s)<think>.*?</think>", "", raw or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("No JSON object in the model reply.")
    return json.loads(raw[start : end + 1])


def _norm_output(s: str) -> str:
    return "\n".join(line.rstrip() for line in str(s).strip().splitlines())


def _run_tests(code_path: Path, tests: list[dict]) -> list[dict]:
    results = []
    for i, case in enumerate(tests, 1):
        stdin = str(case.get("input", ""))
        if not stdin.endswith("\n"):
            stdin += "\n"
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(code_path)],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=_TEST_TIMEOUT_S,
                cwd=str(code_path.parent),
            )
            got = proc.stdout
            err = proc.stderr.strip()[-400:]
        except subprocess.TimeoutExpired:
            got, err = "", f"timed out after {_TEST_TIMEOUT_S}s"
        expected = str(case.get("expected", ""))
        results.append({
            "case": i,
            "input": stdin.rstrip("\n"),
            "expected": expected.strip(),
            "got": got.strip(),
            "passed": _norm_output(got) == _norm_output(expected) and not (err and not got),
            "error": err,
        })
    return results


def _accept_results(results: list[dict], official: int) -> Optional[list[dict]]:
    """
    The cases to show in the video, or None if the solution is not trusted.

    The model writes both the code and the extra cases' expected outputs, and in
    practice the expectations are the weaker half (e.g. "5 -> Not Weird" when
    the statement says odd numbers are Weird). So when the code passes every
    official HackerRank sample, an extra case that ran cleanly but disagrees is
    dropped rather than failing the run. A crash, a failing official sample, or
    disagreement on most extra cases still rejects the code.
    """
    if all(r["passed"] for r in results):
        return results
    if official == 0 or not all(r["passed"] for r in results[:official]):
        return None
    extra = results[official:]
    if any(r["error"] and not r["got"] for r in extra):
        return None
    agreed = [r for r in extra if r["passed"]]
    if len(agreed) * 2 < len(extra) or len(results[:official]) + len(agreed) < 3:
        return None
    return results[:official] + agreed


def solve_and_verify(problem: dict, run_dir: Path) -> dict:
    """LLM solution + tests, executed locally; retries with the failures as feedback."""
    from veronica.core.llm_router import fast_chat

    feedback = ""
    last_error = ""
    for attempt in range(1, _SOLVE_ATTEMPTS + 1):
        # "general" rather than "code": the code route's reasoning model streamed
        # for 10+ minutes in testing. Basic problems don't need a heavy model, and
        # the test run below catches wrong answers.
        raw = fast_chat(_solve_prompt(problem, feedback), task_type="general", system_prompt=_SOLVE_SYSTEM,
                        temperature=0.2, max_tokens=4096)
        try:
            lesson = _extract_json(raw)
            code = str(lesson["code"]).strip() + "\n"
        except Exception as exc:
            last_error = f"unreadable reply: {exc}"
            feedback = "\nYOUR PREVIOUS REPLY WAS NOT VALID JSON. Return only the JSON object.\n"
            continue

        code_path = run_dir / "solution.py"
        code_path.write_text(code, encoding="utf-8")
        # The statement's samples come first and are the ground truth.
        tests, seen = [], set()
        for t in problem["samples"] + [t for t in lesson.get("tests") or [] if isinstance(t, dict)]:
            key = str(t.get("input", "")).strip()
            if key not in seen:
                seen.add(key)
                tests.append(t)
        if not tests:
            last_error = "no test cases"
            feedback = "\nYou returned no tests. Include 4-6 tests.\n"
            continue
        official = min(len(problem["samples"]), len(tests))
        results = _run_tests(code_path, tests)
        kept = _accept_results(results, official)
        if kept is not None:
            dropped = len(results) - len(kept)
            if dropped:
                logger.info("Daily short: dropped %d extra case(s) whose expected output disagreed "
                            "with code that passes every official sample", dropped)
            for i, r in enumerate(kept, 1):
                r["case"] = i
            lesson["code"] = code
            lesson["results"] = kept
            logger.info("Daily short: solution passed %d/%d cases on attempt %d", len(kept), len(kept), attempt)
            return lesson
        failed = [r for r in results if not r["passed"]]
        last_error = f"{len(failed)}/{len(results)} cases failed"
        feedback = (
            "\nYOUR PREVIOUS SOLUTION FAILED THESE CASES WHEN RUN (fix the code, or the expected output if it was "
            "wrong):\n" + json.dumps(failed[:4], ensure_ascii=False)[:2500] + "\nPrevious code:\n" + code[:2500] + "\n"
        )
    raise RuntimeError(f"Could not produce a solution that passes every test ({last_error}).")


# ---------------------------------------------------------------------------
# 3. NotebookLM source + prompt
# ---------------------------------------------------------------------------

def build_source(problem: dict, lesson: dict) -> str:
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(lesson.get("steps") or [], 1))
    lines = "\n".join(
        f"- `{item.get('line', '')}` -> {item.get('why', '')}"
        for item in lesson.get("line_by_line") or []
        if isinstance(item, dict)
    )
    results = lesson["results"]
    table = "\n".join(
        f"| {r['case']} | `{r['input'].replace(chr(10), ' / ')}` | `{r['expected'].replace(chr(10), ' / ')}` "
        f"| `{r['got'].replace(chr(10), ' / ')}` | PASSED |"
        for r in results
    )
    samples = "\n\n".join(
        f"Sample input {i}:\n```\n{smp['input'].rstrip()}\n```\nExpected output {i}:\n```\n{smp['expected']}\n```"
        for i, smp in enumerate(problem.get("samples") or [])
    )
    return f"""# HackerRank Python: {problem['name']}

STYLE FOR THE VIDEO: {style_note("hackerrank")}

THIS LESSON SOLVES ONE SPECIFIC HACKERRANK PROBLEM, "{problem['name']}". It is not a general lesson on the
topic: the video must explain this exact task, show this exact code and run these exact test cases.

Difficulty: {problem['difficulty']}  |  Problem link: {problem['url']}

## The problem (exact task)
{_plain(problem['statement'], 2000)}

## Sample input and output
{samples or '(see the test cases below)'}

### Input format
{problem['input_format']}

### Output format
{problem['output_format']}

### Constraints
{problem['constraints']}

## The key idea
{lesson.get('idea', '')}

## Approach, step by step
{steps}

## The complete Python solution
```python
{lesson['code'].rstrip()}
```

## What each important line does
{lines}

## Running the code: every test case passes
The solution above was actually executed with Python 3 on these inputs. These are the real outputs.

| Case | Input | Expected output | Our output | Result |
|---|---|---|---|---|
{table}

Result: {len(results)} out of {len(results)} test cases PASSED.

## Common beginner mistake
{lesson.get('common_mistake', '')}
"""


def _plain(md: str, limit: int) -> str:
    """Statement markdown -> one plain line (no LaTeX $, links, HTML or backticks)."""
    text = re.sub(r"<sub>.*?</sub>", "", md or "", flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace(r"\le", "<=").replace(r"\ge", ">=")
    text = text.replace("$", "").replace("`", "").replace("**", "")
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def video_prompt(problem: dict, case_count: int, samples: list[dict] | None = None) -> str:
    """The "Describe your own" text. It restates the exact task: with only the
    problem's name, the hosts taught "if-else in Python" in general."""
    sample = (samples or problem.get("samples") or [{}])[0]
    example = ""
    if sample.get("input"):
        example = (f" Sample: input {sample['input'].strip()!r} must print {sample.get('expected', '').strip()!r}.")
    return (
        f"Solve the ONE specific HackerRank problem '{problem['name']}' from the source, step by step, for "
        f"beginners. The exact task: {_plain(problem.get('statement', ''), 450)}{example} "
        "Do NOT give a general lesson on the topic; every minute must be about this exact problem. "
        "Keep it under 90 seconds, fast-paced, very simple language: "
        "1) the task and the sample input/output; 2) the idea; 3) the Python code from the source on screen, "
        f"line by line; 4) running it: all {case_count} test cases PASS, with the exact outputs from the source; "
        "5) one common mistake. Use only the code and outputs in the source. " + style_note("hackerrank")
    )


# ---------------------------------------------------------------------------
# 4. NotebookLM in Edge
# ---------------------------------------------------------------------------

_NB_CONTEXT = """YOU ARE WORKING IN GOOGLE'S "GEMINI NOTEBOOK" APP (formerly NotebookLM, notebook.google.com) for the
user, on their own account. Creating notebooks, adding sources and generating / downloading Video Overviews there
is approved.
WHAT THE APP LOOKS LIKE:
  - Home "My notebooks": a "+ New notebook" button at the top right.
  - A new notebook opens a dialog "Create Audio and Video Overviews from ..." with a "Search the web for new
    sources" box and chips: Upload files, Websites, Books, Drive, Copied text. Our source is "Copied text".
  - Inside a notebook: "Sources" panel on the left ("+ Add sources"), "Studio" panel on the right with tiles
    Audio Overview, Slide deck, Video Overview, Mind Map, Reports, Flashcards, Quiz, Infographic, Data table.
  - Hovering the Video Overview tile shows a pencil that opens "Customise Video Overview": Format cards
    Cinematic (selected by default) / Short (vertical) / Explainer, a Sources picker, "What should the video
    focus on?" with suggestion chips and a "Customised topic" box ("Describe your own"), and a Generate button.
NEVER type anything into the "Search the web for new sources" box and never start "Fast research" / web research.
NEVER open, edit or delete the user's other notebooks.
EXTRA ACTION available on this task:
  {"do": "paste_source", "ref": N}  - puts the whole lesson text into the text field with ref N
  (use it on the big "Paste text here" box that appears after clicking "Copied text"; never type the lesson).
  {"do": "paste_prompt", "ref": N}  - puts the video instructions into the text field with ref N
  (use it on the Video Overview customize box that asks what the video should focus on).
If the page asks you to sign in to Google or solve a captcha, stop with status NEEDS_USER."""


# Fixed steps for the screens above. Each returns normally on success and raises
# when the page doesn't look as expected; the caller then hands that step to
# the vision agent, so a UI change degrades to "slower", not "broken".

def _visible(locator):
    """First visible match of a locator, or None."""
    for i in range(min(locator.count(), 20)):
        item = locator.nth(i)
        try:
            if item.is_visible():
                return item
        except Exception:
            continue
    return None


def _wait_visible(page, make_locator: Callable, timeout_s: float):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        found = _visible(make_locator())
        if found is not None:
            return found
        page.wait_for_timeout(500)
    return None


def _det_new_notebook(sess) -> None:
    page = sess._page
    if "accounts.google.com" in page.url:
        raise _NeedsUser("Gemini Notebook needs Boss to sign in to Google in the separate Shorts Edge window (Veronica's main browser is not used for Shorts).")
    button = _wait_visible(
        page, lambda: page.get_by_role("button", name=re.compile(r"new notebook|create new", re.I)), 30)
    if button is None:
        raise LookupError("'New notebook' button not found")
    button.click()
    # The page first goes to the placeholder /notebook/creating; wait for the real id.
    page.wait_for_url(_is_real_notebook_url, timeout=90_000)
    sess._settle()


def _is_real_notebook_url(url: str) -> bool:
    """True for https://notebook.google.com/notebook/<id>, not the temporary /notebook/creating."""
    m = re.search(r"/notebook/([^/?#]+)", url or "")
    return bool(m) and m.group(1).lower() != "creating"


def _wait_real_notebook_url(sess, timeout_s: float = 90) -> str:
    """URL of the open notebook once it has its real id (raises if it never gets one)."""
    def _wait():
        if not _is_real_notebook_url(sess._page.url):
            sess._page.wait_for_url(_is_real_notebook_url, timeout=timeout_s * 1000)
        # Without "?addSource=true": reopening with it pops the add-source dialog over the Studio panel.
        return re.split(r"[?#]", sess._page.url)[0]

    return sess.submit(_wait)


def _det_add_copied_text(sess, source: str) -> None:
    page = sess._page
    chip = _wait_visible(page, lambda: page.get_by_text("Copied text", exact=True), 20)
    if chip is None:
        # The add-source dialog isn't open (e.g. it was dismissed): open it.
        add = _visible(page.get_by_role("button", name=re.compile(r"add sources?", re.I)))
        if add is None:
            raise LookupError("'Copied text' / 'Add sources' not found")
        add.click()
        chip = _wait_visible(page, lambda: page.get_by_text("Copied text", exact=True), 15)
        if chip is None:
            raise LookupError("'Copied text' not found")
    chip.click()
    box = _wait_visible(page, lambda: page.locator("[role=dialog] textarea, mat-dialog-container textarea"), 15)
    if box is None:
        raise LookupError("copied-text box not found")
    box.fill(source)
    insert = _wait_visible(page, lambda: page.get_by_role("button", name=re.compile(r"^\s*insert\s*$", re.I)), 10)
    if insert is None:
        raise LookupError("'Insert' button not found")
    insert.click()
    # The empty-state text goes away once the source is saved.
    page.get_by_text("Saved sources will appear here").wait_for(state="hidden", timeout=60_000)
    sess._settle()


_VIDEO_FORMATS = {"short": "Short", "explainer": "Explainer", "cinematic": "Cinematic"}

# Is the format card around this title selected? true / false when the card
# says so (aria-checked/selected/pressed, its own radio, a "selected" class),
# null when the markup doesn't tell - then the length check after download is
# the safety net.
_JS_CARD_SELECTED = r"""
(el) => {
  let n = el;
  for (let i = 0; i < 7 && n && n !== document.body; i++, n = n.parentElement) {
    for (const attr of ['aria-checked', 'aria-selected', 'aria-pressed']) {
      const v = n.getAttribute && n.getAttribute(attr);
      if (v === 'true') return true;
      if (v === 'false') return false;
    }
    const radios = n.querySelectorAll ? n.querySelectorAll('input[type=radio], input[type=checkbox]') : [];
    if (radios.length === 1) return radios[0].checked;
    if (radios.length > 1) break;  // reached the group of all cards
    const cls = typeof n.className === 'string' ? n.className : '';
    if (/(^|[\s_-])(selected|checked|active)($|[\s_-])/i.test(cls)) return true;
  }
  return null;
}
"""


# Which Format card is selected, worked out from the three cards together so it
# doesn't depend on exact markup: finds each card from its description, then
# trusts aria state / a radio, else a check icon, else the one card whose
# background differs from the other two (the selected one is tinted blue).
# Returns the selected card's title, or null.
_JS_SELECTED_FORMAT = r"""
(hints) => {
  const dlg = [...document.querySelectorAll('[role=dialog], mat-dialog-container')].pop() || document.body;
  const find = (needle) => {
    const w = document.createTreeWalker(dlg, NodeFilter.SHOW_TEXT);
    let t;
    while ((t = w.nextNode())) if (t.textContent.toLowerCase().includes(needle)) return t.parentElement;
    return null;
  };
  const labels = Object.keys(hints);
  const descs = labels.map(l => find(hints[l]));
  if (descs.some(d => !d)) return null;
  // Card = the ancestor of a description just below the lowest common ancestor of all three.
  const contains = (n) => descs.every(d => n.contains(d));
  let group = descs[0];
  while (group && !contains(group)) group = group.parentElement;
  if (!group) return null;
  const cards = descs.map(d => { let n = d; while (n.parentElement !== group) n = n.parentElement; return n; });
  const attrState = (card) => {
    for (const n of [card, ...card.querySelectorAll('*')]) {
      for (const a of ['aria-checked', 'aria-selected', 'aria-pressed']) {
        const v = n.getAttribute(a);
        if (v === 'true') return true;
      }
      if (n.matches && n.matches('input[type=radio]:checked, input[type=checkbox]:checked')) return true;
    }
    return false;
  };
  let hits = cards.map(attrState);
  if (hits.filter(Boolean).length === 1) return labels[hits.indexOf(true)];
  const hasCheck = (card) => [...card.querySelectorAll('mat-icon, i, span, svg')].some(
    n => /^(check|check_circle|done)$/i.test((n.textContent || '').trim()) ||
         /check/i.test(n.getAttribute('data-icon') || n.getAttribute('fonticon') || n.getAttribute('data-mat-icon-name') || ''));
  hits = cards.map(hasCheck);
  if (hits.filter(Boolean).length === 1) return labels[hits.indexOf(true)];
  // First painted background on the way from the description up to its card.
  const bgOf = (i) => {
    for (let n = descs[i]; n; n = n.parentElement) {
      const bg = getComputedStyle(n).backgroundColor;
      if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') return bg;
      if (n === cards[i]) break;
    }
    return 'none';
  };
  const bgs = cards.map((_, i) => bgOf(i));
  const odd = bgs.filter(b => bgs.filter(x => x === b).length === 1);
  if (odd.length === 1) return labels[bgs.indexOf(odd[0])];
  return null;
}
"""

_FORMAT_HINTS = {  # words from each card's description, another way to hit the card
    "Short": "bite-sized",
    "Explainer": "structured, comprehensive",
    "Cinematic": "rich, immersive",
}
_GENERATE_BUTTON = re.compile(r"^\s*generate(\s+(now|later))?\s*$", re.I)


def _det_wait_notebook_ready(sess) -> None:
    """Block while NotebookLM shows "Creating your notebook..."; reload once if it is stuck."""
    page = sess._page
    creating = lambda: page.get_by_text(re.compile(r"creating your notebook", re.I))
    for attempt in range(2):
        deadline = time.time() + 60
        while time.time() < deadline:
            if _visible(creating()) is None:
                return
            page.wait_for_timeout(1000)
        if attempt == 0:
            logger.warning("Daily short: notebook still 'Creating' after 60s; reloading the page")
            page.reload()
            page.wait_for_timeout(3000)
    raise LookupError("Notebook never finished being created")


def _det_open_customise(sess) -> None:
    """Open "Customise Video Overview" from the Studio panel's Video Overview tile."""
    _det_wait_notebook_ready(sess)
    page = sess._page
    tile = _wait_visible(page, lambda: page.get_by_text("Video Overview", exact=True), 45)
    if tile is None:
        raise LookupError("'Video Overview' tile not found")
    tile.hover()
    page.wait_for_timeout(600)
    customize = _visible(page.get_by_role("button", name=re.compile(r"customi[sz]e.*video", re.I)))
    if customize is None:
        raise LookupError("Video Overview customise button not found")
    customize.click()
    if _wait_visible(page, lambda: page.get_by_text(re.compile(r"customi[sz]e video overview", re.I)), 15) is None:
        raise LookupError("'Customise Video Overview' dialog did not open")


def _det_select_format(sess, label: str) -> Optional[bool]:
    """Select a Format card. True = confirmed selected, False = could not select it,
    None = clicked but the page's markup doesn't say which card is selected (the
    caller then has the vision agent check the check mark)."""
    page = sess._page
    name = re.compile(rf"^\s*{re.escape(label)}\b", re.I)
    hints = {k: v.lower() for k, v in _FORMAT_HINTS.items()}

    def _selected_label() -> Optional[str]:
        try:
            return page.evaluate(_JS_SELECTED_FORMAT, hints)
        except Exception:
            return None

    current = _selected_label()
    if current == label:
        return True
    # Click the card itself: its description text, then its title (the title
    # element also holds the icon and "New!" badge, so exact text can miss it).
    for make in (lambda: page.get_by_text(_FORMAT_HINTS.get(label, label)),
                 lambda: page.get_by_text(name)):
        target = _visible(make())
        if target is None:
            continue
        try:
            target.click(timeout=3000)
        except Exception:
            continue
        page.wait_for_timeout(700)
        now = _selected_label()
        if now == label:
            return True
        if now is not None and now != current:
            current = now  # selection moved but to another card: keep trying

    candidates = [
        lambda: page.get_by_role("radio", name=name),
        lambda: page.get_by_role("option", name=name),
        lambda: page.get_by_role("button", name=name),
        lambda: page.get_by_text(label, exact=True),
        lambda: page.get_by_text(_FORMAT_HINTS.get(label, label)),
    ]
    others = [lbl for lbl in _FORMAT_HINTS if lbl != label]

    def _state() -> Optional[bool]:
        title = _visible(page.get_by_text(label, exact=True))
        mine = title.evaluate(_JS_CARD_SELECTED) if title is not None else None
        if mine is not None:
            return mine
        for other in others:  # e.g. Cinematic still reports itself as selected
            card = _visible(page.get_by_text(other, exact=True))
            if card is not None and card.evaluate(_JS_CARD_SELECTED) is True:
                return False
        return None

    result: Optional[bool] = False
    for make in candidates:
        target = _visible(make())
        if target is None:
            continue
        try:
            target.click(timeout=3000)
        except Exception:
            continue
        page.wait_for_timeout(500)
        now = _selected_label()
        result = (now == label) if now is not None else _state()
        if result is not False:
            return result
    return result


def _det_fill_and_generate(sess, prompt: str) -> str:
    """Type the instructions into "Describe your own" and press the dialog's
    generate button. Returns its label: "Generate", "Generate now" or
    "Generate later" (accounts without priority get "a few hours")."""
    page = sess._page
    box = _wait_visible(page, lambda: page.get_by_placeholder(re.compile(r"describe your own", re.I)), 10) \
        or _visible(page.locator("[role=dialog] textarea, mat-dialog-container textarea"))
    if box is None:
        raise LookupError("'Describe your own' box not found")
    box.click()
    box.fill(prompt)
    button = _visible(page.get_by_role("button", name=_GENERATE_BUTTON))
    if button is None:
        raise LookupError("'Generate' / 'Generate later' button not found")
    label = " ".join(button.inner_text().split()) or "Generate"
    button.click()
    sess._settle()
    return label


_LANGUAGE_NAMES = {"hindi": r"hindi|हिन्दी|हिंदी"}


def _det_select_language(sess, language: str) -> bool:
    """Pick the output language in the open "Customise Video Overview" dialog
    (a "Choose language" dropdown). True when the dropdown now shows it. Best
    effort: the prompt also asks for the language, so a miss isn't fatal."""
    page = sess._page
    want = re.compile(_LANGUAGE_NAMES.get(language.lower(), re.escape(language)), re.I)
    dialog = page.locator("[role=dialog], mat-dialog-container").last
    picker = None
    for make in (lambda: dialog.get_by_role("combobox", name=re.compile("language", re.I)),
                 lambda: dialog.locator("mat-select, select, [aria-haspopup=listbox]").filter(
                     has_text=re.compile(r"english|language|भाषा", re.I)),
                 lambda: dialog.get_by_role("combobox")):
        picker = _visible(make())
        if picker is not None:
            break
    if picker is None:
        return False
    try:
        if want.search(picker.inner_text(timeout=2000) or ""):
            return True
        if (picker.evaluate("e => e.tagName") or "").lower() == "select":
            value = picker.evaluate(
                "(e, rx) => { const r = new RegExp(rx, 'i'); const o = [...e.options].find(o => r.test(o.text));"
                " return o ? o.value : null }", want.pattern)
            if value is None:
                return False
            picker.select_option(value)
            return True
        picker.click(timeout=3000)
        page.wait_for_timeout(600)
        option = _visible(page.get_by_role("option", name=want))
        if option is None:
            page.keyboard.press("Escape")
            return False
        option.click(timeout=3000)
        page.wait_for_timeout(500)
        return bool(want.search(picker.inner_text(timeout=2000) or ""))
    except Exception as exc:
        logger.info("Language picker: %s", exc)
        return False


def _start_video_steps(sess, prompt: str, video_format: str, source: str) -> str:
    """Open the dialog, select the format (verified), fill, generate. Each part
    falls back to the vision agent. Returns the generate button's label."""
    label = _VIDEO_FORMATS.get(video_format, "Short")
    try:
        try:
            sess.submit(lambda: _det_open_customise(sess))
        except Exception as exc:
            logger.warning("Daily short: open customise dialog - fixed steps failed (%s); using the browser agent", exc)
            _nb_agent(
                "In the Studio panel on the right, open the CUSTOMISE option of the 'Video Overview' tile (hover "
                "the tile: a pencil / 'Customise' icon appears on it; do NOT just click the tile). Finish with DONE "
                "as soon as the 'Customise Video Overview' dialog is open. Do not click Generate.",
                source, prompt, max_steps=6,
            )

        selected = sess.submit(lambda: _det_select_format(sess, label))
        if selected is not True:
            # Not confirmed by the markup: the agent can SEE the check mark.
            logger.warning("Daily short: '%s' format not confirmed by the page (%s); using the browser agent",
                           label, selected)
            result = _nb_agent(
                f"The 'Customise Video Overview' dialog is open. Under 'Format' make sure the '{label}' card is "
                "selected: the selected card is highlighted blue with a check mark in its top-right corner, the "
                f"others show an empty grey circle. If '{label}' is not selected, click the '{label}' card (its "
                "title, its description or its empty circle). Do not click anything else, do not close the dialog "
                f"and do not click Generate. Reply DONE with answer 'SELECTED' once the '{label}' card shows the "
                "check mark.",
                source, prompt, max_steps=8,
            )
            answer = str(result.get("answer") or result.get("summary") or "").upper()
            # The agent's clicks may have worked even if its reply is off: ask the page again.
            if "SELECTED" not in answer and sess.submit(lambda: _det_select_format(sess, label)) is not True:
                raise RuntimeError(f"Could not select the '{label}' video format.")
    except (_NeedsUser, _Interrupted):
        raise
    except Exception as exc:
        raise _VideoNotStarted(str(exc)) from exc

    try:
        if not sess.submit(lambda: _det_select_language(sess, VIDEO_LANGUAGE)):
            logger.warning("Daily short: could not pick '%s' in the dialog; the prompt asks for it instead",
                           VIDEO_LANGUAGE)
    except (_NeedsUser, _Interrupted):
        raise
    except Exception:
        logger.warning("Daily short: language picker failed", exc_info=True)

    try:
        return sess.submit(lambda: _det_fill_and_generate(sess, prompt))
    except Exception as exc:
        logger.warning("Daily short: fill + generate - fixed steps failed (%s); using the browser agent", exc)
        result = _nb_agent(
            "The 'Customise Video Overview' dialog is open with the format already chosen - do not change it. "
            "Under 'What should the video focus on?' do NOT pick the suggested chips; use paste_prompt on the "
            "'Customised topic' box ('Describe your own'). Then click the button at the bottom of the dialog "
            "('Generate', 'Generate now' or 'Generate later') exactly once. Reply DONE with answer = the exact "
            "label of the button you clicked.",
            source, prompt, max_steps=6,
        )
        return str(result.get("answer") or "Generate")


_QUEUED_TEXT = re.compile(r"scheduled for|queued|in queue", re.I)  # "Generate later": "Scheduled for after 4am"
_CLOCK = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b|\b(\d{1,2}):(\d{2})\b", re.I)
_READY_BUFFER_S = 10 * 60  # Google's "after 4am" is approximate: look a little later


def parse_scheduled_time(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """'Scheduled for after 4am' -> the next 4:00 after now (plus a small buffer),
    or None when the text has no clock time."""
    from datetime import timedelta

    now = now or datetime.now()
    m = _CLOCK.search(text or "")
    if not m:
        return None
    if m.group(1):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if m.group(3).lower() == "p" else 0)
    else:
        hour, minute = int(m.group(4)), int(m.group(5))
    if hour > 23 or minute > 59:
        return None
    at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if re.search(r"\btomorrow\b", text, re.I) and at.date() == now.date():
        at += timedelta(days=1)
    while at <= now:
        at += timedelta(days=1)
    return at + timedelta(seconds=_READY_BUFFER_S)


def _scheduled_text(sess) -> str:
    """The Studio item's 'Scheduled for ...' line, or '' when there is none."""
    def _read():
        item = _visible(sess._page.get_by_text(_QUEUED_TEXT))
        return " ".join(item.inner_text().split()) if item is not None else ""

    try:
        return sess.submit(_read) or ""
    except Exception:
        return ""


def _record_schedule(sess, slug: str, wait_s: float = 0) -> Optional[datetime]:
    """Read when Gemini Notebook will make the queued video and save it, so the
    browser can close and the scheduler reopens it only at that time."""
    deadline = time.time() + wait_s
    while True:
        text = _scheduled_text(sess)
        if text or time.time() >= deadline:
            break
        time.sleep(3)
    ready = parse_scheduled_time(text)
    if ready:
        _set_progress(slug, video_ready_after=ready.isoformat(timespec="seconds"), video_schedule_text=text)
        logger.info("Daily short: video %r -> checking again at %s", text, ready.strftime("%Y-%m-%d %H:%M"))
    return ready


def _ready_after(prog: dict) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(prog["video_ready_after"]) if prog.get("video_ready_after") else None
    except ValueError:
        return None


def _pending_video(sess) -> Optional[str]:
    """A Studio item that is still being made: "later" when it is queued
    ("Scheduled for after 4am"), "now" when it says Generating, else None."""
    page = sess._page
    try:
        if page.get_by_text(_QUEUED_TEXT).count():
            return "later"
        if page.get_by_text(re.compile(r"generating", re.I)).count():
            return "now"
    except Exception:
        pass
    return None


def _existing_video(sess, source: str, prompt: str) -> Optional[str]:
    """Before clicking Generate in a reopened notebook: is a Video Overview
    already there (queued, generating or ready)? Returns its generate mode,
    or None when there is none. The notebook is ours, so any video in it is
    one we started (e.g. before a crash or a lost state.json)."""
    pending = sess.submit(lambda: _pending_video(sess))
    if pending:
        return pending
    result = _nb_agent(
        "Look at the Studio panel on the right of this notebook (saved outputs are listed under the tiles). Is "
        "there already a Video Overview item there - ready, generating, or 'Scheduled for ...'? Take NO action. "
        "Reply DONE with answer 'EXISTS' or 'NONE'.",
        source, prompt, max_steps=3,
    )
    answer = str(result.get("answer") or result.get("summary") or "").upper()
    return "now" if "EXISTS" in answer else None


def _paste_handler(text: str) -> Callable:
    def _handler(sess, act, done):
        try:
            ref = int(act.get("ref"))
        except (TypeError, ValueError):
            return {"error": "paste needs a numeric 'ref'."}

        def _do():
            el = sess._find(ref)
            el.scroll_into_view_if_needed(timeout=5000)
            el.click()
            try:
                el.fill(text)
            except Exception:
                # contenteditable boxes: insert_text keeps newlines and is fast.
                sess._page.keyboard.press("Control+A")
                sess._page.keyboard.insert_text(text)
            sess._settle()

        sess.submit(_do)
        done.append({"do": act.get("do"), "ref": ref, "chars": len(text)})
        return None

    return _handler


def _nb_agent(task: str, source: str, prompt: str, max_steps: int = 25) -> dict:
    from veronica.integrations import browser_service as bs

    result = bs._agent_loop(
        _get_browser(),
        task=task,
        max_steps=max_steps,
        extra_context=_NB_CONTEXT,
        handlers={"paste_source": _paste_handler(source), "paste_prompt": _paste_handler(prompt)},
        should_stop=_shutdown.is_set,
    )
    status = result.get("status")
    if status == "stopped":
        raise _Interrupted("Veronica is shutting down.")
    if status == "needs_user":
        raise _NeedsUser(result.get("summary") or "NotebookLM needs Boss (sign-in or captcha).")
    if "error" in result:
        raise RuntimeError(result["error"])
    return result


class _DownloadCatcher:
    """Collects Playwright downloads from every tab while armed."""

    def __init__(self, sess):
        self.sess = sess
        self.downloads: list = []
        self._pages: list = []

    def _on_download(self, download) -> None:
        # A real function: Playwright can't wrap a builtin like list.append
        # ("'builtin_function_or_method' object has no attribute '_pw_impl_instance_'").
        self.downloads.append(download)

    def _watch(self, page) -> None:
        page.on("download", self._on_download)
        self._pages.append(page)

    def __enter__(self):
        def _arm():
            for page in self.sess._open_pages():
                self._watch(page)
            self.sess._context.on("page", self._watch)

        self.sess.submit(_arm)
        return self

    def __exit__(self, *exc):
        def _disarm():
            try:
                self.sess._context.remove_listener("page", self._watch)
            except Exception:
                pass
            for page in self._pages:
                try:
                    page.remove_listener("download", self._on_download)
                except Exception:
                    pass

        try:
            self.sess.submit(_disarm)
        except Exception:
            pass

    def save_video(self, target: Path) -> Optional[Path]:
        for dl in reversed(self.downloads):
            name = (dl.suggested_filename or "").lower()
            if name.endswith((".mp4", ".webm", ".mov")) or not Path(name).suffix:
                def _save(dl=dl):
                    dl.save_as(str(target))
                    return target

                self.sess.submit(_save)
                return target if target.exists() and target.stat().st_size > 100_000 else None
        return None


_DOWNLOAD_START_S = 60  # with _STUDIO_LOAD_S, well under browser_service.COMMAND_TIMEOUT_S (120)
_STUDIO_LOAD_S = 30
_READY_LENGTH = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?![\d:])")  # a finished video shows its length ("1:27 · Short")


def _det_download_artifact(sess, target: Path, icon: str = "videocam") -> Optional[Path]:
    """Download the newest finished Studio item (video by default) straight from
    its More (⋮) menu -> Download, no vision agent. Returns target, or None when
    no finished item of that kind is listed. Waits for the download inside the
    same browser call: Playwright only delivers download events while its
    thread is busy, so a passive listener never saw them."""
    def _do() -> Optional[Path]:
        page = sess._page
        all_items = page.locator("artifact-library-item")
        # The Studio list renders after the rest of the notebook (grey placeholder
        # bars first): wait until its item count stops changing.
        last, stable = -1, 0
        for _ in range(_STUDIO_LOAD_S):
            n = all_items.count()
            stable = stable + 1 if n == last and n > 0 else 0
            if stable >= 2:
                break
            last = n
            page.wait_for_timeout(1000)
        items = all_items.filter(has=page.locator("mat-icon", has_text=icon))
        logger.info("NotebookLM Studio: %d item(s), %d %s", all_items.count(), items.count(), icon)
        for i in range(items.count()):
            item = items.nth(i)
            text = " | ".join(item.inner_text(timeout=3000).splitlines())
            if icon == "videocam" and not _READY_LENGTH.search(text):
                logger.info("NotebookLM Studio: not ready: %s", text[:80])
                continue  # still generating / scheduled
            item.scroll_into_view_if_needed(timeout=5000)
            item.locator("button[aria-label='More'], button:has(mat-icon:text('more_vert'))").first.click(timeout=5000)
            entry = _wait_visible(page, lambda: page.locator("[role=menuitem]").filter(has_text="Download"), 8)
            if entry is None:
                logger.warning("NotebookLM Studio: no Download in the menu of '%s'", text[:60])
                page.keyboard.press("Escape")
                return None
            with page.expect_download(timeout=_DOWNLOAD_START_S * 1000) as info:
                entry.click()
            dl = info.value
            if icon != "videocam":
                ext = Path(dl.suggested_filename or "").suffix.lower() or ".png"
                out = target.with_suffix(ext)
            else:
                out = target
            dl.save_as(str(out))
            logger.info("NotebookLM: downloaded '%s' (%d KB)", dl.suggested_filename, out.stat().st_size // 1024)
            return out
        return None

    out = sess.submit(_do)
    if out and out.exists() and out.stat().st_size > (100_000 if icon == "videocam" else 10_000):
        return out
    return None


def _on_home_page(sess) -> bool:
    """True when Gemini Notebook shows the notebook list, not a notebook."""
    url = sess.submit(lambda: sess._page.url)
    return "/notebook/" not in url


def _notebook_missing(sess, url: str) -> bool:
    """Open a saved notebook and tell whether it is gone. Gemini Notebook only
    redirects to the list ("Notebook not found") after its app has loaded, so a
    URL check right after the page load misses it: wait for the notebook to show
    (or for the redirect), and reload once before calling it gone (a fresh Edge
    window can say "not found" before its sign-in has loaded)."""
    def _state() -> str:
        page = sess._page
        if "/notebook/" not in page.url:
            return "missing"
        try:
            text = page.locator("body").inner_text(timeout=3000)
        except Exception:
            return ""
        if "notebook not found" in text.lower():
            return "missing"
        if "Loading" not in text[:200] and len(text.strip()) > 200:
            return "open"
        return ""

    for attempt in range(2):
        _goto(sess, url)
        for _ in range(20):
            state = sess.submit(_state)
            if state == "open":
                return False
            if state == "missing":
                break
            time.sleep(1)
        else:
            return False  # still loading: let the steps below deal with it
        if attempt == 0:
            logger.info("Daily short: notebook %s showed 'not found'; reloading once to be sure", url)
            time.sleep(5)
    return True


def make_notebooklm_video(
    problem: dict, source: str, run_dir: Path, video_format: str = "short", slug: str = "", prompt: str = "",
    start_only: bool = False,
) -> Path:
    """
    The Gemini Notebook video for this problem, created at most once.

    Each step that creates something in Boss's account is written to the
    problem's progress *before* it happens, so after any failure, restart or
    next-day retry this reopens the same notebook and waits for / downloads the
    same video instead of making a new notebook or clicking Generate again.
    """
    slug = slug or problem["slug"]
    target = run_dir / "notebooklm.mp4"
    prompt = prompt or video_prompt(problem, source.count("| PASSED |"))
    sess = _get_browser()
    prog = _progress(slug)
    reopened = False

    def _fixed_or_agent(name: str, fixed: Callable[[], None], agent_task: str) -> None:
        try:
            sess.submit(fixed)
            logger.info("Daily short: %s (fixed steps)", name)
        except _NeedsUser:
            raise
        except Exception as exc:
            logger.warning("Daily short: %s - fixed steps failed (%s); using the browser agent", name, exc)
            _nb_agent(agent_task, source, prompt)

    # 1. The notebook: reopen the one made for this problem, or make it once.
    if prog.get("notebook_url") and not _is_real_notebook_url(prog["notebook_url"]):
        # Older runs saved the temporary /notebook/creating URL, which never loads.
        logger.warning("Daily short: saved notebook URL %s is a placeholder; making a new notebook",
                       prog["notebook_url"])
        prog = _set_progress(slug, notebook_url=None, source_added=None, video_started_at=None,
                             generate_mode=None, video_attempts=None)
    if prog.get("notebook_url"):
        _step_global("NotebookLM: reopening this problem's notebook")
        if _notebook_missing(sess, re.split(r"[?#]", prog["notebook_url"])[0]):
            # Deleted by Boss (or the link no longer opens): start this problem over.
            logger.warning("Daily short: saved notebook %s did not open; making a new one", prog["notebook_url"])
            prog = _set_progress(slug, notebook_url=None, source_added=None, video_started_at=None)
        else:
            reopened = True
    if not prog.get("notebook_url"):
        _goto(sess, _NOTEBOOKLM_URL)
        _fixed_or_agent(
            "new notebook",
            lambda: _det_new_notebook(sess),
            "On the 'My notebooks' page click '+ New notebook' (top right). Finish with DONE as soon as the new, "
            "empty notebook is open (title 'Untitled notebook').",
        )
        if _on_home_page(sess):
            raise RuntimeError("The new notebook did not open.")
        try:
            url = _wait_real_notebook_url(sess)
        except Exception as exc:
            raise RuntimeError("The new notebook stayed on 'Creating your notebook...'.") from exc
        # Saved straight away: from here on a retry reopens this notebook.
        prog = _set_progress(slug, notebook_url=url)

    # 2. The lesson as its only source, added once.
    if not prog.get("source_added"):
        _fixed_or_agent(
            "add copied-text source",
            lambda: _det_add_copied_text(sess, source),
            "In this notebook add our lesson as a source, unless the Sources panel already lists one (then just "
            "finish with DONE): in the 'Create Audio and Video Overviews from ...' dialog click the 'Copied text' "
            "chip (if the dialog is closed, click '+ Add sources' in the Sources panel first). Use paste_source on "
            "the big text box, then click 'Insert'. Do NOT use the 'Search the web' box. Finish with DONE once "
            "the source shows in the Sources panel.",
        )
        prog = _set_progress(slug, source_added=True)

    # 3. The video, started once. Recorded BEFORE clicking Generate: a crash right
    #    after the click must not lead to a second video. If no video turns out
    #    to exist, the wait below clears the flag so the next attempt starts it.
    resumed = bool(prog.get("video_started_at"))
    if not resumed and reopened:
        # state.json says no video, but the notebook is the source of truth: a
        # crash, a broken session or a wrong 'NONE' may have lost the record.
        existing = _existing_video(sess, source, prompt)
        if existing:
            logger.info("Daily short: %s's notebook already has a video (%s); adopting it, not generating again",
                        slug, existing)
            prog = _set_progress(slug, video_started_at=datetime.now().isoformat(timespec="seconds"),
                                 generate_mode=existing, video_attempts=int(prog.get("video_attempts") or 0) or 1)
            resumed = True
    if not resumed:
        attempts = int(prog.get("video_attempts") or 0)
        if attempts >= _MAX_VIDEO_ATTEMPTS:
            raise _NeedsUser(
                f"Two videos were already started for '{problem['name']}' and neither could be used. "
                "Check the notebook in Gemini Notebook; say 'make a YouTube short now' with force to try again."
            )
        _step_global("NotebookLM: starting the Video Overview")
        prog = _set_progress(slug, video_started_at=datetime.now().isoformat(timespec="seconds"),
                             video_attempts=attempts + 1)
        try:
            button = _start_video_steps(sess, prompt, video_format, source)
        except _VideoNotStarted:
            # Generate was never clicked: don't wait for (or count) a video that doesn't exist.
            _set_progress(slug, video_started_at=None, video_attempts=attempts or None)
            raise
        later = "later" in button.lower()
        prog = _set_progress(slug, generate_mode="later" if later else "now", video_ready_after=None)
        logger.info("Daily short: video started with '%s'", button)
        if later:
            _record_schedule(sess, slug, wait_s=60)
    else:
        logger.info("Daily short: video for %s was already started at %s; waiting for it, not generating again",
                    slug, prog["video_started_at"])

    if start_only and not resumed:
        when = _ready_after(_progress(slug))
        raise _VideoPending("Assigned to Gemini Notebook" + (f"; ready after {when:%H:%M on %d %b}." if when else
                                                              "; it is generating now."))

    # 4. Wait for that video and download it. With "Generate later" it can take
    #    hours: check for a while, then let the hourly check come back to it.
    queued = prog.get("generate_mode") == "later"
    if queued and sess.submit(lambda: _pending_video(sess)) == "later":
        # Still "Scheduled for ...": no point keeping Edge open until then. Save the
        # time; the run ends (closing the browser) and the scheduler wakes at it.
        ready = _record_schedule(sess, slug)
        if ready and ready > datetime.now():
            text = _progress(slug).get("video_schedule_text") or "scheduled"
            raise _VideoPending(
                f"Gemini Notebook queued the video ('{text}'). Browser closed; I'll reopen this notebook at "
                f"{ready:%H:%M on %d %b} to download it - no new video is created."
            )
    _step_global("NotebookLM: video queued by Gemini Notebook (can take hours)" if queued
                 else "NotebookLM: waiting for the video (this takes several minutes)")
    deadline = time.time() + (_QUEUED_CHECK_S if queued else _VIDEO_WAIT_S)
    with _DownloadCatcher(sess) as catcher:
        first = True
        while first or time.time() < deadline:
            if not first:
                for _ in range(_VIDEO_POLL_S):
                    _check_shutdown()
                    time.sleep(1)
            elif not prog.get("generate_mode") == "later" and not resumed:
                # Just clicked Generate: nothing to see for a while.
                for _ in range(_VIDEO_POLL_S):
                    _check_shutdown()
                    time.sleep(1)
            first = False
            # Fixed steps first: a finished video is downloaded from its own menu.
            try:
                saved = _det_download_artifact(sess, target)
                if saved:
                    return saved
            except (_Interrupted, _NeedsUser):
                raise
            except Exception as exc:
                logger.warning("Daily short: direct download failed (%s); checking with the browser agent", exc)
            # Cheap check: no vision-agent call while it still says "Generating" / "Scheduled for".
            pending = sess.submit(lambda: _pending_video(sess))
            if pending and time.time() < deadline - _VIDEO_POLL_S:
                continue
            try:
                result = _nb_agent(
                "Look at the Studio panel on the right of this notebook (the saved outputs are listed under the "
                "tiles). If the Video Overview is still generating, or is queued (it says 'Scheduled for ...'), "
                "reply DONE with answer 'NOT_READY' and take no "
                "action. If it is ready, open that video item's three-dot (more) menu and click 'Download' (if there "
                "is no menu, open the video and use its download / more button), wait 5 seconds, then reply DONE "
                "with answer 'DOWNLOADED'. If there are several video items, download the newest one. If there is "
                "NO video item at all (neither generating nor ready), reply DONE with answer 'NONE'. If generation "
                "failed, reply DONE with answer 'FAILED: <reason>'. NEVER click the tiles or Generate - that would "
                "start a duplicate video.",
                source, prompt, max_steps=6,
                )
            except _NeedsUser as exc:
                if re.search(r"sign.?in|log.?in|captcha|verify", str(exc), re.I):
                    raise
                # "blank page" / "notebook not found" is a page that didn't load: reload, don't give up.
                logger.warning("Daily short: browser agent said '%s'; reloading the notebook", exc)
                if prog.get("notebook_url"):
                    _goto(sess, prog["notebook_url"])
                continue
            answer = str(result.get("answer") or result.get("summary") or "").upper()
            saved = catcher.save_video(target) if catcher.downloads else None
            if saved:
                return saved
            if answer.strip().startswith("NONE") and sess.submit(lambda: _pending_video(sess)):
                continue  # the agent missed a queued / generating item: never clear the flag for it
            if answer.startswith("FAILED") or answer.strip().startswith("NONE"):
                # Nothing usable exists, so the next attempt may start one video.
                _set_progress(slug, video_started_at=None)
                raise RuntimeError(f"Gemini Notebook has no usable video yet: {answer}")
            if "DOWNLOADED" in answer:
                time.sleep(10)
                saved = catcher.save_video(target)
                if saved:
                    return saved
    started = prog.get("video_started_at") or ""
    try:
        waited_h = (datetime.now() - datetime.fromisoformat(started)).total_seconds() / 3600
    except ValueError:
        waited_h = 0.0
    if waited_h > _MAX_VIDEO_WAIT_H:
        raise _NeedsUser(f"The Gemini Notebook video for '{problem['name']}' has not finished after "
                         f"{waited_h:.0f} hours. Please check the notebook: {prog.get('notebook_url', '')}")
    raise _VideoPending(
        f"The video is still being made by Gemini Notebook (started {started}). I'll check the same notebook "
        "again on the next hourly check - no new video is created."
    )


_active_run: Optional[dict] = None


def _step_global(name: str) -> None:
    if _active_run is not None:
        _step(_active_run, name)


# ---------------------------------------------------------------------------
# 5. Vertical Short
# ---------------------------------------------------------------------------

def _ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _duration(path: Path) -> float:
    proc = subprocess.run([_ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        raise RuntimeError(f"Could not read the video duration of {path.name}.")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


# Speech stays clear up to about 1.33x; anything needing more is not a Short.
_MAX_SPEEDUP = 4 / 3


def _check_length(raw: Path, max_seconds: int) -> None:
    """Refuse videos that can't become a Short without cutting the ending (the
    'all cases pass' part). The file is kept aside and the next attempt makes a
    new one, instead of posting a 3-minute video as a Short."""
    duration = _duration(raw)
    limit = max_seconds * _MAX_SPEEDUP
    if duration <= limit:
        return
    kept = raw.with_name(f"notebooklm_too_long_{int(time.time())}.mp4")
    raw.rename(kept)
    raise RuntimeError(
        f"Gemini Notebook made a {duration:.0f}s video, too long for a {max_seconds}s Short (max {limit:.0f}s "
        f"before speed-up). Kept it as {kept.name}; the next attempt generates a new one in the Short format."
    )


def _video_size(path: Path) -> tuple[int, int]:
    proc = subprocess.run([_ffmpeg(), "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", proc.stderr)
    if not m:
        raise RuntimeError(f"Could not read the video size of {path.name}.")
    return int(m[1]), int(m[2])


def make_vertical_short(src: Path, out: Path, title: str, max_seconds: int) -> Path:
    """Any video -> 1080x1920 Short of at most max_seconds.

    Already vertical (Gemini Notebook's "Short" format): scaled to fit, nothing
    added on top of it. Landscape: blurred fill behind, video centred, title on top.
    """
    duration = _duration(src)
    width, height = _video_size(src)
    # Slightly faster speech beats cutting off the "all cases pass" ending.
    speed = min(max(duration / max_seconds, 1.0), _MAX_SPEEDUP)
    (out.parent / "title.txt").write_text(title, encoding="utf-8")
    font = Path("C:/Windows/Fonts/arialbd.ttf")

    if height > width:
        video = (
            f"[0:v]setpts=PTS/{speed:.4f},scale=1080:1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=30"
        )
    else:
        video = (
            f"[0:v]setpts=PTS/{speed:.4f},split[a][b];"
            "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4,"
            "eq=brightness=-0.15[bg];[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30"
        )
    if font.exists() and height <= width:
        video += (
            ",drawtext=fontfile='C\\:/Windows/Fonts/arialbd.ttf':textfile=title.txt:fontcolor=white:fontsize=58:"
            "box=1:boxcolor=black@0.55:boxborderw=24:x=(w-text_w)/2:y=260"
        )
    video += "[v]"
    cmd = [
        _ffmpeg(), "-y", "-i", str(src),
        "-filter_complex", f"{video};[0:a]atempo={speed:.4f}[au]",
        "-map", "[v]", "-map", "[au]", "-t", str(max_seconds - 1),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(out.parent))
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-600:]}")
    return out


def _short_title(problem: dict) -> str:
    """The on-video heading: the problem name wrapped to two short lines."""
    words, lines, line = problem["name"].split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > 26 and line:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    return "HackerRank Python\n" + "\n".join(lines[:2])


# ---------------------------------------------------------------------------
# 5b. Thumbnail from Gemini
# ---------------------------------------------------------------------------
# Gemini (gemini.google.com, Boss's Pro account) draws the cover image in the
# Shorts Edge window, which is already signed in to Google for NotebookLM and
# YouTube. It is best-effort: if Gemini is signed out, busy or refuses, the
# Short is still posted with YouTube's automatic thumbnail.

_GEMINI_URL = "https://gemini.google.com/app"
_THUMB_WAIT_S = 6 * 60
_THUMB_MAX_BYTES = 2 * 1024 * 1024  # YouTube's custom-thumbnail limit


def _thumbnail_prompt(problem: dict, lesson: dict) -> str:
    idea = _plain(str(lesson.get("idea") or ""), 160)
    return (
        "Create an image now (do not ask me any questions): a bold, eye-catching YouTube Shorts thumbnail, "
        "vertical 9:16 portrait.\n"
        f"Topic: solving the HackerRank Python problem \"{problem['name']}\".\n"
        + (f"Key idea: {idea}\n" if idea else "")
        + "Big readable headline text: \"" + _yt_safe(problem["name"])[:40] + "\" and a smaller label "
        "\"HackerRank Python\". Dark coding background, glowing Python logo colours (blue and yellow), "
        "a short snippet of code on a laptop or editor, high contrast. Keep all text inside the centre "
        "of the image, away from the left and right edges. No watermark, no extra words."
    )


def _gemini_new_image(sess, prompt: str) -> str:
    """Send the prompt in a new Gemini chat and return the generated image URL ('' if none)."""
    _goto(sess, _GEMINI_URL)

    def _send():
        page = sess._page
        page.wait_for_timeout(3000)
        box = page.locator("rich-textarea div.ql-editor[contenteditable='true'], div.ql-editor[contenteditable='true']")
        try:
            box.first.wait_for(state="visible", timeout=45_000)
        except Exception:
            if "accounts.google.com" in page.url or page.get_by_role("link", name="Sign in").first.is_visible():
                raise _NeedsUser("Gemini is signed out in the Shorts Edge window.")
            raise
        box.first.click()
        page.keyboard.insert_text(prompt)
        page.wait_for_timeout(500)
        send = page.locator("button[aria-label*='Send' i], button.send-button")
        if send.first.is_visible():
            send.first.click()
        else:
            page.keyboard.press("Enter")
        page.wait_for_timeout(3000)
        return True

    sess.submit(_send)

    # The final image is the one that stays the same once the reply has
    # finished (no Stop button).
    def _image_state() -> dict:
        page = sess._page
        busy = page.locator("button[aria-label*='Stop' i]").first.is_visible()
        src = page.evaluate(_JS_LAST_GENERATED_IMG)
        return {"busy": busy, "src": src}

    deadline = time.time() + _THUMB_WAIT_S
    last_src = ""
    while time.time() < deadline:
        _check_shutdown()
        time.sleep(10)
        st = sess.submit(_image_state)
        if st["src"] and not st["busy"] and st["src"] == last_src:
            return st["src"]
        last_src = st["src"]
    return ""


# Generated images sit inside Gemini's model replies (<generated-image> /
# <single-image>, served from googleusercontent); skip avatars and icons.
_JS_GENERATED_IMGS = r"""
    const replies = [...document.querySelectorAll('model-response, generated-image, single-image')];
    const scope = replies.length ? replies : [document.querySelector('main') || document];
    const imgs = scope.flatMap(r => [...r.querySelectorAll('img')]).filter(i =>
        i.complete && i.naturalWidth >= 256
        && /googleusercontent|blob:|data:image/.test(i.currentSrc || i.src || '')
        && !/blur/.test(getComputedStyle(i).filter || ''));
"""
_JS_LAST_GENERATED_IMG = "() => {" + _JS_GENERATED_IMGS + " const i = imgs[imgs.length - 1]; return i ? (i.currentSrc || i.src) : ''; }"

# In-page download (same origin + the page's cookies, so the site
# accepts it): fetch first, then the already-loaded <img> drawn on a canvas.
_JS_IMG_TO_BASE64 = """async (src) => {
    const toB64 = blob => new Promise((ok, bad) => {
        const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = bad; r.readAsDataURL(blob); });
    try {
        const resp = await fetch(src, {credentials: 'include'});
        if (resp.ok) {
            const blob = await resp.blob();
            if (blob.size > 10000 && blob.type.startsWith('image/')) return await toB64(blob);
        }
    } catch (e) {}
    const img = [...document.querySelectorAll('img')].find(i => (i.currentSrc || i.src) === src);
    if (!img) return '';
    try {
        const c = document.createElement('canvas');
        c.width = img.naturalWidth; c.height = img.naturalHeight;
        c.getContext('2d').drawImage(img, 0, 0);
        return c.toDataURL('image/png');
    } catch (e) { return ''; }  // cross-origin canvas: fall back to a screenshot
}"""


_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _download_via_viewer(sess, src: str, run_dir: Path) -> Optional[Path]:
    """Use Gemini's "Download full size image" button on the generated image
    (shown on hover). That saves the full-size original. None if the button
    isn't there (the caller falls back)."""
    def _do() -> Optional[Path]:
        page = sess._page
        found = page.evaluate(
            "(src) => { const i = [...document.querySelectorAll('img')].find(i => (i.currentSrc || i.src) === src);"
            " if (i) i.setAttribute('data-vro-thumb', '1'); return !!i; }", src)
        if not found:
            return None
        img = page.locator("img[data-vro-thumb]").first
        img.scroll_into_view_if_needed(timeout=5000)
        img.hover(timeout=5000)
        button = _wait_visible(page, lambda: page.locator(
            "button[data-test-id='download-generated-image-button'], button[aria-label*='download' i]"
        ).or_(page.get_by_role("button", name=re.compile(r"download", re.I))), 10)
        if button is None:
            return None
        with page.expect_download(timeout=120_000) as info:
            button.click()
        dl = info.value
        ext = Path(dl.suggested_filename or "").suffix.lower()
        target = run_dir / f"thumbnail_gemini{ext if ext in _IMAGE_EXTS else '.png'}"
        dl.save_as(str(target))
        return target

    try:
        target = sess.submit(_do)
    except Exception as exc:
        logger.warning("Gemini download button failed (%s); falling back to an in-page download", exc)
        return None
    if target and target.exists() and target.stat().st_size > 10_000:
        logger.info("Gemini thumbnail downloaded full size (%d KB)", target.stat().st_size // 1024)
        return target
    return None


def _download_generated_image(sess, src: str, target: Path) -> Path:
    """Save the generated image: in-page fetch/canvas, else a screenshot of it."""
    import base64

    def _grab() -> dict:
        page = sess._page
        data_url = page.evaluate(_JS_IMG_TO_BASE64, src) or ""
        if data_url.startswith("data:image") and "," in data_url:
            return {"bytes": base64.b64decode(data_url.split(",", 1)[1]), "how": "in-page"}
        found = page.evaluate(
            "(src) => { const i = [...document.querySelectorAll('img')].find(i => (i.currentSrc || i.src) === src);"
            " if (i) i.setAttribute('data-vro-thumb', '1'); return !!i; }", src)
        if src.startswith("http"):
            resp = page.context.request.get(src, timeout=60_000)
            if resp.ok and len(resp.body()) > 10_000:
                return {"bytes": resp.body(), "how": "request"}
        img = page.locator("img[data-vro-thumb]").first
        if found:
            img.scroll_into_view_if_needed(timeout=5000)
            return {"bytes": img.screenshot(type="png", timeout=15_000), "how": "screenshot"}
        raise RuntimeError("could not download the Gemini image")

    got = sess.submit(_grab)
    if len(got["bytes"]) < 10_000:
        raise RuntimeError(f"Gemini image download looks empty ({len(got['bytes'])} bytes via {got['how']})")
    target.write_bytes(got["bytes"])
    logger.info("Gemini thumbnail saved via %s (%d KB)", got["how"], len(got["bytes"]) // 1024)
    return target


def _thumbnail_debug(sess, run_dir: Path) -> None:
    """On failure keep what Gemini showed, so the cause is visible afterwards."""
    def _dump():
        page = sess._page
        page.screenshot(path=str(run_dir / "thumbnail_debug.png"), full_page=False)
        imgs = page.evaluate(
            "() => [...document.querySelectorAll('img')].map(i => ({alt: i.alt, src: (i.currentSrc || i.src).slice(0, 200),"
            " w: i.naturalWidth, h: i.naturalHeight, complete: i.complete}))"
        )
        (run_dir / "thumbnail_debug.json").write_text(
            json.dumps({"url": page.url, "imgs": imgs}, indent=2), encoding="utf-8")
        return True

    try:
        sess.submit(_dump)
        logger.warning("Thumbnail debug saved to %s", run_dir / "thumbnail_debug.png")
    except Exception:
        pass


def make_thumbnail(problem: dict, lesson: dict, run_dir: Path, prompt: str = "") -> Optional[Path]:
    """thumbnail.jpg for the Short (made once per problem and reused), or None."""
    thumb = run_dir / "thumbnail.jpg"
    if thumb.exists():
        return thumb
    # A downloaded image is reused; never ask Gemini twice.
    raw = next((p for p in sorted(run_dir.glob("thumbnail_gemini.*")) if p.suffix.lower() in _IMAGE_EXTS), None)
    try:
        if raw is None:
            sess = _get_browser()
            src = _gemini_new_image(sess, prompt or _thumbnail_prompt(problem, lesson))
            if not src:
                logger.warning("Gemini did not produce a thumbnail image in time.")
                _thumbnail_debug(sess, run_dir)
                return None
            raw = _download_via_viewer(sess, src, run_dir)
            if raw is None:
                raw = run_dir / "thumbnail_gemini.png"
                try:
                    _download_generated_image(sess, src, raw)
                except Exception:
                    _thumbnail_debug(sess, run_dir)
                    raise
        # Fill 1080x1920 (Shorts) and keep it under YouTube's 2 MB limit.
        err = ""
        for quality in (3, 6, 10):
            proc = subprocess.run(
                [_ffmpeg(), "-y", "-i", str(raw), "-vf",
                 "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                 "-frames:v", "1", "-q:v", str(quality), str(thumb)],
                capture_output=True, text=True,
            )
            if proc.returncode == 0 and thumb.exists() and thumb.stat().st_size <= _THUMB_MAX_BYTES:
                return thumb
            err = proc.stderr.strip()[-300:]
        thumb.unlink(missing_ok=True)
        logger.warning("Could not convert the Gemini thumbnail: %s", err)
    except _Interrupted:
        raise
    except _NeedsUser as exc:
        logger.warning("Skipping the thumbnail: %s Boss can sign in to Google there once.", exc)
    except Exception:
        logger.warning("Skipping the Gemini thumbnail", exc_info=True)
    return None


# ---------------------------------------------------------------------------
# 6. Upload in YouTube Studio
# ---------------------------------------------------------------------------

def _yt_safe(text: str) -> str:
    """YouTube Studio rejects '<' and '>' in titles/descriptions and then blocks the Next button."""
    for old, new in (("<=", "≤"), (">=", "≥"), ("->", "→"), ("<-", "←"), ("<", "‹"), (">", "›")):
        text = text.replace(old, new)
    return text


def _yt_title(problem: dict) -> str:
    title = _yt_safe(f"{problem['name']} | HackerRank Python Solution #shorts")
    return title if len(title) <= 100 else title[:88].rstrip() + "… #shorts"


def _yt_description(problem: dict, lesson: dict) -> str:
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(lesson.get("steps") or [], 1))
    return _yt_safe(
        f"Learn how to solve the HackerRank Python problem \"{problem['name']}\" step by step.\n\n"
        f"{lesson.get('idea', '')}\n\nApproach:\n{steps}\n\n"
        f"Problem: {problem['url']}\n\n"
        "#python #hackerrank #coding #programming #learnpython #shorts"
    )[:4900]


def _set_thumbnail(page, thumbnail: Path) -> None:
    """Custom thumbnail on the Details step. Best-effort: Studio hides the
    uploader for unverified channels (and for some Shorts), then the automatic
    frame is used."""
    picker = page.locator("ytcp-thumbnail-uploader input#file-loader, ytcp-thumbnails-compact-editor-uploader input[type=file]")
    try:
        picker.first.wait_for(state="attached", timeout=10_000)
        picker.first.set_input_files(str(thumbnail))
        # Wait for Studio to finish taking the image (its spinner goes away).
        uploading = page.locator("ytcp-thumbnail-uploader .uploading")
        for _ in range(30):
            page.wait_for_timeout(1000)
            if not uploading.first.is_visible():
                break
        error = " ".join(t.strip() for t in page.locator(
            "ytcp-video-thumbnail-editor .error-tip-container").all_inner_texts() if t.strip())
        if error:
            logger.warning("Studio rejected the custom thumbnail: %s", error[:200])
        else:
            logger.info("Custom thumbnail set: %s", thumbnail.name)
    except Exception as exc:
        logger.warning("Could not set the custom thumbnail (%s); YouTube's automatic one is used.", exc)


def _to_visibility_step(page) -> None:
    """Click Next until the Visibility step shows up (Details -> Video elements ->
    Initial check -> Visibility), instead of a fixed three clicks that silently
    fail when Studio blocks a step."""
    radio = page.locator("tp-yt-paper-radio-button[name='PUBLIC']")
    for _ in range(6):
        if radio.first.is_visible():
            return
        page.locator("#next-button").click()
        page.wait_for_timeout(1500)
    if radio.first.is_visible():
        return
    errors = page.locator("#error-message, .error-short, ytcp-form-input-container[invalid] #error")
    detail = " | ".join(t.strip() for t in errors.all_inner_texts() if t.strip())[:300]
    shot = _SHORTS_DIR / f"upload_error_{datetime.now():%Y%m%d_%H%M%S}.png"
    try:
        page.screenshot(path=str(shot), full_page=True)
    except Exception:
        shot = None
    raise _UploadStuck(
        "YouTube Studio did not reach the Visibility step" + (f": {detail}" if detail else ".")
        + (f" Screenshot: {shot}." if shot else "")
        + " The Shorts Edge window is left open so Boss can finish the upload by hand."
    )


def _publish_from_visibility_step(page, visibility: str) -> str:
    """Pick the visibility, check Studio's button now says Publish, click it and
    wait for the dialog to close. Returns the Short's link ('' if not shown).

    With no visibility picked the button reads "Save", which only saves a draft;
    so the radio must be confirmed checked before clicking."""
    radio = page.locator(f"tp-yt-paper-radio-button[name='{visibility}']").first
    for _ in range(3):
        radio.click()
        page.wait_for_timeout(800)
        if radio.get_attribute("aria-checked") == "true" or radio.get_attribute("checked") is not None:
            break
    else:
        raise _UploadStuck(f"YouTube Studio did not accept the '{visibility.lower()}' visibility choice.")

    done = page.locator("#done-button").first
    want = "save" if visibility == "PRIVATE" else "publish"
    for _ in range(60):  # Studio enables it once its checks finish
        if done.get_attribute("aria-disabled") != "true" and want in done.inner_text().lower():
            break
        page.wait_for_timeout(1000)
    else:
        raise _UploadStuck(f"YouTube Studio's button says '{done.inner_text().strip()}', not "
                           f"'{want.title()}'; the Short was not published.")

    link = page.evaluate(
        """() => { const a = [...document.querySelectorAll('ytcp-uploads-dialog a, a')].find(
               a => /youtu\\.be\\/|youtube\\.com\\/shorts\\//.test(a.href)); return a ? a.href : ''; }"""
    )
    # Studio sometimes swallows the first Publish click (the dialog just sits
    # there with "Checks complete"), so click again while it stays open, the
    # last tries through the DOM in case something overlays the button.
    # Studio may ask to confirm ("Publish anyway"); then the share dialog appears.
    confirm = page.locator("ytcp-prechecks-warning-dialog #primary-action-button, "
                           "ytcp-confirmation-dialog #confirm-button")
    closed = False
    for attempt in range(4):
        if attempt < 2:
            done.click()
        else:
            done.evaluate("b => b.click()")
        for _ in range(20):
            page.wait_for_timeout(1000)
            if confirm.first.is_visible():
                confirm.first.click()
                continue
            if not done.is_visible():
                closed = True
                break
        if closed:
            break
        logger.warning("Studio's upload dialog is still open after Publish click %d; clicking again", attempt + 1)
    if not closed:
        shot = _SHORTS_DIR / f"publish_stuck_{datetime.now():%Y%m%d_%H%M%S}.png"
        try:
            page.screenshot(path=str(shot), full_page=True)
        except Exception:
            shot = None
        raise _UploadStuck("YouTube Studio's upload dialog stayed open after Publish."
                           + (f" Screenshot: {shot}." if shot else ""))
    for close in ("ytcp-video-share-dialog #close-button", "#close-button"):
        try:
            page.locator(close).first.click(timeout=3000)
            break
        except Exception:
            pass
    return link


def _shorts_list_url(cfg: dict) -> str:
    # "short" = Studio > Content > Shorts; "upload" = the Videos tab (normal videos).
    return f"https://studio.youtube.com/channel/{cfg['channel_id']}/videos/{cfg.get('studio_tab', 'short')}"


def _studio_row(sess, cfg: dict, title: str) -> Optional[dict]:
    """The Short's row in Studio > Content > Shorts: {'visibility', 'draft'} or None."""
    _goto(sess, _shorts_list_url(cfg))

    def _read():
        page = sess._page
        page.locator("ytcp-video-row").first.wait_for(state="visible", timeout=30_000)
        row = page.locator("ytcp-video-row").filter(has_text=title).first
        if not row.count():
            return None
        vis = row.locator(".tablecell-visibility, #visibility-text").first.inner_text(timeout=5000).strip()
        return {"visibility": vis, "draft": vis.lower().startswith("draft")
                or row.get_by_role("button", name="Edit draft").count() > 0}

    try:
        return sess.submit(_read)
    except Exception:
        logger.warning("Could not read the Short's row in YouTube Studio", exc_info=True)
        return None


def _publish_draft(sess, cfg: dict, title: str, visibility: str, thumbnail: Optional[Path] = None) -> str:
    """Open the Short's draft with "Edit draft", add the thumbnail and publish it.
    Returns its link ('' if the link was not shown)."""
    _goto(sess, _shorts_list_url(cfg))

    def _do():
        page = sess._page
        page.locator("ytcp-video-row").first.wait_for(state="visible", timeout=30_000)
        row = page.locator("ytcp-video-row").filter(has_text=title).first
        row.hover()
        row.get_by_role("button", name="Edit draft").first.click()
        page.locator("#title-textarea #textbox").wait_for(state="visible", timeout=60_000)
        page.wait_for_timeout(2000)
        if thumbnail and thumbnail.exists():
            _set_thumbnail(page, thumbnail)
        kids = page.locator("tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']")
        if kids.first.is_visible():
            kids.first.click()
        _to_visibility_step(page)
        return _publish_from_visibility_step(page, visibility)

    link = sess.submit(_do)
    logger.info("Published the draft Short '%s' %s", title, link)
    return link


def _visibility_code(cfg: dict) -> str:
    return {"public": "PUBLIC", "unlisted": "UNLISTED", "private": "PRIVATE"}.get(
        str(cfg.get("visibility", "public")).lower(), "PUBLIC")


def _confirm_published(sess, cfg: dict, title: str, thumbnail: Optional[Path]) -> None:
    """Check Studio really lists the Short as published; publish it if it is a draft."""
    for _ in range(3):
        row = _studio_row(sess, cfg, title)
        if row and not row["draft"]:
            return
        if row and row["draft"]:
            _publish_draft(sess, cfg, title, _visibility_code(cfg), thumbnail)
        else:
            time.sleep(10)  # the list can lag right after an upload
    row = _studio_row(sess, cfg, title)
    if not row or row["draft"]:
        raise _UploadStuck(f"'{title}' is still a draft in YouTube Studio after trying to publish it. "
                           "The Shorts Edge window is left open so Boss can publish it by hand.")


def upload_to_youtube(video: Path, title: str, description: str, cfg: dict, slug: str = "",
                      thumbnail: Optional[Path] = None) -> str:
    prog = _progress(slug) if slug else {}
    if prog.get("uploaded_url") and prog.get("publish_verified"):
        return prog["uploaded_url"]  # already published: never upload twice
    if prog.get("upload_started_at") or prog.get("uploaded_url"):
        # Studio creates the video as soon as the file is handed over, so never
        # upload again: finish the existing one (publish it if it is a draft).
        sess = _get_browser()
        row = _studio_row(sess, cfg, title)
        if row:
            if row["draft"]:
                link = _publish_draft(sess, cfg, title, _visibility_code(cfg), thumbnail)
                _confirm_published(sess, cfg, title, thumbnail)
                link = link or prog.get("uploaded_url") or "uploaded (link not captured)"
            else:
                link = prog.get("uploaded_url") or "uploaded (link not captured)"
            if slug:
                _set_progress(slug, uploaded_url=link, publish_verified=True)
            return link
        if prog.get("uploaded_url"):
            return prog["uploaded_url"]
        raise _NeedsUser(
            f"An upload of this Short was started at {prog['upload_started_at']} but not confirmed. Check YouTube "
            "Studio > Content: if it is there, publish it yourself; if not, say 'make a YouTube short now' with "
            "force to upload it again."
        )
    sess = _get_browser()
    visibility = _visibility_code(cfg)
    url = f"https://studio.youtube.com/channel/{cfg['channel_id']}/videos/upload?d=ud"
    _goto(sess, url)

    def _start():
        page = sess._page
        if "accounts.google.com" in page.url:
            raise _NeedsUser("YouTube Studio needs Boss to sign in to Google in the separate Shorts Edge window (Veronica's main browser is not used for Shorts).")
        picker = page.locator("input[type=file]")
        picker.first.wait_for(state="attached", timeout=45_000)
        if slug:  # recorded before the hand-over: see the guard above
            _set_progress(slug, upload_started_at=datetime.now().isoformat(timespec="seconds"))
        picker.first.set_input_files(str(video))
        page.locator("#title-textarea #textbox").wait_for(state="visible", timeout=60_000)
        return True

    sess.submit(_start)

    def _details():
        page = sess._page
        for selector, text in (("#title-textarea #textbox", title), ("#description-textarea #textbox", description)):
            box = page.locator(selector)
            box.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            page.keyboard.insert_text(text)
            page.wait_for_timeout(400)
        if thumbnail and thumbnail.exists():
            _set_thumbnail(page, thumbnail)
        page.locator("tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']").click()
        _to_visibility_step(page)
        return True

    sess.submit(_details)

    def _upload_status_text() -> str:
        try:
            return sess._page.locator("ytcp-video-upload-progress").first.inner_text(timeout=5000)
        except Exception:
            return ""

    deadline = time.time() + _UPLOAD_WAIT_S
    while time.time() < deadline:
        text = sess.submit(_upload_status_text).lower()
        if text and "uploading" not in text:
            break
        time.sleep(5)
    else:
        raise RuntimeError("YouTube upload did not finish within 15 minutes.")

    link = sess.submit(lambda: _publish_from_visibility_step(sess._page, visibility)) or "uploaded (link not captured)"
    if slug:
        _set_progress(slug, uploaded_url=link)
    _confirm_published(sess, cfg, title, thumbnail)
    if slug:
        _set_progress(slug, publish_verified=True)
    return link


_MAX_PUBLISH_ATTEMPTS = 3


def _has_unverified_uploads(state: dict) -> bool:
    return any(prog.get("uploaded_url") and not prog.get("publish_verified")
               and int(prog.get("publish_attempts") or 0) < _MAX_PUBLISH_ATTEMPTS
               for prog in (state.get("progress") or {}).values())


def _publish_unverified_uploads(cfg: dict) -> None:
    """Shorts recorded as uploaded but never confirmed published in Studio (an
    older run could save one as a draft): publish the drafts, with a thumbnail."""
    for slug, prog in list((_state().get("progress") or {}).items()):
        if (not prog.get("uploaded_url") or prog.get("publish_verified")
                or int(prog.get("publish_attempts") or 0) >= _MAX_PUBLISH_ATTEMPTS):
            continue
        run_dir = _problem_dir(slug)
        try:
            problem = json.loads((run_dir / "problem.json").read_text(encoding="utf-8"))
            lesson = json.loads((run_dir / "lesson.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _set_progress(slug, publish_verified=True)  # nothing to check it against
            continue
        title = _yt_title(problem)
        sess = _get_browser()
        row = _studio_row(sess, cfg, title)
        if row is None:
            logger.warning("'%s' is not in YouTube Studio's Shorts list; not checking it again.", title)
        elif row["draft"]:
            _set_progress(slug, publish_attempts=int(prog.get("publish_attempts") or 0) + 1)
            logger.info("'%s' is still a draft in YouTube Studio; publishing it", title)
            thumbnail = make_thumbnail(problem, lesson, run_dir) if cfg.get("thumbnail", True) else None
            link = _publish_draft(sess, cfg, title, _visibility_code(cfg), thumbnail)
            _confirm_published(sess, cfg, title, thumbnail)
            if link:
                _set_progress(slug, uploaded_url=link)
        _set_progress(slug, publish_verified=True)


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def _cross_post_facebook(cfg: dict, slug: str, short: Path, problem: dict, lesson: dict) -> Optional[str]:
    """Post the finished Short on the Facebook Page too (once per problem). A
    Facebook failure never fails the YouTube run; it is only logged."""
    prog = _progress(slug)
    if prog.get("facebook_url"):
        return prog["facebook_url"]
    if prog.get("facebook_started_at"):
        logger.warning("Facebook post of '%s' was started but not confirmed; not posting it twice.", slug)
        return None
    try:
        from veronica.content.social_post_service import _already_posted, _append_log, _file_key, post_to_facebook

        earlier = _already_posted(short).get("facebook")  # Boss may have posted it by hand
        if earlier:
            _set_progress(slug, facebook_url=earlier)
            return earlier
        _set_progress(slug, facebook_started_at=datetime.now().isoformat(timespec="seconds"))
        thumb = short.with_name("thumbnail.jpg")
        url = post_to_facebook(short, _yt_title(problem), _yt_description(problem, lesson), "reel",
                               thumb if thumb.is_file() else None)
        _set_progress(slug, facebook_url=url)
        try:
            _append_log({"file_key": _file_key(short), "file": str(short), "platform": "facebook", "url": url,
                         "title": _yt_title(problem), "posted_at": datetime.now().isoformat(timespec="seconds")})
        except Exception:
            logger.warning("Could not record the Facebook post in the social log", exc_info=True)
        return url
    except Exception:
        logger.exception("Could not post the Short on Facebook")
        _set_progress(slug, facebook_started_at=None)
        return None


def _cross_post_x(slug: str, problem: dict, links: dict[str, str]) -> Optional[str]:
    """Share the Short's links on X (once per problem). Like Facebook, a failure here is only logged."""
    prog = _progress(slug)
    if prog.get("x_url"):
        return prog["x_url"]
    if prog.get("x_started_at"):
        logger.warning("X post of '%s' was started but not confirmed; not posting it twice.", slug)
        return None
    try:
        from veronica.content.social_post_service import x_post_text

        _set_progress(slug, x_started_at=datetime.now().isoformat(timespec="seconds"))
        url = _x_post(x_post_text(_yt_title(problem), links))  # this run already holds the browser
        _set_progress(slug, x_url=url)
        return url
    except Exception:
        logger.exception("Could not post the Short's links on X")
        _set_progress(slug, x_started_at=None)
        return None


def _cross_post(cfg: dict, run: dict, slug: str, link: str) -> tuple[Optional[str], Optional[str]]:
    """Facebook Reel and X post for a Short that is live on YouTube; each once per
    problem. Called on every path that ends with the Short published."""
    fb_link = x_link = None
    if not (cfg.get("facebook") or cfg.get("x")):
        return None, None
    run_dir = _problem_dir(slug)
    short = run_dir / "short.mp4"
    try:
        problem = json.loads((run_dir / "problem.json").read_text(encoding="utf-8"))
        lesson = json.loads((run_dir / "lesson.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("No problem/lesson files for '%s'; not cross-posting it", slug)
        return None, None
    if cfg.get("facebook") and short.exists():
        fb_link = _cross_post_facebook(cfg, slug, short, problem, lesson)
        if fb_link:
            _update_run(run, facebook_url=fb_link)
    if cfg.get("x") and link.startswith("http"):
        x_link = _cross_post_x(slug, problem, {"youtube": link, "facebook": fb_link or ""})
        if x_link:
            _update_run(run, x_url=x_link)
    return fb_link, x_link


def _cross_post_summary(fb_link: Optional[str], x_link: Optional[str]) -> str:
    return (f" Also on Facebook: {fb_link}" if fb_link else "") + (f" Shared on X: {x_link}" if x_link else "")


def run_daily_short_pipeline(force: bool = False) -> dict[str, Any]:
    """One full run. Resumes today's run from its last finished artifact."""
    global _active_run, _current_step
    if not _run_lock.acquire(blocking=False):
        return {"status": "already_running", "step": _current_step}
    process_lock = _ProcessLock(_SHORTS_DIR / ".pipeline.lock")
    if not process_lock.acquire():
        _run_lock.release()
        return {"status": "already_running", "summary": "Another Veronica window is already making the Short."}
    keep_browser_open = False
    try:
        cfg = _config()
        try:
            _publish_unverified_uploads(cfg)
        except (_Interrupted, _UploadStuck):
            raise
        except Exception:
            logger.warning("Could not check earlier Shorts in YouTube Studio", exc_info=True)
        state = _state()
        run = _today_run(state)
        if run and run.get("status") == "uploaded" and not force:
            # Retry a cross-post that failed or was skipped when it went up.
            fb_link, x_link = _cross_post(cfg, run, run["slug"], run.get("youtube_url") or "")
            return {"status": "already_posted_today", "youtube_url": run.get("youtube_url"),
                    "facebook_url": fb_link, "x_url": x_link}
        if run and run.get("attempts", 0) >= cfg["max_attempts_per_day"] and not force:
            return {"status": "gave_up_today", "error": run.get("error")}

        if not run or run.get("status") == "uploaded":
            # Finish a problem whose notebook/video/upload was already started
            # (e.g. yesterday) before picking a new one: no orphaned notebooks.
            slug = _unfinished_slug(state)
            problem = fetch_problem(slug) if slug else pick_next_problem(state["used"])
            run = {"date": date.today().isoformat(), "slug": problem["slug"], "name": problem["name"],
                   "status": "running", "attempts": 0}
        else:
            problem = fetch_problem(run["slug"])

        slug = run["slug"]
        if force and _progress(slug).get("upload_started_at") and not _progress(slug).get("uploaded_url"):
            # Boss checked Studio and asked to upload again.
            _set_progress(slug, upload_started_at=None)
        if force and int(_progress(slug).get("video_attempts") or 0) >= _MAX_VIDEO_ATTEMPTS:
            _set_progress(slug, video_attempts=0)
        published = _progress(slug).get("uploaded_url")
        if published and _progress(slug).get("publish_verified"):  # published earlier but the run record missed it
            _update_run(run, status="uploaded", step="done", youtube_url=published)
            fb_link, x_link = _cross_post(cfg, run, slug, published)
            return {"status": "uploaded", "problem": problem["name"], "youtube_url": published,
                    "facebook_url": fb_link, "x_url": x_link,
                    "summary": f"'{problem['name']}' was already posted: {published}"
                               + _cross_post_summary(fb_link, x_link)}

        run_dir = _problem_dir(slug)
        _save_json(run_dir / "problem.json", problem)
        _active_run = run
        _update_run(run, status="running", attempts=run.get("attempts", 0) + 1, error="",
                    started_at=datetime.now().isoformat(timespec="seconds"))

        lesson_path = run_dir / "lesson.json"
        if lesson_path.exists():
            lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
        else:
            _step(run, f"solving '{problem['name']}' and running the test cases")
            lesson = solve_and_verify(problem, run_dir)
            _save_json(lesson_path, lesson)
        source = build_source(problem, lesson)
        (run_dir / "notebooklm_source.md").write_text(source, encoding="utf-8")

        short = run_dir / "short.mp4"
        raw = run_dir / "notebooklm.mp4"
        if not short.exists():
            if not raw.exists():
                ready = _ready_after(_progress(slug))
                if ready and ready > datetime.now() and not force:
                    # Queued by Gemini Notebook: don't even open the browser before that time.
                    raise _VideoPending(f"Video scheduled by Gemini Notebook; I'll open the notebook at "
                                        f"{ready:%H:%M on %d %b} to download it.")
                _step(run, "NotebookLM: creating the notebook")
                make_notebooklm_video(problem, source, run_dir, str(cfg.get("video_format", "short")), slug)
            try:
                _check_length(raw, int(cfg["max_seconds"]))
            except RuntimeError:
                # Deliberately unusable (too long): allow one new video, same notebook.
                _set_progress(slug, video_started_at=None)
                raise
            _step(run, "converting to a vertical Short")
            make_vertical_short(raw, short, _short_title(problem), int(cfg["max_seconds"]))
        _check_shutdown()
        thumbnail = None
        if cfg.get("thumbnail", True):
            _step(run, "Gemini: making the thumbnail")
            thumbnail = make_thumbnail(problem, lesson, run_dir)
        _check_shutdown()
        _step(run, "uploading to YouTube Studio")
        link = upload_to_youtube(short, _yt_title(problem), _yt_description(problem, lesson), cfg, slug,
                                 thumbnail=thumbnail)

        _update_run(run, status="uploaded", step="done", youtube_url=link,
                    finished_at=datetime.now().isoformat(timespec="seconds"))
        localize_upload(link, _yt_title(problem), _yt_description(problem, lesson), slug)
        fb_link, x_link = _cross_post(cfg, run, slug, link)
        summary = f"Posted today's Short on '{problem['name']}': {link}" + _cross_post_summary(fb_link, x_link)
        return {"status": "uploaded", "problem": problem["name"], "youtube_url": link,
                "facebook_url": fb_link, "x_url": x_link, "summary": summary}
    except _Interrupted as exc:
        if _active_run:
            # Shutting down isn't a failed attempt; files saved so far are reused.
            _update_run(_active_run, status="interrupted", error=str(exc),
                        attempts=max(0, _active_run.get("attempts", 1) - 1))
        return {"status": "interrupted", "summary": f"{exc} The Short resumes from where it stopped next time."}
    except _VideoPending as exc:
        if _active_run:
            # Waiting on Google isn't a failed attempt.
            _update_run(_active_run, status="waiting_video", error="", step=str(exc)[:200],
                        attempts=max(0, _active_run.get("attempts", 1) - 1))
        return {"status": "waiting_video", "summary": str(exc)}
    except _NeedsUser as exc:
        keep_browser_open = True  # left where it stopped so Boss can see / fix it
        if _active_run:
            _update_run(_active_run, status="needs_user", error=str(exc))
        return {"status": "needs_user", "summary": str(exc)}
    except _UploadStuck as exc:
        logger.error("Daily short upload stuck: %s", exc)
        keep_browser_open = True
        if _active_run:
            _update_run(_active_run, status="needs_user", error=str(exc)[:500])
        return {"status": "needs_user", "summary": str(exc)}
    except Exception as exc:
        logger.exception("Daily short failed")
        if _active_run:
            _update_run(_active_run, status="failed", error=str(exc)[:500])
        return {"status": "failed", "error": str(exc)}
    finally:
        _active_run = None
        _current_step = ""
        # The job is over (done or failed): close its Edge window until the next run.
        if _browser is not None and _browser.is_running and not _shutdown.is_set() and not keep_browser_open:
            try:
                _browser.stop()
            except Exception:
                logger.warning("Could not close the Shorts browser", exc_info=True)
        process_lock.release()
        _run_lock.release()


def localize_upload(link: str, title: str, description: str, slug: str = "") -> bool:
    """Mark a just-published video as spoken in Hindi and add Hindi + English
    titles (YouTube Data API), so YouTube auto-translates the captions and can
    auto-dub it for English viewers. Best-effort: never fails the upload."""
    if slug and _progress(slug).get("localized"):
        return True
    try:
        from veronica.integrations.youtube_api import localize_video

        localize_video(link, title, description)
        if slug:
            _set_progress(slug, localized=True)
        return True
    except Exception as exc:
        logger.warning("Could not set Hindi/English languages on %s: %s", link, exc)
        return False


def queue_next_problem() -> dict[str, Any]:
    """"Assign the next HackerRank problem to NotebookLM": solve + verify it,
    create its notebook and click Generate, then return without waiting. The
    next daily run finds it (_unfinished_slug), downloads the video and posts
    it, so a Short is ready every morning instead of taking 45 minutes."""
    global _current_step
    state = _state()
    pending = _unfinished_slug(state)
    if pending:
        ready = _ready_after(_progress(pending))
        return {"status": "already_queued", "slug": pending,
                "summary": f"'{pending}' is already with NotebookLM" + (f" (ready after {ready:%H:%M %d %b})."
                                                                          if ready else ".")}
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy", "summary": f"The Shorts browser is busy ({_current_step or 'running'})."}
    process_lock = _ProcessLock(_SHORTS_DIR / ".pipeline.lock")
    if not process_lock.acquire():
        _run_lock.release()
        return {"status": "busy", "summary": "Another Veronica window is using the Shorts browser."}
    keep_browser_open = False
    try:
        cfg = _config()
        problem = pick_next_problem(state["used"])
        slug = problem["slug"]
        run_dir = _problem_dir(slug)
        _save_json(run_dir / "problem.json", problem)
        lesson_path = run_dir / "lesson.json"
        if lesson_path.exists():
            lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
        else:
            _current_step = f"solving next problem '{problem['name']}'"
            lesson = solve_and_verify(problem, run_dir)
            _save_json(lesson_path, lesson)
        source = build_source(problem, lesson)
        (run_dir / "notebooklm_source.md").write_text(source, encoding="utf-8")
        _current_step = "NotebookLM: assigning the next problem"
        try:
            make_notebooklm_video(problem, source, run_dir, str(cfg.get("video_format", "short")), slug,
                                  start_only=True)
        except _VideoPending as exc:
            return {"status": "queued", "slug": slug, "problem": problem["name"],
                    "summary": f"Next Short '{problem['name']}': {exc}"}
        return {"status": "queued", "slug": slug, "problem": problem["name"],
                "summary": f"Next Short '{problem['name']}' video is already made; it posts on the next run."}
    except _NeedsUser as exc:
        keep_browser_open = True
        return {"status": "needs_user", "summary": str(exc)}
    except _Interrupted as exc:
        return {"status": "interrupted", "summary": str(exc)}
    except Exception as exc:
        logger.exception("Could not queue the next problem")
        return {"status": "failed", "error": str(exc)[:500]}
    finally:
        _current_step = ""
        if _browser is not None and _browser.is_running and not _shutdown.is_set() and not keep_browser_open:
            try:
                _browser.stop()
            except Exception:
                logger.warning("Could not close the Shorts browser", exc_info=True)
        process_lock.release()
        _run_lock.release()


def _notify(result: dict) -> None:
    status = result.get("status")
    text = str(result.get("summary") or result.get("error") or status)
    events = [{"type": "log", "label": f"YouTube Short: {text}",
               "tone": {"uploaded": "success", "failed": "error"}.get(status, "agent")}]
    # Only runs that actually started lit the node; close it with the outcome.
    if status == "uploaded":
        events.append({"type": "agent", "id": _UI_AGENT, "status": "complete", "output": text})
    elif status in ("failed", "needs_user", "interrupted", "waiting_video"):
        events.append({"type": "agent", "id": _UI_AGENT,
                       "status": "error" if status == "failed" else "waiting",
                       "output": text, "error": text if status == "failed" else None})
    events.append(_threads_event())
    _ui(*events)


def _scheduler_loop() -> None:
    time.sleep(_STARTUP_DELAY_S)  # let Veronica finish starting up
    while not _shutdown.is_set():
        try:
            cfg = _config()
            state = _state()
            run = _today_run(state)
            due = cfg.get("enabled") and (_has_unverified_uploads(state) or not (
                run and (run.get("status") in ("uploaded", "needs_user")
                         or run.get("attempts", 0) >= cfg["max_attempts_per_day"])
            ))
            if due:
                result = run_daily_short_pipeline()
                logger.info("Daily short: %s", result.get("summary") or result.get("error") or result.get("status"))
                _notify(result)
        except Exception:
            logger.exception("Daily short scheduler error")
        _sleep_until_next_check()


def _next_check_s(state: dict, now: Optional[datetime] = None) -> float:
    """Seconds until the next check: hourly, or sooner when a queued video's
    scheduled time comes first (so the download happens right at that time)."""
    now = now or datetime.now()
    wait = float(_CHECK_INTERVAL_S)
    for slug, prog in (state.get("progress") or {}).items():
        if slug in state.get("used", []) or prog.get("uploaded_url"):
            continue
        ready = _ready_after(prog)
        if ready and ready > now:
            wait = min(wait, (ready - now).total_seconds() + 5)
    return max(wait, 60.0)


def _sleep_until_next_check() -> None:
    wait = _next_check_s(_state())
    deadline = time.time() + wait
    while time.time() < deadline and not _shutdown.is_set():
        time.sleep(min(30, max(0.0, deadline - time.time())))


def start_daily_shorts_scheduler(loop: bool = True) -> None:
    """Run today's Short shortly after startup, then re-check every hour.
    loop=False only registers the dashboard snapshots (content_autopilot runs the Short)."""
    global _scheduler_started
    if _scheduler_started:
        return
    _scheduler_started = True
    try:
        from veronica.core.veronica_ui_bridge import add_snapshot

        add_snapshot(_threads_event)
        add_snapshot(_agent_snapshot)
    except Exception:
        logger.warning("Could not register the Shorts dashboard snapshot", exc_info=True)
    if not loop:
        return
    threading.Thread(target=_scheduler_loop, name="daily-shorts", daemon=True).start()
    logger.info("Daily YouTube Shorts scheduler started")


def _x_post(text: str) -> str:
    """Post text on x.com in the Shorts browser; returns the post's link. Caller holds _run_lock."""
    from urllib.parse import quote

    sess = _get_browser()
    _goto(sess, "https://x.com/intent/post?text=" + quote(text, safe=""))

    def _post():
        page = sess._page
        button = page.locator("[data-testid='tweetButton']")
        try:
            button.first.wait_for(state="visible", timeout=30_000)
        except Exception:
            if "/login" in page.url or "/i/flow/" in page.url or page.locator("input[name='text']").count():
                raise _NeedsUser("X needs Boss to sign in once in the separate Shorts Edge window "
                                 "(x.com), then try again.") from None
            raise RuntimeError(f"X's post box did not open ({page.url}).") from None
        for _ in range(20):  # the button stays disabled until X has read the text
            if button.first.is_enabled():
                break
            page.wait_for_timeout(500)
        button.first.click()
        # X shows "Your post was sent" with a View link; the dialog closes.
        link = page.locator("[data-testid='toast'] a[href*='/status/']")
        try:
            link.first.wait_for(state="attached", timeout=20_000)
            return "https://x.com" + link.first.get_attribute("href")
        except Exception:
            pass
        if button.count() and button.first.is_visible():
            alert = page.locator("[role='alert'], [data-testid='toast']")
            msg = alert.first.inner_text(timeout=2_000) if alert.count() else "the post button did nothing"
            raise RuntimeError(f"X did not post it: {msg[:200]}")
        return _x_latest_post(page, text)

    return sess.submit(_post)


def _x_latest_post(page, text: str) -> str:
    """Fallback: find the new post on Boss's profile by its first line."""
    first_line = text.split("\n", 1)[0][:40]
    try:
        profile = page.locator("a[data-testid='AppTabBar_Profile_Link']").first.get_attribute("href")
        page.goto("https://x.com" + profile, wait_until="domcontentloaded", timeout=60_000)
        post = page.locator("article", has_text=first_line).first
        post.wait_for(state="visible", timeout=20_000)
        return "https://x.com" + post.locator("a[href*='/status/']:has(time)").first.get_attribute("href")
    except Exception:
        logger.warning("Posted on X but could not find the post's link", exc_info=True)
        return "posted on X (link not captured)"


def post_text_to_x(text: str) -> str:
    """Post text on Boss's X account through the Shorts Edge window (used by social_post_service)."""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError(f"The daily Short is using the Shorts browser right now ({_current_step or 'running'}). "
                           "Try again when it is done.")
    process_lock = _ProcessLock(_SHORTS_DIR / ".pipeline.lock")
    if not process_lock.acquire():
        _run_lock.release()
        raise RuntimeError("Another Veronica window is using the Shorts browser right now. Try again later.")
    keep_browser_open = False
    try:
        return _x_post(text)
    except _NeedsUser as exc:
        keep_browser_open = True  # left on x.com so Boss can sign in there
        raise RuntimeError(str(exc)) from None
    finally:
        if _browser is not None and _browser.is_running and not _shutdown.is_set() and not keep_browser_open:
            try:
                _browser.stop()
            except Exception:
                logger.warning("Could not close the Shorts browser", exc_info=True)
        process_lock.release()
        _run_lock.release()


def upload_video_to_youtube(video: Path, title: str, description: str, visibility: str = "public",
                            thumbnail: Optional[Path] = None) -> str:
    """Upload any video file through YouTube Studio (used by social_post_service).

    Shares the Shorts Edge window, so it waits for nothing: if the daily Short
    is running it fails fast and Boss can try again later."""
    if not _run_lock.acquire(blocking=False):
        raise RuntimeError(f"The daily Short is using YouTube Studio right now ({_current_step or 'running'}). "
                           "Try again when it is done.")
    process_lock = _ProcessLock(_SHORTS_DIR / ".pipeline.lock")
    if not process_lock.acquire():
        _run_lock.release()
        raise RuntimeError("Another Veronica window is using YouTube Studio right now. Try again later.")
    keep_browser_open = False
    try:
        w, h = _video_size(video)
        cfg = dict(_config(), visibility=visibility,
                   studio_tab="short" if h > w and _duration(video) <= 180 else "upload")
        link = upload_to_youtube(video, _yt_safe(title)[:100], _yt_safe(description)[:4900], cfg,
                                 thumbnail=thumbnail)
        localize_upload(link, _yt_safe(title)[:100], _yt_safe(description)[:4900])
        return link
    except _NeedsUser as exc:
        raise RuntimeError(str(exc)) from None
    except _UploadStuck:
        keep_browser_open = True
        raise
    finally:
        if _browser is not None and _browser.is_running and not _shutdown.is_set() and not keep_browser_open:
            try:
                _browser.stop()
            except Exception:
                logger.warning("Could not close the Shorts browser", exc_info=True)
        process_lock.release()
        _run_lock.release()


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@tool("make_youtube_short_now")
def make_youtube_short_now(force: bool = False) -> dict[str, Any]:
    """
    Start today's YouTube Short right now in the background: next HackerRank Python (Basic) problem -> verified solution -> NotebookLM teaching video -> vertical Short -> upload to Boss's YouTube channel. It also runs automatically once a day. A notebook, video or upload already started for a problem is reused, never duplicated. force=True only when Boss asks: makes another Short even if today's is posted, retries after today's attempts ran out, re-uploads after Boss checked YouTube Studio that an unconfirmed upload is not there, or allows a new video after two unusable ones. Takes 15-45 minutes; check with youtube_shorts_status.
    """
    if _run_lock.locked():
        return {"status": "already_running", "step": _current_step}

    def _bg():
        _notify(run_daily_short_pipeline(force=force))

    threading.Thread(target=_bg, name="daily-short-now", daemon=True).start()
    return {"status": "started", "summary": "Started making today's YouTube Short. It takes 15 to 45 minutes."}


@tool("youtube_shorts_status")
def youtube_shorts_status() -> dict[str, Any]:
    """
    Report the daily YouTube Shorts job: whether it is enabled, what it is doing now, today's run, and the last few posted Shorts.
    """
    cfg = _config()
    state = _state()
    return {
        "enabled": cfg["enabled"],
        "visibility": cfg["visibility"],
        "facebook_cross_post": cfg.get("facebook", False),
        "x_cross_post": cfg.get("x", False),
        "running": _run_lock.locked(),
        "current_step": _current_step,
        "today": _today_run(state),
        "recent": state["runs"][-5:],
        "problems_posted": len(state["used"]),
    }


@tool("configure_youtube_shorts")
def configure_youtube_shorts(
    enabled: Optional[bool] = None, visibility: str = "", video_format: str = "",
    facebook: Optional[bool] = None, x: Optional[bool] = None,
) -> dict[str, Any]:
    """
    Turn the daily YouTube Short on or off (enabled), set the upload visibility (public, unlisted or private), the Gemini Notebook video format: short (vertical, default), explainer or cinematic, and/or facebook=true/false to also post each daily Short on Boss's Facebook Page as a Reel (only when Boss asks for it), and/or x=true/false to also post each daily Short's YouTube and Facebook links on Boss's X account (only when Boss asks for it).
    """
    with _lock:
        cfg = _config()
        if enabled is not None:
            cfg["enabled"] = bool(enabled)
        if visibility:
            v = visibility.strip().lower()
            if v not in ("public", "unlisted", "private"):
                return {"error": "visibility must be public, unlisted or private."}
            cfg["visibility"] = v
        if video_format:
            f = video_format.strip().lower()
            if f not in _VIDEO_FORMATS:
                return {"error": "video_format must be short, explainer or cinematic."}
            cfg["video_format"] = f
        if facebook is not None:
            cfg["facebook"] = bool(facebook)
        if x is not None:
            cfg["x"] = bool(x)
        _save_json(_CONFIG_PATH, cfg)
    _ui(_threads_event())
    return {"status": "ok", "enabled": cfg["enabled"], "visibility": cfg["visibility"],
            "video_format": cfg["video_format"], "facebook": cfg.get("facebook", False),
            "x": cfg.get("x", False)}


SHORTS_LANGCHAIN_TOOLS = [make_youtube_short_now, youtube_shorts_status, configure_youtube_shorts]


def get_shorts_tools() -> list[dict]:
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain

    return get_gemini_tools_from_langchain(SHORTS_LANGCHAIN_TOOLS)


def execute_shorts_function(name: str, args: dict) -> dict[str, Any]:
    for t in SHORTS_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown shorts function: {name}"}
