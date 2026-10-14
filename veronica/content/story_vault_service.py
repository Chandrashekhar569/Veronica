"""
The Story Vault: one Hindi story Reel a day on the "The Story Vault" Facebook Page.

  research_and_queue_story()  web research on a fresh Indian mystery / folklore /
                              forgotten-history / twist story -> the LLM writes a
                              Hindi narration script -> a Gemini Notebook (NotebookLM)
                              notebook is created and the Video Overview is started
                              ("assigned"); nothing waits for it.
  post_ready_story()          next Veronica start: reopens that notebook, downloads
                              the finished video, makes a 1080x1920 Reel + Gemini
                              thumbnail and posts it on the Story Vault Page
                              (Graph API, FB_STORYVAULT_PAGE_ID/TOKEN in .env).

It reuses the daily Short's Edge window and its "never create anything twice"
progress records (shorts_service), with slugs "story-<date>-<title>".
State: data/story_vault/state.json, files: data/story_vault/<slug>/.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import date, datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Optional

from veronica.content import shorts_service as ss

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_DIR = _PROJECT_DIR / "data" / "story_vault"
_STATE_PATH = _DIR / "state.json"
_MAX_SECONDS = 90
FB_PAGE = "storyvault"

# Rotated day by day (the growth agent can reorder them via content rules).
THEMES = [
    "a chilling Indian folklore or haunted-place legend (e.g. Bhangarh, Kuldhara, Dumas beach, Shaniwar Wada)",
    "an unsolved Indian mystery or strange true event",
    "a forgotten chapter of Indian history with a surprising twist",
    "an emotional true story from India with a twist ending",
    "a famous world mystery told for Indian viewers",
]

_lock = threading.Lock()


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _load() -> dict:
    try:
        return json.loads(_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"stories": []}


def _save(state: dict) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    _STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _update(slug: str, **fields) -> dict:
    with _lock:
        state = _load()
        for story in state["stories"]:
            if story["slug"] == slug:
                story.update(fields)
                _save(state)
                return dict(story)
    raise KeyError(slug)


def stories() -> list[dict]:
    return _load()["stories"]


def _queued() -> Optional[dict]:
    return next((s for s in stories() if s.get("status") in ("queued", "ready_to_post")), None)


# ---------------------------------------------------------------------------
# Research + script
# ---------------------------------------------------------------------------

def _research(query: str) -> str:
    try:
        from veronica.integrations.web_tools import web_search

        fn = getattr(web_search, "func", web_search)
        res = fn(query, 6)
        items = res.get("results") if isinstance(res, dict) else res
        lines = []
        for r in items or []:
            if isinstance(r, dict):
                lines.append(f"- {r.get('title', '')}: {r.get('snippet') or r.get('body') or ''} ({r.get('url') or r.get('href') or ''})")
        return "\n".join(lines)[:6000]
    except Exception as exc:
        logger.warning("Story research search failed: %s", exc)
        return ""


_STORY_SYSTEM = ("You are the head writer of 'The Story Vault', a Hindi storytelling page for Indian viewers. "
                 "Reply with ONE JSON object only, no markdown fences.")


def _story_prompt(theme: str, notes: str, avoid: list[str]) -> str:
    from veronica.content.growth_agent import content_rules_text

    rules = content_rules_text("story")
    return (
        f"Pick ONE fresh story: {theme}.\n"
        + (f"Research notes (use real facts from here; never invent fake facts about real people):\n{notes}\n" if notes else "")
        + (f"Do NOT repeat these earlier stories: {', '.join(avoid[-40:])}\n" if avoid else "")
        + (f"What our audience responds to: {rules}\n" if rules else "")
        + "Return JSON with keys:\n"
        '  "title": English title, max 60 chars, curiosity-driven, no emojis,\n'
        '  "title_hi": the same title in Hindi (Devanagari),\n'
        '  "hook_hi": first line, a gripping Hindi question or statement (Devanagari),\n'
        '  "script_hi": the full narration in simple spoken Hindi (Devanagari), 170-220 words, 60-80 seconds '
        "aloud: hook, build-up with sensory detail, rising tension, the twist/reveal, then one line asking viewers "
        "to comment what they would have done,\n"
        '  "scenes": 5-7 short English descriptions of visuals for each part of the story,\n'
        '  "facts": 2-4 real facts the story is based on (empty list if pure legend, then say it is a legend),\n'
        '  "caption": Facebook caption: hook line + "#TheStoryVault" + a question for comments (Hindi + English mix),\n'
        '  "hashtags": 6 hashtags, e.g. "#horrorstory",\n'
        '  "thumbnail": one-sentence English description of a dramatic, dark, cinematic thumbnail image.\n'
    )


def write_story(theme: str, notes: str, avoid: list[str]) -> dict:
    from veronica.core.llm_router import fast_chat

    last = ""
    for _ in range(3):
        raw = fast_chat(_story_prompt(theme, notes, avoid) + last, task_type="creative",
                        system_prompt=_STORY_SYSTEM, temperature=0.8, max_tokens=3000)
        try:
            story = ss._extract_json(raw)
            if story.get("title") and story.get("script_hi"):
                return story
        except Exception:
            pass
        last = "\nYOUR PREVIOUS REPLY WAS NOT THE REQUIRED JSON OBJECT. Return only the JSON object."
    raise RuntimeError("The LLM did not return a usable story.")


def build_source(story: dict) -> str:
    scenes = "\n".join(f"{i}. {s}" for i, s in enumerate(story.get("scenes") or [], 1))
    facts = "\n".join(f"- {f}" for f in story.get("facts") or []) or "- This is a legend / folk tale."
    return (
        f"# {story['title']} / {story.get('title_hi', '')}\n\n"
        f"STYLE FOR THE VIDEO: {ss.style_note('story')} This is a STORY, not a lesson: cinematic storytelling, "
        "suspense and emotion; keep the happy, warm narrator but let her voice drop low and slow for the scary "
        "or emotional moments.\n\n"
        f"## Hook\n{story.get('hook_hi', '')}\n\n## Narration (read this story in Hindi)\n{story['script_hi']}\n\n"
        f"## Visual scenes\n{scenes}\n\n## Facts behind the story\n{facts}\n"
    )


def video_prompt(story: dict) -> str:
    return (
        f"Tell the story '{story['title']}' from the source as a gripping vertical story Reel under 85 seconds, "
        "narrated in Hindi exactly following the source's narration. Open with the hook in the first 2 seconds, "
        "show dark cinematic visuals for each scene, build suspense, reveal the twist, end by asking viewers to "
        "comment and follow The Story Vault. Do not turn it into a lecture or add a summary of sources. "
        + ss.style_note("story")
    )


def thumbnail_prompt(story: dict) -> str:
    return (
        "Create an image now (do not ask me any questions): a dramatic, cinematic vertical 9:16 thumbnail for a "
        f"Hindi mystery story Reel. Scene: {story.get('thumbnail') or story['title']}. Big bold Hindi headline "
        f"text: \"{(story.get('title_hi') or story['title'])[:30]}\". Dark moody lighting with gold (#D4A23A) "
        "highlights, high contrast, keep all text in the centre, no watermark."
    )


def _caption(story: dict) -> str:
    tags = story.get("hashtags") or []
    if isinstance(tags, str):
        tags = re.findall(r"#?\w+", tags)
    tag_text = " ".join("#" + str(t).lstrip("#") for t in tags[:8] if str(t).strip("#"))
    if "#TheStoryVault" not in tag_text:
        tag_text = "#TheStoryVault " + tag_text
    return f"{story.get('caption') or story.get('hook_hi', '')}\n\n{tag_text}".strip()[:2000]


# ---------------------------------------------------------------------------
# Browser jobs (share the Shorts Edge window)
# ---------------------------------------------------------------------------

def _with_browser(work):
    if not ss._run_lock.acquire(blocking=False):
        return {"status": "busy", "summary": f"The Shorts browser is busy ({ss._current_step or 'running'})."}
    plock = ss._ProcessLock(ss._SHORTS_DIR / ".pipeline.lock")
    if not plock.acquire():
        ss._run_lock.release()
        return {"status": "busy", "summary": "Another Veronica window is using the Shorts browser."}
    keep_open = False
    try:
        return work()
    except ss._NeedsUser as exc:
        keep_open = True
        return {"status": "needs_user", "summary": str(exc)}
    except ss._Interrupted as exc:
        return {"status": "interrupted", "summary": str(exc)}
    finally:
        try:
            if ss._browser is not None and ss._browser.is_running and not ss._shutdown.is_set() and not keep_open:
                ss._browser.stop()
        except Exception:
            logger.warning("Could not close the Shorts browser", exc_info=True)
        plock.release()
        ss._run_lock.release()


def research_and_queue_story(force: bool = False) -> dict[str, Any]:
    """Research a new story and assign it to Gemini Notebook (one waiting at a time)."""
    waiting = _queued()
    if waiting and not force:
        return {"status": "already_queued", "title": waiting["title"],
                "summary": f"'{waiting['title']}' is already with NotebookLM."}
    state = _load()
    n = len(state["stories"])
    themes = THEMES
    try:
        from veronica.content.growth_agent import preferred_story_themes

        themes = preferred_story_themes(THEMES)
    except Exception:
        pass
    theme = themes[n % len(themes)]
    avoid = [s["title"] for s in state["stories"]]
    notes = _research(f"{theme.split('(')[0]} story India")
    story = write_story(theme, notes, avoid)
    slug = "story-" + date.today().strftime("%Y%m%d") + "-" + (
        re.sub(r"[^a-z0-9]+", "-", story["title"].lower()).strip("-")[:40] or "story")
    run_dir = _DIR / slug
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "story.json").write_text(json.dumps(story, indent=2, ensure_ascii=False), encoding="utf-8")
    source = build_source(story)
    (run_dir / "notebooklm_source.md").write_text(source, encoding="utf-8")
    with _lock:
        state = _load()
        state["stories"].append({"slug": slug, "title": story["title"], "title_hi": story.get("title_hi", ""),
                                 "theme": theme, "status": "researched",
                                 "created": datetime.now().isoformat(timespec="seconds")})
        state["stories"] = state["stories"][-200:]
        _save(state)

    def _work():
        problem = {"slug": slug, "name": story["title"]}
        try:
            ss.make_notebooklm_video(problem, source, run_dir, "short", slug, prompt=video_prompt(story),
                                     start_only=True)
            msg = "video already made"
        except ss._VideoPending as exc:
            msg = str(exc)
        _update(slug, status="queued", step=msg)
        return {"status": "queued", "title": story["title"], "summary": f"Story '{story['title']}': {msg}"}

    try:
        result = _with_browser(_work)
    except Exception as exc:
        logger.exception("Could not assign the story to NotebookLM")
        result = {"status": "failed", "error": str(exc)[:500]}
    if result.get("status") != "queued":
        _update(slug, status="researched", step=result.get("summary") or result.get("error", ""))
    return result


def _story_files(slug: str) -> tuple[Path, dict]:
    run_dir = _DIR / slug
    return run_dir, json.loads((run_dir / "story.json").read_text(encoding="utf-8"))


def post_ready_story() -> dict[str, Any]:
    """Download the oldest assigned story video (if ready) and post it on The Story Vault."""
    state = _load()
    # A researched story whose NotebookLM step failed gets assigned now.
    todo = next((s for s in state["stories"] if s.get("status") in ("queued", "ready_to_post")), None)
    if todo is None:
        retry = next((s for s in state["stories"] if s.get("status") == "researched"), None)
        if retry is None:
            return {"status": "nothing_ready", "summary": "No story is waiting with NotebookLM."}
        todo = retry
    slug = todo["slug"]
    run_dir, story = _story_files(slug)
    short = run_dir / "short.mp4"

    if not short.exists():
        raw = run_dir / "notebooklm.mp4"
        if not raw.exists():
            ready = ss._ready_after(ss._progress(slug))
            if ready and ready > datetime.now():
                return {"status": "waiting_video", "summary": f"'{story['title']}' is ready after {ready:%H:%M %d %b}."}

        def _download():
            if not raw.exists():
                ss.make_notebooklm_video({"slug": slug, "name": story["title"]}, build_source(story), run_dir,
                                         "short", slug, prompt=video_prompt(story))
            ss.make_vertical_short(raw, short, story.get("title_hi") or story["title"], _MAX_SECONDS)
            ss.make_thumbnail({"slug": slug, "name": story["title"]}, {}, run_dir, prompt=thumbnail_prompt(story))
            return {"status": "downloaded"}

        try:
            res = _with_browser(_download)
        except ss._VideoPending as exc:
            _update(slug, status="queued", step=str(exc)[:200])
            return {"status": "waiting_video", "summary": str(exc)}
        except Exception as exc:
            logger.exception("Story video download failed")
            _update(slug, step=str(exc)[:300])
            return {"status": "failed", "error": str(exc)[:500]}
        if res.get("status") != "downloaded":
            return res
        _update(slug, status="ready_to_post", step="")

    from veronica.content.social_post_service import _already_posted, _append_log, _file_key, facebook_page_name, post_to_facebook

    try:
        facebook_page_name(FB_PAGE)
    except Exception as exc:
        # The video and thumbnail are saved; it posts on the next hourly check once the token works.
        return {"status": "needs_user", "summary": f"'{story['title']}' is downloaded and ready, but Facebook "
                                                   f"refused the Story Vault token: {str(exc)[:160]}"}

    earlier = _already_posted(short, FB_PAGE).get("facebook")
    if earlier:
        _update(slug, status="posted", facebook_url=earlier)
        return {"status": "posted", "facebook_url": earlier, "summary": f"Already on The Story Vault: {earlier}"}
    if todo.get("post_started_at"):
        return {"status": "needs_user", "summary": f"Posting '{story['title']}' was started earlier but not "
                                                    "confirmed; check the Page before retrying."}
    _update(slug, post_started_at=datetime.now().isoformat(timespec="seconds"))
    thumb = run_dir / "thumbnail.jpg"
    try:
        url = post_to_facebook(short, story["title"], _caption(story), "reel", thumb if thumb.is_file() else None,
                               page=FB_PAGE)
    except Exception as exc:
        _update(slug, post_started_at=None, step=f"Facebook: {exc}"[:300])
        return {"status": "failed", "error": f"Facebook post failed: {exc}"}
    _update(slug, status="posted", facebook_url=url, posted_at=datetime.now().isoformat(timespec="seconds"))
    try:
        _append_log({"file_key": _file_key(short), "file": str(short), "platform": "facebook", "page": FB_PAGE,
                     "url": url, "title": story["title"], "posted_at": datetime.now().isoformat(timespec="seconds")})
    except Exception:
        logger.warning("Could not log the Story Vault post", exc_info=True)
    return {"status": "posted", "facebook_url": url, "summary": f"Posted '{story['title']}' on The Story Vault: {url}"}


def posted_today() -> bool:
    today = date.today().isoformat()
    return any((s.get("posted_at") or "").startswith(today) for s in stories())
