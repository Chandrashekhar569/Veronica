"""
Topic videos: "make a video on SQL joins and put it on Facebook".

For any topic Boss teaches (AI, Python, SQL, Pandas, Power BI, ...):

  1. the LLM writes a short beginner lesson (optionally from a file or web
     page Boss gives), saved as the notebook's only source,
  2. Gemini Notebook (NotebookLM) makes a vertical Video Overview from it, in
     the same Shorts Edge window and with the same "never create twice" rules
     as the daily Short (shorts_service.make_notebooklm_video),
  3. it becomes a 1080x1920 Short (<= 90 s) and Gemini draws a thumbnail,
  4. the finished video is NOT posted by itself: Veronica tells Boss it is
     ready, and posting goes through social_post_service (prepare_video_post
     -> Boss says yes -> confirm_video_post).

Jobs live in data/topic_videos/state.json, files in data/topic_videos/<slug>/.
A job waiting for Gemini Notebook ("Scheduled for ...") keeps waiting in the
background and is resumed when Veronica starts again.
"""

import json
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Optional

import requests
from langchain_core.tools import tool

from veronica.content import shorts_service as ss

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_DIR = _PROJECT_DIR / "data" / "topic_videos"
_STATE_PATH = _DIR / "state.json"
_MAX_SECONDS = 90
_MAX_SOURCE_CHARS = 12_000
_BUSY_RETRY_S = 5 * 60
_BUSY_MAX_WAIT_S = 3 * 3600
_PENDING_RETRY_S = 3600
_PLATFORMS = ("facebook", "youtube", "both")

_SUBJECTS = {
    "power bi": ("Power BI", "DAX"), "powerbi": ("Power BI", "DAX"), "dax": ("Power BI", "DAX"),
    "pandas": ("Pandas", "Python (pandas)"), "dataframe": ("Pandas", "Python (pandas)"),
    "sql": ("SQL", "SQL"), "query": ("SQL", "SQL"), "join": ("SQL", "SQL"),
    "machine learning": ("AI", "Python"), "ai": ("AI", "Python"), "llm": ("AI", "Python"),
    "prompt": ("AI", "text"), "chatgpt": ("AI", "text"), "neural": ("AI", "Python"),
    "python": ("Python", "Python"),
}

_lock = threading.Lock()
_worker: Optional[threading.Thread] = None


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _load() -> dict:
    try:
        return json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"jobs": []}


def _save(state: dict) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    _STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _update(job_id: str, **fields) -> dict:
    with _lock:
        state = _load()
        for job in state["jobs"]:
            if job["id"] == job_id:
                job.update(fields)
                _save(state)
                return dict(job)
    raise KeyError(job_id)


def _ui(label: str, tone: str = "agent") -> None:
    try:
        from veronica.core.veronica_ui_bridge import emit

        emit({"type": "log", "label": label, "tone": tone})
    except Exception:
        pass


def latest_ready_video() -> Optional[dict]:
    """The newest finished topic video (for social_post_service 'latest_video')."""
    for job in reversed(_load()["jobs"]):
        if job.get("status") == "ready" and Path(job.get("video", "")).is_file():
            return job
    return None


# ---------------------------------------------------------------------------
# Lesson
# ---------------------------------------------------------------------------

def _subject(topic: str, subject: str) -> tuple[str, str]:
    text = f"{subject} {topic}".lower()
    for key, value in _SUBJECTS.items():
        if re.search(rf"\b{re.escape(key)}\b", text):
            return value
    return (subject.strip().title() or "Tech", "Python")


def _slug(topic: str) -> str:
    return "topic-" + (re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50] or "video")


