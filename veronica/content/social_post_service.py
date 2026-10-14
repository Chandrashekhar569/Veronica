"""
Cross-post a video to Boss's Facebook Page and/or YouTube channel.

  * Facebook: native upload through the Graph API (no browser). A vertical
    video of 3-90 s goes up as a Reel, anything else as a normal Page video.
    Needs FB_PAGE_ID / FB_PAGE_TOKEN in .env (see scripts/fb_test_post.py).
  * YouTube: the same YouTube Studio uploader the daily Short uses
    (shorts_service, separate Shorts Edge profile).
  * X: after the upload, a short text post with the YouTube and Facebook
    links, posted on x.com in the same Shorts Edge window (Boss signs in to X
    there once).

Nothing is published on the first call: prepare_video_post returns
'needs_confirmation' with exactly what will be posted where, and only
confirm_video_post(approve=True) starts the upload (in the background).
Every finished post is logged in data/social_posts/log.json so the same file
is never posted to the same platform twice by accident.
"""

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Optional

import requests
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_LOG_PATH = _PROJECT_DIR / "data" / "social_posts" / "log.json"
_PLATFORMS = ("facebook", "youtube")
_FB_FORMATS = ("auto", "reel", "video")
_REEL_MAX_S = 90
_REEL_MIN_S = 3
_CHUNK_TIMEOUT_S = 300
_PENDING_TTL_S = 15 * 60
_X_MAX_CHARS = 280
_X_LINK_CHARS = 23  # X counts every link as 23 characters, whatever its length

_lock = threading.Lock()  # guards _pending / _job / the log file
_pending: Optional[dict] = None
_job: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# Facebook (Graph API)
# ---------------------------------------------------------------------------

def _fb_page_key(page: str) -> str:
    """'' for Boss's main Page, else the short name used in .env (FB_<NAME>_PAGE_ID), e.g. 'storyvault'."""
    key = "".join(ch for ch in (page or "").lower() if ch.isalnum())
    return "" if key in ("", "main", "default") else key


def _fb_env(page: str = "") -> tuple[str, str, str]:
    from veronica.integrations.hf_service import _ensure_env

    _ensure_env()
    key = _fb_page_key(page)
    prefix = f"FB_{key.upper()}_PAGE" if key else "FB_PAGE"
    page_id = os.getenv(f"{prefix}_ID", "").strip()
    token = os.getenv(f"{prefix}_TOKEN", "").strip()
    version = os.getenv("FB_GRAPH_VERSION", "v26.0").strip()
    if not page_id or not token:
        raise RuntimeError(f"{prefix}_ID / {prefix}_TOKEN are not set in .env.")
    return page_id, token, version


def _fb_error(r: requests.Response) -> str:
    try:
        return r.json().get("error", {}).get("message") or r.text[:300]
    except ValueError:
        return r.text[:300]


def facebook_page_name(page: str = "") -> str:
    """Read-only check that the Page token works; returns the Page name."""
    page_id, token, version = _fb_env(page)
    r = requests.get(f"https://graph.facebook.com/{version}/{page_id}",
                     params={"fields": "name", "access_token": token}, timeout=30)
    if not r.ok:
        hint = ""
        if (r.json().get("error", {}).get("code") if r.headers.get("content-type", "").startswith(
                ("application/json", "text/javascript")) else None) == 190:
            hint = (" The Page token has expired or lost its permissions; Boss needs to run"
                    " scripts/fb_refresh_tokens.py with a fresh token from Graph API Explorer.")
        raise RuntimeError(f"Facebook token check failed: {_fb_error(r)}{hint}")
    return r.json()["name"]


