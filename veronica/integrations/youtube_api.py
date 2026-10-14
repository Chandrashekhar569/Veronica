"""
YouTube Data + Analytics API for Veronica (one OAuth consent, then automatic).

  * localize_video(): after a Short is published, mark its audio as Hindi and
    add English + Hindi titles/descriptions. YouTube then auto-captions the
    Hindi audio, offers auto-translated English captions, and (where the channel
    has it) auto-dubs it into English for English-language viewers.
  * channel_report(): views, watch time, retention, subscribers, likes,
    comments, shares, traffic sources, top countries and top videos for the
    growth agent (growth_agent.py).

One-time setup (Boss):
  1. In the Google Cloud project of credentials.json enable "YouTube Data API v3"
     and "YouTube Analytics API".
  2. Run:  uv run python scripts/youtube_auth.py   and sign in with the channel's
     Google account. The token is saved in data/youtube/token.json.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT, GOOGLE_CREDENTIALS_FILE
from typing import Any, Optional

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_CLIENT_PATH = GOOGLE_CREDENTIALS_FILE
_TOKEN_PATH = _PROJECT_DIR / "data" / "youtube" / "token.json"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


class NotAuthorized(RuntimeError):
    """Boss has not run scripts/youtube_auth.py yet (or the token was revoked)."""


def authorize() -> str:
    """Interactive consent in the browser (only from scripts/youtube_auth.py)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(_CLIENT_PATH), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    _TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    _TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return str(_TOKEN_PATH)


def is_authorized() -> bool:
    return _TOKEN_PATH.is_file()


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not _TOKEN_PATH.is_file():
        raise NotAuthorized("YouTube API is not connected. Run: uv run python scripts/youtube_auth.py")
    creds = Credentials.from_authorized_user_file(str(_TOKEN_PATH), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:
                raise NotAuthorized(f"YouTube token refresh failed ({exc}); run scripts/youtube_auth.py again.")
            _TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotAuthorized("YouTube token is invalid; run scripts/youtube_auth.py again.")
    return creds


def _service(name: str, version: str):
    from googleapiclient.discovery import build

    return build(name, version, credentials=_creds(), cache_discovery=False)


# ---------------------------------------------------------------------------
# Languages: Hindi audio, English + Hindi metadata
# ---------------------------------------------------------------------------

def video_id_from_link(link: str) -> Optional[str]:
    m = re.search(r"(?:shorts/|v=|youtu\.be/|/video/)([A-Za-z0-9_-]{11})", link or "")
    return m.group(1) if m else None


def _hindi_metadata(title: str, description: str) -> dict:
    """Hindi title + description (Devanagari, tech words in English)."""
    from veronica.core.llm_router import fast_chat

    raw = fast_chat(
        "Translate this YouTube title and description into natural, simple Hindi (Devanagari) for Indian "
        "viewers. Keep code, hashtags, links, product and technical words (Python, HackerRank, SQL...) in "
        "English. Title max 95 characters. Reply with ONE JSON object only: {\"title\": ..., \"description\": ...}"
        f"\n\nTITLE: {title}\n\nDESCRIPTION:\n{description[:3000]}",
        task_type="general", temperature=0.2, max_tokens=2048,
    )
    m = re.search(r"\{.*\}", raw or "", re.S)
    data = json.loads(m.group(0)) if m else {}
    if not data.get("title"):
        raise RuntimeError("No Hindi translation")
    return {"title": str(data["title"])[:100].replace("<", "‹").replace(">", "›"),
            "description": str(data.get("description") or description)[:4900].replace("<", "‹").replace(">", "›")}


def localize_video(link: str, title: str, description: str) -> dict:
    """Audio language Hindi; English metadata as default with a Hindi localization."""
    vid = video_id_from_link(link)
    if not vid:
        raise RuntimeError(f"No video id in '{link}'")
    yt = _service("youtube", "v3")
    items = yt.videos().list(part="snippet,localizations", id=vid).execute().get("items") or []
    if not items:
        raise RuntimeError(f"Video {vid} not found on the channel")
    snippet = items[0]["snippet"]
    localizations = dict(items[0].get("localizations") or {})
    localizations["en"] = {"title": snippet.get("title") or title, "description": snippet.get("description") or description}
    try:
        localizations["hi"] = _hindi_metadata(localizations["en"]["title"], localizations["en"]["description"])
    except Exception as exc:
        logger.warning("Hindi title translation skipped: %s", exc)
    body = {
        "id": vid,
        "snippet": {
            "title": snippet["title"], "description": snippet.get("description", ""),
            "categoryId": snippet.get("categoryId", "27"), "tags": snippet.get("tags", []),
            "defaultLanguage": "en", "defaultAudioLanguage": "hi",
        },
        "localizations": localizations,
    }
    yt.videos().update(part="snippet,localizations", body=body).execute()
    logger.info("YouTube %s: audio=hi, metadata en+%s", vid, ",".join(sorted(localizations)))
    return {"video_id": vid, "languages": sorted(localizations)}


# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

def _rows(resp: dict) -> list[dict]:
    names = [h["name"] for h in resp.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in resp.get("rows", []) or []]


def channel_report(days: int = 28) -> dict[str, Any]:
    """Everything the growth agent needs about the channel, last `days` days."""
    yt = _service("youtube", "v3")
    ya = _service("youtubeAnalytics", "v2")
    end = date.today()
    start = end - timedelta(days=days)
    common = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat()}
    metrics = ("views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
               "subscribersGained,subscribersLost,likes,comments,shares")

    ch = (yt.channels().list(part="snippet,statistics,brandingSettings", mine=True).execute().get("items") or [{}])[0]
    totals = _rows(ya.reports().query(metrics=metrics, **common).execute())
    daily = _rows(ya.reports().query(metrics="views,subscribersGained,estimatedMinutesWatched",
                                     dimensions="day", sort="day", **common).execute())
    top = _rows(ya.reports().query(metrics=metrics, dimensions="video", sort="-views", maxResults=15,
                                   **common).execute())
    traffic = _rows(ya.reports().query(metrics="views", dimensions="insightTrafficSourceType", sort="-views",
                                       **common).execute())
    countries = _rows(ya.reports().query(metrics="views", dimensions="country", sort="-views", maxResults=8,
                                         **common).execute())
    try:
        demo = _rows(ya.reports().query(metrics="viewerPercentage", dimensions="ageGroup,gender",
                                        **common).execute())
    except Exception:
        demo = []
    ids = [r["video"] for r in top]
    if ids:
        info = {v["id"]: v for v in yt.videos().list(part="snippet,contentDetails", id=",".join(ids))
                .execute().get("items", [])}
        for r in top:
            v = info.get(r["video"], {})
            r["title"] = v.get("snippet", {}).get("title", "")
            r["published"] = v.get("snippet", {}).get("publishedAt", "")
            r["duration"] = v.get("contentDetails", {}).get("duration", "")
    return {
        "platform": "youtube", "period_days": days,
        "channel": {"title": ch.get("snippet", {}).get("title"),
                    "description": ch.get("snippet", {}).get("description", "")[:1000],
                    "keywords": ch.get("brandingSettings", {}).get("channel", {}).get("keywords", ""),
                    **{k: int(v) for k, v in (ch.get("statistics") or {}).items() if str(v).isdigit()}},
        "totals": totals[0] if totals else {}, "daily": daily, "top_videos": top,
        "traffic_sources": traffic, "countries": countries, "demographics": demo,
    }