def _read_source(source: str) -> str:
    """Text of a file (txt/md/code/pdf) or a web page Boss pointed to."""
    s = (source or "").strip().strip('"')
    if not s:
        return ""
    if re.match(r"https?://", s):
        r = requests.get(s, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        return ss._html_to_text(r.text)[:_MAX_SOURCE_CHARS]
    path = Path(s).expanduser()
    if not path.is_file():
        raise RuntimeError(f"Source not found: {s}")
    if path.suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(path) as doc:
            return "\n".join(page.get_text() for page in doc)[:_MAX_SOURCE_CHARS]
    return path.read_text(encoding="utf-8", errors="ignore")[:_MAX_SOURCE_CHARS]


_LESSON_SYSTEM = (
    "You write very short, correct beginner lessons for 60-90 second vertical teaching videos. "
    "Reply with ONE JSON object only, no markdown fences."
)


def _lesson_prompt(topic: str, subject: str, code_lang: str, material: str) -> str:
    base = (f"\nBase the lesson ONLY on this material Boss provided:\n---\n{material}\n---\n" if material else "")
    return (
        f"Write a beginner lesson on: \"{topic}\" (subject: {subject}).{base}\n"
        "Return JSON with keys:\n"
        '  "title": catchy title, max 60 chars, no emojis,\n'
        '  "hook": one Hinglish question in Roman script that makes an Indian beginner want to watch '
        '(e.g. "Kya aap jaante ho SQL mein do tables kaise judte hain?"),\n'
        '  "idea": the core idea in 2 simple sentences,\n'
        '  "steps": 3-5 short steps,\n'
        f'  "example": a tiny, correct {code_lang} example with Indian data (rupees, UPI payments, Flipkart '
        'orders, IPL scores, Indian names and cities), or a concrete text example if not code,\n'
        '  "example_output": what the example prints/returns, exactly,\n'
        '  "mistake": one common beginner mistake and the fix,\n'
        '  "recap": one sentence,\n'
        '  "hashtags": 5 hashtags without spaces, e.g. "#sql".\n'
        "Very simple Indian English for Indian students and freshers. Everything must be technically correct."
    )


def write_lesson(topic: str, subject: str, code_lang: str, material: str) -> dict:
    from veronica.core.llm_router import fast_chat

    last = ""
    for _ in range(3):
        raw = fast_chat(_lesson_prompt(topic, subject, code_lang, material) + last, task_type="general",
                        system_prompt=_LESSON_SYSTEM, temperature=0.3, max_tokens=2048)
        try:
            lesson = ss._extract_json(raw)
            if lesson.get("title") and lesson.get("idea") and lesson.get("example"):
                return lesson
        except Exception:
            pass
        last = "\nYOUR PREVIOUS REPLY WAS NOT THE REQUIRED JSON OBJECT. Return only the JSON object."
    raise RuntimeError("The LLM did not return a usable lesson.")


def build_source(topic: str, subject: str, lesson: dict, material: str) -> str:
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(lesson.get("steps") or [], 1))
    text = (
        f"# {lesson['title']}\n\nSTYLE FOR THE VIDEO: {ss.style_note('topic')}\n\nSubject: {subject}\nTopic: {topic}\n\n"
        f"## Hook\n{lesson.get('hook', '')}\n\n## The idea\n{lesson['idea']}\n\n## Steps\n{steps}\n\n"
        f"## Example\n```\n{lesson['example']}\n```\n\nOutput / result:\n```\n{lesson.get('example_output', '')}\n```\n\n"
        f"## Common mistake\n{lesson.get('mistake', '')}\n\n## Recap\n{lesson.get('recap', '')}\n"
    )
    if material:
        text += f"\n## Reference material\n{material}\n"
    return text


def video_prompt(topic: str, subject: str, lesson: dict) -> str:
    return (
        f"Teach '{lesson['title']}' ({subject}) to complete beginners, using only the source. "
        f"Stay on this one topic: {topic}. Keep it under 90 seconds, fast-paced, very simple language: "
        "1) open with the hook question; 2) the idea; 3) the example from the source on screen, step by step, "
        "and its exact output; 4) the common mistake and the fix; 5) a one-line recap. "
        "Use only the example and output in the source; do not invent other code. " + ss.style_note("topic")
    )