def _fb_post_reel(video: Path, description: str, page: str = "") -> tuple[str, str]:
    page_id, token, version = _fb_env(page)
    base = f"https://graph.facebook.com/{version}/{page_id}/video_reels"
    r = requests.post(base, data={"upload_phase": "start", "access_token": token}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Facebook Reel start failed: {_fb_error(r)}")
    video_id = r.json()["video_id"]
    with open(video, "rb") as f:
        r = requests.post(
            f"https://rupload.facebook.com/video-upload/{version}/{video_id}",
            headers={"Authorization": f"OAuth {token}", "offset": "0",
                     "file_size": str(video.stat().st_size)},
            data=f, timeout=_CHUNK_TIMEOUT_S,
        )
    if not r.ok:
        raise RuntimeError(f"Facebook Reel upload failed: {_fb_error(r)}")
    r = requests.post(base, data={"upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED",
                                  "description": description, "access_token": token}, timeout=60)
    if not r.ok or not r.json().get("success", True):
        raise RuntimeError(f"Facebook Reel publish failed: {_fb_error(r)}")
    return video_id, f"https://www.facebook.com/reel/{video_id}"


def _fb_post_video(video: Path, title: str, description: str, page: str = "") -> tuple[str, str]:
    """Resumable upload (works for big files): start -> transfer chunks -> finish."""
    page_id, token, version = _fb_env(page)
    url = f"https://graph-video.facebook.com/{version}/{page_id}/videos"
    r = requests.post(url, data={"upload_phase": "start", "file_size": str(video.stat().st_size),
                                 "access_token": token}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Facebook video start failed: {_fb_error(r)}")
    start = r.json()
    session, video_id = start["upload_session_id"], start["video_id"]
    begin, end = int(start["start_offset"]), int(start["end_offset"])
    with open(video, "rb") as f:
        while begin < end:
            f.seek(begin)
            chunk = f.read(end - begin)
            r = requests.post(url, data={"upload_phase": "transfer", "upload_session_id": session,
                                         "start_offset": str(begin), "access_token": token},
                              files={"video_file_chunk": ("chunk", chunk)}, timeout=_CHUNK_TIMEOUT_S)
            if not r.ok:
                raise RuntimeError(f"Facebook video upload failed at byte {begin}: {_fb_error(r)}")
            begin, end = int(r.json()["start_offset"]), int(r.json()["end_offset"])
    r = requests.post(url, data={"upload_phase": "finish", "upload_session_id": session, "title": title,
                                 "description": description, "access_token": token}, timeout=120)
    if not r.ok or not r.json().get("success", True):
        raise RuntimeError(f"Facebook video publish failed: {_fb_error(r)}")
    return video_id, f"https://www.facebook.com/{page_id}/videos/{video_id}"


def set_facebook_thumbnail(video_id: str, image: Path, page: str = "") -> None:
    """Make image the custom thumbnail (cover) of a Page video or Reel."""
    _, token, version = _fb_env(page)
    with open(image, "rb") as f:
        r = requests.post(f"https://graph.facebook.com/{version}/{video_id}/thumbnails",
                          data={"is_preferred": "true", "access_token": token},
                          files={"source": (image.name, f)}, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Facebook thumbnail failed: {_fb_error(r)}")


def _fb_upload_photo(image: Path, page: str, published: bool, caption: str = "") -> dict:
    page_id, token, version = _fb_env(page)
    data = {"published": "true" if published else "false", "access_token": token}
    if caption:
        data["message"] = caption
    with open(image, "rb") as f:
        r = requests.post(f"https://graph.facebook.com/{version}/{page_id}/photos", data=data,
                          files={"source": (image.name, f)}, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Facebook photo upload failed: {_fb_error(r)}")
    return r.json()


def post_image_to_facebook(image: Path, where: str, caption: str = "", page: str = "") -> dict[str, str]:
    """Post an image on the Page through the Graph API: where = 'feed', 'story' or 'both'.
    Returns {'feed': link, 'story': link} for what was posted."""
    page_id, token, version = _fb_env(page)
    links: dict[str, str] = {}
    if where in ("feed", "both"):
        res = _fb_upload_photo(image, page, published=True, caption=caption)
        links["feed"] = f"https://www.facebook.com/{res.get('post_id') or res['id']}"
    if where in ("story", "both"):
        # A Page photo story takes an unpublished Page photo (stories have no caption).
        photo_id = _fb_upload_photo(image, page, published=False)["id"]
        r = requests.post(f"https://graph.facebook.com/{version}/{page_id}/photo_stories",
                          data={"photo_id": photo_id, "access_token": token}, timeout=60)
        if not r.ok or not r.json().get("success", True):
            raise RuntimeError(f"Facebook story publish failed: {_fb_error(r)}")
        links["story"] = f"https://www.facebook.com/stories/{page_id}"
    return links


def _test_image() -> Path:
    """A plain 1080x1920 test card (story size) with the time on it."""
    from PIL import Image, ImageDraw, ImageFont

    out = _LOG_PATH.parent / f"test_image_{datetime.now():%Y%m%d_%H%M%S}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1080, 1920), (24, 28, 48))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 90)
        small = ImageFont.truetype("arial.ttf", 50)
    except OSError:
        font = small = ImageFont.load_default()
    draw.text((540, 860), "Veronica test post", fill=(255, 255, 255), font=font, anchor="mm")
    draw.text((540, 1000), datetime.now().strftime("%d %b %Y, %H:%M"), fill=(170, 180, 220), font=small, anchor="mm")
    img.save(out)
    return out


def post_to_facebook(video: Path, title: str, description: str, fmt: str = "auto",
                     thumbnail: Optional[Path] = None, page: str = "") -> str:
    """Publish the video on the Page ('' = Boss's main Page) with thumbnail as its cover (best-effort); returns its link."""
    title = title.replace(" #shorts", "").strip()  # YouTube-only tag
    if fmt == "auto":
        fmt = "reel" if _is_short(video, _REEL_MAX_S) and _duration(video) >= _REEL_MIN_S else "video"
    if fmt == "reel":
        text = f"{title}\n\n{description}".strip() if title and title not in description else description
        video_id, url = _fb_post_reel(video, text, page)
    else:
        video_id, url = _fb_post_video(video, title, description, page)
    if thumbnail and thumbnail.is_file():
        try:
            set_facebook_thumbnail(video_id, thumbnail, page)
        except Exception:
            # The video is live either way; Facebook then shows its own frame.
            logger.warning("Posted %s but could not set its thumbnail", url, exc_info=True)
    return url


# ---------------------------------------------------------------------------
# X (x.com in the Shorts browser)
# ---------------------------------------------------------------------------

def x_post_text(title: str, links: dict[str, str]) -> str:
    """'title' plus one line per link, with the title cut so the post fits in 280 characters."""
    title = title.replace(" #shorts", "").strip()
    labelled = [(label, links[p]) for p, label in (("youtube", "▶ YouTube"), ("facebook", "Facebook"))
                if (links.get(p) or "").startswith("http")]
    # each line "label: <link>" + its newline, plus the blank line under the title
    room = _X_MAX_CHARS - sum(len(label) + 2 + _X_LINK_CHARS + 1 for label, _ in labelled) - 1
    if len(title) > room:
        title = title[:max(0, room - 1)].rstrip() + "…"
    return f"{title}\n\n" + "\n".join(f"{label}: {url}" for label, url in labelled)


def post_to_x(text: str) -> str:
    """Publish a text post on Boss's X account; returns its link."""
    from veronica.content.shorts_service import post_text_to_x

    return post_text_to_x(text)


# ---------------------------------------------------------------------------
# Video helpers
# ---------------------------------------------------------------------------

def _duration(video: Path) -> float:
    from veronica.content.shorts_service import _duration as dur

    return dur(video)


def _is_short(video: Path, max_seconds: int) -> bool:
    """Vertical (taller than wide) and not longer than max_seconds."""
    from veronica.content.shorts_service import _video_size

    try:
        w, h = _video_size(video)
        return h > w and _duration(video) <= max_seconds
    except RuntimeError:
        return False


def _file_key(video: Path) -> str:
    st = video.stat()
    return hashlib.sha1(f"{video.name}|{st.st_size}".encode()).hexdigest()[:16]


def _load_log() -> list[dict]:
    try:
        return json.loads(_LOG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _append_log(entry: dict) -> None:
    log = _load_log()
    log.append(entry)
    _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _LOG_PATH.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")


def _already_posted(video: Path, fb_page: str = "") -> dict[str, str]:
    """platform -> link of earlier posts of this file; Facebook only counts posts on the same Page."""
    key = _file_key(video)
    return {e["platform"]: e["url"] for e in _load_log()
            if e.get("file_key") == key and e.get("url")
            and (e["platform"] != "facebook" or e.get("page", "") == fb_page)}


def _latest_short() -> dict:
    """The most recent daily Short that was posted: file, title, description, YouTube link."""
    from veronica.content.shorts_service import _problem_dir, _state, _yt_description, _yt_title

    for run in reversed(_state().get("runs") or []):
        if run.get("status") != "uploaded":
            continue
        run_dir = _problem_dir(run["slug"])
        video = run_dir / "short.mp4"
        if not video.exists():
            continue
        try:
            problem = json.loads((run_dir / "problem.json").read_text(encoding="utf-8"))
            lesson = json.loads((run_dir / "lesson.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        thumb = run_dir / "thumbnail.jpg"
        return {"video": video, "title": _yt_title(problem), "description": _yt_description(problem, lesson),
                "youtube_url": run.get("youtube_url"), "thumbnail": thumb if thumb.is_file() else None}
    raise RuntimeError("No posted daily Short with its video file was found in data/shorts.")


def _resolve(video: str) -> dict:
    v = (video or "").strip().strip('"')
    if v.lower() in ("latest_video", "latest topic video", "topic video"):
        from veronica.content.topic_video_service import latest_ready_video

        job = latest_ready_video()
        if not job:
            raise RuntimeError("No finished topic video yet. Check topic_video_status.")
        thumb = Path(job["thumbnail"]) if job.get("thumbnail") else None
        return {"video": Path(job["video"]), "title": job["title"], "description": job.get("description", ""),
                "thumbnail": thumb if thumb and thumb.is_file() else None}
    if not v or v.lower() in ("latest_short", "latest", "today", "last short"):
        return _latest_short()
    path = Path(v).expanduser()
    if not path.is_absolute():
        path = _PROJECT_DIR / path
    if not path.is_file():
        raise RuntimeError(f"Video file not found: {path}")
    return {"video": path, "title": path.stem.replace("_", " ").replace("-", " ").strip(), "description": "",
            "thumbnail": _sibling_image(path)}


def _sibling_image(video: Path) -> Optional[Path]:
    """my_clip.jpg/.png next to my_clip.mp4, else thumbnail.jpg/.png in the same folder."""
    for name in (video.stem, "thumbnail"):
        for ext in (".jpg", ".jpeg", ".png"):
            cand = video.with_name(name + ext)
            if cand.is_file():
                return cand
    return None


# ---------------------------------------------------------------------------
# Background job
# ---------------------------------------------------------------------------

def _ui(label: str, tone: str = "agent") -> None:
    try:
        from veronica.core.veronica_ui_bridge import emit

        emit({"type": "log", "label": label, "tone": tone})
    except Exception:
        pass


def _run_job(plan: dict) -> None:
    video = Path(plan["video"])
    thumb = Path(plan["thumbnail"]) if plan.get("thumbnail") else None
    results: dict[str, dict] = {}
    for platform in plan["platforms"]:
        with _lock:
            _job.update(step=f"uploading to {platform}")
        try:
            if platform == "facebook":
                url = post_to_facebook(video, plan["title"], plan["description"], plan["facebook_format"], thumb,
                                       page=plan.get("facebook_page", ""))
            else:
                from veronica.content.shorts_service import upload_video_to_youtube

                url = upload_video_to_youtube(video, plan["title"], plan["description"],
                                              plan["youtube_visibility"], thumb)
            results[platform] = {"status": "posted", "url": url}
            with _lock:
                _append_log({"file_key": _file_key(video), "file": str(video), "platform": platform,
                             "url": url, "title": plan["title"],
                             **({"page": plan["facebook_page"]} if platform == "facebook" and plan.get("facebook_page") else {}),
                             "posted_at": datetime.now().isoformat(timespec="seconds")})
            _ui(f"Posted on {platform}: {url}", "success")
        except Exception as exc:
            logger.exception("Posting to %s failed", platform)
            results[platform] = {"status": "failed", "error": str(exc)[:400]}
            _ui(f"Posting on {platform} failed: {exc}", "error")
    if plan.get("x"):
        links = dict(plan.get("links") or {})
        links.update({p: r["url"] for p, r in results.items() if r["status"] == "posted"})
        results["x"] = _share_on_x(video, plan["title"], links)
    with _lock:
        _job.update(status="done", step="", results=results,
                    finished_at=datetime.now().isoformat(timespec="seconds"))


def _share_on_x(video: Path, title: str, links: dict[str, str]) -> dict:
    if not any((u or "").startswith("http") for u in links.values()):
        return {"status": "skipped", "error": "No YouTube or Facebook link to share."}
    with _lock:
        _job.update(step="posting on X")
    try:
        url = post_to_x(x_post_text(title, links))
    except Exception as exc:
        logger.exception("Posting on X failed")
        _ui(f"Posting on X failed: {exc}", "error")
        return {"status": "failed", "error": str(exc)[:400]}
    with _lock:
        _append_log({"file_key": _file_key(video), "file": str(video), "platform": "x", "url": url,
                     "title": title, "posted_at": datetime.now().isoformat(timespec="seconds")})
    _ui(f"Posted on X: {url}", "success")
    return {"status": "posted", "url": url}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@tool("prepare_video_post")
def prepare_video_post(
    video: str = "latest_short",
    platforms: str = "both",
    title: str = "",
    description: str = "",
    facebook_format: str = "auto",
    youtube_visibility: str = "public",
    force: bool = False,
    thumbnail: str = "",
    share_on_x: bool = True,
    facebook_page: str = "main",
) -> dict[str, Any]:
    """
    Get a video ready to post on Boss's Facebook Page and/or YouTube channel (and share the links on X). Nothing is posted yet: it returns needs_confirmation with what will go where; read that to Boss and call confirm_video_post after a clear yes. video: a file path on this PC, "latest_short" (default) for the last daily YouTube Short, or "latest_video" for the last finished topic video (make_topic_video); both reuse their title, description and thumbnail. platforms: facebook, youtube or both. facebook_format: auto (a vertical video of 90 s or less becomes a Reel), reel or video. youtube_visibility: public, unlisted or private. A video already posted on a platform is skipped there unless force=True. thumbnail: image path for the cover; by default the Short's own thumbnail, or an image named like the video (or thumbnail.jpg) in its folder. share_on_x: after the upload also post the title with the YouTube and Facebook links on Boss's X account (default true; skipped if it was already shared there). Uses the Shorts Edge window, where Boss must be signed in to X. facebook_page: main (Boss's usual Page, default) or storyvault (The Story Vault, the 60-second story Reels Page).
    """
    global _pending
    try:
        info = _resolve(video)
    except Exception as exc:
        return {"error": str(exc)}
    words = set(re.split(r"[\s,;/&+]+|\band\b", platforms.strip().lower())) - {""}
    want = [p for p in _PLATFORMS if words & {"both", "all", p}]
    if not want:
        return {"error": "platforms must be facebook, youtube or both."}
    fb_fmt = facebook_format.strip().lower() or "auto"
    if fb_fmt not in _FB_FORMATS:
        return {"error": "facebook_format must be auto, reel or video."}
    yt_vis = youtube_visibility.strip().lower() or "public"
    if yt_vis not in ("public", "unlisted", "private"):
        return {"error": "youtube_visibility must be public, unlisted or private."}

    path: Path = info["video"]
    thumb = Path(thumbnail.strip().strip('"')) if thumbnail.strip() else info.get("thumbnail")
    if thumb and not thumb.is_file():
        return {"error": f"Thumbnail image not found: {thumb}"}
    fb_page = _fb_page_key(facebook_page)
    done = {} if force else _already_posted(path, fb_page)
    if not force and info.get("youtube_url"):
        done.setdefault("youtube", info["youtube_url"])  # the daily Short is already on YouTube
    skipped = {p: done[p] for p in want if p in done}
    want = [p for p in want if p not in done]
    to_x = share_on_x and "x" not in done
    if not want and not to_x:
        return {"status": "already_posted", "links": skipped,
                "summary": "This video is already posted there. Say force to post it again."}
    if "facebook" in want:
        try:
            page = facebook_page_name(fb_page)
        except Exception as exc:
            return {"error": str(exc)}
        if fb_fmt == "auto":
            fb_fmt = "reel" if _is_short(path, _REEL_MAX_S) else "video"

    plan = {
        "video": str(path),
        "platforms": want,
        "title": (title or info["title"]).strip()[:100],
        "description": (description or info["description"]).strip(),
        "facebook_format": fb_fmt,
        "facebook_page": fb_page,
        "youtube_visibility": yt_vis,
        "thumbnail": str(thumb) if thumb else "",
        "x": to_x,
        "links": {p: u for p, u in done.items() if p in _PLATFORMS},
        "created": time.time(),
    }
    with _lock:
        if _job.get("status") == "running":
            return {"status": "busy", "step": _job.get("step"), "summary": "Another video post is still uploading."}
        _pending = plan
    where = []
    if "facebook" in want:
        where.append(f"Facebook Page '{page}' as a {fb_fmt}")
    if "youtube" in want:
        where.append(f"YouTube ({yt_vis})")
    if to_x:
        where.append("then X: a post with the title and the YouTube/Facebook links")
    return {
        "status": "needs_confirmation",
        "video": path.name,
        "size_mb": round(path.stat().st_size / 1_048_576, 1),
        "title": plan["title"],
        "description": plan["description"][:300],
        "post_to": where,
        "thumbnail": thumb.name if thumb else "none (the platform picks a frame)",
        "already_posted_skipped": skipped,
        "summary": f"Ready to post '{plan['title']}' to {' and '.join(where)}. "
                   "Ask Boss; call confirm_video_post(approve=true) only after a clear yes.",
    }


@tool("confirm_video_post")
def confirm_video_post(approve: bool) -> dict[str, Any]:
    """
    Answer the video post prepared by prepare_video_post. approve=true only after Boss clearly said yes to exactly that post; it then uploads in the background (check with video_post_status). approve=false cancels it.
    """
    global _pending
    with _lock:
        plan, _pending = _pending, None
        if not plan:
            return {"error": "Nothing is waiting to be posted. Use prepare_video_post first."}
        if not approve:
            return {"status": "cancelled", "summary": "Okay, not posting it."}
        if time.time() - plan["created"] > _PENDING_TTL_S:
            return {"error": "That request is too old. Prepare the post again and ask Boss."}
        if _job.get("status") == "running":
            return {"status": "busy", "step": _job.get("step")}
        _job.clear()
        _job.update(status="running", step="starting", title=plan["title"], platforms=plan["platforms"],
                    started_at=datetime.now().isoformat(timespec="seconds"))
    threading.Thread(target=_run_job, args=(plan,), name="video-post", daemon=True).start()
    where = plan["platforms"] + (["X"] if plan.get("x") else [])
    return {"status": "started", "summary": f"Posting '{plan['title']}' to {' and '.join(where)}. "
                                            "Facebook takes a minute or two; YouTube a few minutes."}


@tool("video_post_status")
def video_post_status() -> dict[str, Any]:
    """
    Report the current or last video post to Facebook/YouTube/X (step, links, errors) and the last few posts.
    """
    with _lock:
        job = dict(_job)
        recent = _load_log()[-5:]
    return {"job": job or {"status": "idle"}, "pending_confirmation": _pending is not None, "recent": recent}


_IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif")
_pending_image: Optional[dict] = None


@tool("prepare_image_post")
def prepare_image_post(image: str = "test", where: str = "story", caption: str = "",
                       facebook_page: str = "main") -> dict[str, Any]:
    """
    Get an image ready to post on Boss's Facebook Page through the Graph API (never the browser). Nothing is posted yet: it returns needs_confirmation; read it to Boss and call confirm_image_post after a clear yes. image: a file path on this PC, or "test" (default) for a generated test card. where: story (Page story, default), feed (normal Page photo post) or both. caption: text for the feed post (stories have no caption). facebook_page: main (default) or storyvault.
    """
    global _pending_image
    where = where.strip().lower() or "story"
    if where in ("stories", "page story"):
        where = "story"
    if where in ("post", "page", "photo", "timeline"):
        where = "feed"
    if where not in ("story", "feed", "both"):
        return {"error": "where must be story, feed or both."}
    if image.strip().lower() in ("", "test", "test image"):
        try:
            path = _test_image()
        except Exception as exc:
            return {"error": f"Could not make the test image: {exc}"}
    else:
        path = Path(image.strip().strip('"')).expanduser()
        if not path.is_file():
            return {"error": f"Image not found: {path}"}
        if path.suffix.lower() not in _IMAGE_TYPES:
            return {"error": f"Not an image file: {path.name}"}
    fb_page = _fb_page_key(facebook_page)
    try:
        page = facebook_page_name(fb_page)
    except Exception as exc:
        return {"error": str(exc)}
    with _lock:
        _pending_image = {"image": str(path), "where": where, "caption": caption.strip(),
                          "facebook_page": fb_page, "created": time.time()}
    target = {"story": "a story", "feed": "a photo post", "both": "a photo post and a story"}[where]
    return {
        "status": "needs_confirmation",
        "image": str(path),
        "post_to": f"Facebook Page '{page}' as {target}",
        "caption": caption.strip() if where != "story" else "(stories have no caption)",
        "summary": f"Ready to post {path.name} on the Facebook Page '{page}' as {target}. "
                   "Ask Boss; call confirm_image_post(approve=true) only after a clear yes.",
    }


@tool("confirm_image_post")
def confirm_image_post(approve: bool) -> dict[str, Any]:
    """
    Answer the image post prepared by prepare_image_post. approve=true only after Boss clearly said yes to exactly that post; it is then posted through the Facebook Graph API. approve=false cancels it.
    """
    global _pending_image
    with _lock:
        plan, _pending_image = _pending_image, None
    if not plan:
        return {"error": "Nothing is waiting to be posted. Use prepare_image_post first."}
    if not approve:
        return {"status": "cancelled", "summary": "Okay, not posting it."}
    if time.time() - plan["created"] > _PENDING_TTL_S:
        return {"error": "That request is too old. Prepare the post again and ask Boss."}
    image = Path(plan["image"])
    try:
        links = post_image_to_facebook(image, plan["where"], plan["caption"], plan["facebook_page"])
    except Exception as exc:
        logger.exception("Posting the image on Facebook failed")
        return {"status": "failed", "error": str(exc)[:400]}
    with _lock:
        for kind, url in links.items():
            _append_log({"file_key": _file_key(image), "file": str(image), "platform": f"facebook_{kind}",
                         "url": url, "title": plan["caption"][:100],
                         **({"page": plan["facebook_page"]} if plan["facebook_page"] else {}),
                         "posted_at": datetime.now().isoformat(timespec="seconds")})
    _ui(f"Posted the image on Facebook: {', '.join(links.values())}", "success")
    return {"status": "posted", "links": links,
            "summary": "Posted on Facebook: " + ", ".join(f"{k} {u}" for k, u in links.items())}


SOCIAL_LANGCHAIN_TOOLS = [prepare_video_post, confirm_video_post, video_post_status,
                          prepare_image_post, confirm_image_post]


def get_social_tools() -> list[dict]:
    from veronica.core.langchain_bridge import get_gemini_tools_from_langchain

    return get_gemini_tools_from_langchain(SOCIAL_LANGCHAIN_TOOLS)


def execute_social_function(name: str, args: dict) -> dict[str, Any]:
    for t in SOCIAL_LANGCHAIN_TOOLS:
        if t.name == name:
            try:
                return t.invoke(args)
            except Exception as exc:
                return {"error": f"Invalid arguments or execution failed for {name}: {exc}"}
    return {"error": f"Unknown social function: {name}"}