def thumbnail_prompt(subject: str, lesson: dict) -> str:
    return (
        "Create an image now (do not ask me any questions): a bold, eye-catching vertical 9:16 thumbnail "
        f"for a short {subject} lesson.\nBig readable headline text: \"{ss._yt_safe(lesson['title'])[:40]}\" "
        f"and a smaller label \"{subject} in 60 seconds\". Dark tech background, a short snippet of the "
        "example on a laptop or editor, high contrast, modern. Keep all text inside the centre of the image, "
        "away from the edges. No watermark, no extra words."
    )


def _post_text(subject: str, lesson: dict) -> tuple[str, str]:
    title = f"{lesson['title']} | {subject} in 60 seconds"[:100]
    raw_tags = lesson.get("hashtags") or []
    if isinstance(raw_tags, str):  # models sometimes return "#sql#join #db"
        raw_tags = re.findall(r"#?\w+", raw_tags)
    tags = " ".join("#" + str(t).lstrip("#") for t in raw_tags[:6] if str(t).strip("#"))
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(lesson.get("steps") or [], 1))
    description = (f"{lesson.get('hook', '')}\n\n{lesson['idea']}\n\n{steps}\n\n"
                   f"Common mistake: {lesson.get('mistake', '')}\n\n{tags}").strip()
    return title, ss._yt_safe(description)[:4900]


# ---------------------------------------------------------------------------
# The job (background)
# ---------------------------------------------------------------------------

def _acquire_browser_locks(job_id: str) -> Optional[ss._ProcessLock]:
    """The Shorts Edge window is shared with the daily Short: wait for it."""
    deadline = time.time() + _BUSY_MAX_WAIT_S
    while time.time() < deadline:
        if ss._run_lock.acquire(blocking=False):
            plock = ss._ProcessLock(ss._SHORTS_DIR / ".pipeline.lock")
            if plock.acquire():
                return plock
            ss._run_lock.release()
        _update(job_id, step="waiting for the daily Short to finish with the browser")
        for _ in range(_BUSY_RETRY_S):
            ss._check_shutdown()
            time.sleep(1)
    return None


def _release(plock: ss._ProcessLock, keep_open: bool = False) -> None:
    try:
        if ss._browser is not None and ss._browser.is_running and not ss._shutdown.is_set() and not keep_open:
            ss._browser.stop()
    except Exception:
        logger.warning("Could not close the Shorts browser", exc_info=True)
    plock.release()
    ss._run_lock.release()


def _run_job(job_id: str) -> None:
    while True:
        job = next(j for j in _load()["jobs"] if j["id"] == job_id)
        try:
            plock = _acquire_browser_locks(job_id)
        except ss._Interrupted:
            return
        if plock is None:
            _update(job_id, status="failed", error="The Shorts browser stayed busy for 3 hours.")
            return
        keep_open = False
        try:
            _make(job)
            return
        except ss._VideoPending as exc:
            ready = ss._ready_after(ss._progress(job["slug"]))
            wait = max(60, (ready - datetime.now()).total_seconds()) if ready else _PENDING_RETRY_S
            _update(job_id, status="waiting_video", step=str(exc)[:200])
        except ss._Interrupted:
            _update(job_id, status="waiting_video", step="paused: Veronica closed; resumes on next start")
            return
        except (ss._NeedsUser, ss._UploadStuck) as exc:
            keep_open = True  # left where it stopped so Boss can see / fix it
            _update(job_id, status="needs_user", error=str(exc)[:500])
            _ui(f"Topic video needs you: {exc}", "error")
            return
        except Exception as exc:
            logger.exception("Topic video failed")
            _update(job_id, status="failed", error=str(exc)[:500])
            _ui(f"Topic video failed: {exc}", "error")
            return
        finally:
            _release(plock, keep_open)
        for _ in range(int(min(wait, 6 * 3600))):  # Gemini Notebook queued it: come back then
            if ss._shutdown.is_set():
                return
            time.sleep(1)


def _make(job: dict) -> None:
    job_id, slug = job["id"], job["slug"]
    run_dir = _DIR / slug
    run_dir.mkdir(parents=True, exist_ok=True)
    _update(job_id, status="running", error="")
    subject, code_lang = job["subject"], job["code_lang"]

    lesson_path = run_dir / "lesson.json"
    material = (run_dir / "material.txt").read_text(encoding="utf-8") if (run_dir / "material.txt").exists() else ""
    if lesson_path.exists():
        lesson = json.loads(lesson_path.read_text(encoding="utf-8"))
    else:
        _update(job_id, step="writing the lesson")
        lesson = write_lesson(job["topic"], subject, code_lang, material)
        lesson_path.write_text(json.dumps(lesson, indent=2, ensure_ascii=False), encoding="utf-8")
    source = build_source(job["topic"], subject, lesson, material)
    (run_dir / "notebooklm_source.md").write_text(source, encoding="utf-8")
    problem = {"slug": slug, "name": lesson["title"]}

    short = run_dir / "short.mp4"
    raw = run_dir / "notebooklm.mp4"
    if not short.exists():
        if not raw.exists():
            ready = ss._ready_after(ss._progress(slug))
            if ready and ready > datetime.now():
                # Queued by Gemini Notebook: don't open the browser before that time.
                raise ss._VideoPending(f"Video scheduled by Gemini Notebook; I'll open the notebook at "
                                       f"{ready:%H:%M on %d %b} to download it.")
            _update(job_id, step="Gemini Notebook: making the video (10-45 min)")
            ss.make_notebooklm_video(problem, source, run_dir, "short", slug,
                                     prompt=video_prompt(job["topic"], subject, lesson))
        try:
            ss._check_length(raw, _MAX_SECONDS)
        except RuntimeError:
            ss._set_progress(slug, video_started_at=None)  # allow one new video in the same notebook
            raise
        _update(job_id, step="converting to a vertical Short")
        ss.make_vertical_short(raw, short, f"{subject}\n{lesson['title'][:40]}", _MAX_SECONDS)
    _update(job_id, step="Gemini: making the thumbnail")
    thumb = ss.make_thumbnail(problem, lesson, run_dir, prompt=thumbnail_prompt(subject, lesson))
    title, description = _post_text(subject, lesson)
    _update(job_id, status="ready", step="", video=str(short), thumbnail=str(thumb or ""), title=title,
            description=description, finished_at=datetime.now().isoformat(timespec="seconds"))
    _ui(f"Topic video ready: '{title}'. Ask Boss before posting it.", "success")


def _start_worker(job_id: str) -> None:
    global _worker
    _worker = threading.Thread(target=_run_job, args=(job_id,), name="topic-video", daemon=True)
    _worker.start()


def start_topic_video_worker() -> None:
    """On startup: resume a job that was running or waiting for Gemini Notebook."""
    for job in _load()["jobs"]:
        retry = (job.get("status") == "needs_user"
                 and not re.search(r"sign.?in|log.?in|captcha", job.get("error") or "", re.I))
        if job.get("status") in ("queued", "running", "waiting_video") or retry:
            # needs_user from a page that didn't load ("blank", "not found") is retried, not left stuck.
            _start_worker(job["id"])
            return


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@tool("make_topic_video")
def make_topic_video(topic: str, source: str = "", subject: str = "", platforms: str = "facebook",
                     force: bool = False) -> dict[str, Any]:
    """
    Make a short vertical teaching video on any topic Boss names (AI, Python, SQL, Pandas, Power BI, ...) with Gemini Notebook (NotebookLM): the LLM writes the lesson, Gemini Notebook makes the video, Gemini draws the thumbnail. source: optional file path (txt, md, code, pdf) or web link to base the lesson on. platforms: where Boss wants it later (facebook, youtube or both); nothing is posted automatically - when topic_video_status says ready, ask Boss and use prepare_video_post with video "latest_video". Runs in the background, 15-45 minutes. force=True makes a new video for a topic that already has one.
    """
    topic = (topic or "").strip()
    if not topic:
        return {"error": "Tell me the topic for the video."}
    words = set(re.split(r"[\s,;/&+]+|\band\b", platforms.strip().lower())) - {""}
    plat = ("both" if words & {"both", "all"} or {"facebook", "youtube"} <= words
            else next(iter(words), "facebook"))
    if plat not in _PLATFORMS:
        return {"error": "platforms must be facebook, youtube or both."}
    try:
        material = _read_source(source)
    except Exception as exc:
        return {"error": f"Could not read the source: {exc}"}
    subj, code_lang = _subject(topic, subject)
    slug = _slug(topic)
    with _lock:
        state = _load()
        active = [j for j in state["jobs"] if j.get("status") in ("queued", "running", "waiting_video")]
        if active:
            return {"status": "busy", "topic": active[-1]["topic"], "step": active[-1].get("step"),
                    "summary": f"Still making the video on '{active[-1]['topic']}'. One at a time."}
        done = next((j for j in reversed(state["jobs"]) if j["slug"] == slug and j.get("status") == "ready"), None)
        if done and not force:
            return {"status": "already_made", "title": done.get("title"), "video": done.get("video"),
                    "summary": "A video on this topic is already made. Say force to make a new one, or post "
                               "it with prepare_video_post(video='latest_video')."}
        run_dir = _DIR / slug
        if force:
            for name in ("lesson.json", "notebooklm.mp4", "short.mp4", "thumbnail.jpg", "notebooklm_source.md"):
                (run_dir / name).unlink(missing_ok=True)
            for old in run_dir.glob("thumbnail_gemini.*"):
                old.unlink(missing_ok=True)
            ss._set_progress(slug, video_started_at=None, video_attempts=None)
        run_dir.mkdir(parents=True, exist_ok=True)
        if material:
            (run_dir / "material.txt").write_text(material, encoding="utf-8")
        job = {"id": f"{slug}-{int(time.time())}", "topic": topic, "subject": subj, "code_lang": code_lang,
               "slug": slug, "platforms": plat, "status": "queued", "step": "starting",
               "created": datetime.now().isoformat(timespec="seconds")}
        state["jobs"].append(job)
        state["jobs"] = state["jobs"][-30:]
        _save(state)
    _start_worker(job["id"])
    return {"status": "started", "topic": topic, "subject": subj,
            "summary": f"Making a {subj} video on '{topic}'. It takes 15 to 45 minutes; I'll ask you before "
                       f"posting it on {plat}."}


@tool("topic_video_status")
def topic_video_status() -> dict[str, Any]:
    """
    Report the topic video job: step, errors, or 'ready' with its title. When ready, read the title to Boss and, on request, post it with prepare_video_post(video="latest_video", platforms=<the job's platforms>).
    """
    jobs = _load()["jobs"]
    if not jobs:
        return {"status": "idle", "summary": "No topic videos yet."}
    last = jobs[-1]
    keys = ("topic", "subject", "status", "step", "error", "title", "platforms", "video", "finished_at")
    return {"current": {k: last.get(k) for k in keys if last.get(k)},
            "recent": [{"topic": j["topic"], "status": j.get("status"), "title": j.get("title")} for j in jobs[-5:]]}


TOPIC_LANGCHAIN_TOOLS = [make_topic_video, topic_video_status]


def get_topic_tools() -> list[dict]:
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain

    return get_gemini_tools_from_langchain(TOPIC_LANGCHAIN_TOOLS)


def execute_topic_function(name: str, args: dict) -> dict[str, Any]:
    for t in TOPIC_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown topic video function: {name}"}
