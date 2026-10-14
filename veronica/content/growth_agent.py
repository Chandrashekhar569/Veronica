"""
Growth agent: reads the YouTube channel and both Facebook Pages (A CS Tech and
The Story Vault), understands the numbers and makes the content better over time.

Loop (run by content_autopilot once a day, or "Analyze now" in the UI):
  1. collect()   YouTube Analytics (youtube_api.channel_report) + Facebook Graph
                 Page/Reel insights -> data/growth/snapshots/<date>.json
  2. kpis()      deterministic numbers + change vs the previous snapshot (no LLM)
  3. analyze()   a LangChain Deep Agent (deepagents) reads the metrics, what was
                 posted, its own long-term memory and the last strategy's
                 experiments, decides what worked, writes lessons to memory and
                 saves a new strategy (data/growth/strategy.json). Falls back to
                 one LLM call when the deep agent is unavailable.
  4. The strategy's content_rules / story theme order are injected into every
     new video prompt (shorts_service.style_note, story_vault_service), so the
     next videos follow what the audience actually responds to.

Profile changes on the channel/Page (description, keywords, pinned post...)
are never made automatically: they are listed as actions with owner "you".

Memory (plain Markdown, editable): data/growth/memories/ (AGENTS.md always in
context, experiments.md, platforms/*.md).
Facebook needs the read_insights permission on the Page tokens
(scripts/fb_refresh_tokens.py).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Optional

import requests
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_DIR = _PROJECT_DIR / "data" / "growth"
_SNAP_DIR = _DIR / "snapshots"
_STRATEGY_PATH = _DIR / "strategy.json"
MEM_ROOT = _DIR / "memories"
FB_PAGES = {"": "A CS Tech", "storyvault": "The Story Vault"}
_AGENT_CALL_LIMIT = int(os.getenv("GROWTH_AGENT_MAX_MODEL_CALLS", "25"))

_agent = None
_agent_lock = threading.Lock()
_run_lock = threading.Lock()
_status: dict[str, Any] = {"state": "idle"}


# ---------------------------------------------------------------------------
# 1. Collect
# ---------------------------------------------------------------------------

def _fb_get(path: str, token: str, version: str, **params) -> dict:
    r = requests.get(f"https://graph.facebook.com/{version}/{path}", params={**params, "access_token": token},
                     timeout=30)
    if not r.ok:
        try:
            msg = r.json().get("error", {}).get("message", r.text[:200])
        except ValueError:
            msg = r.text[:200]
        raise RuntimeError(msg)
    return r.json()


def _fb_insight_values(data: dict) -> list:
    return [v.get("value") for v in (data.get("values") or [])]


def collect_facebook(page: str = "", days: int = 28) -> dict[str, Any]:
    """Followers, page insights and per-Reel/post engagement for one Page."""
    from veronica.content.social_post_service import _fb_env

    page_id, token, version = _fb_env(page)
    out: dict[str, Any] = {"platform": "facebook", "page_key": page or "main", "name": FB_PAGES.get(page, page),
                           "errors": []}
    try:
        out["page"] = _fb_get(page_id, token, version, fields="name,followers_count,fan_count,about,category")
    except Exception as exc:
        if "access token" in str(exc).lower():
            raise RuntimeError(f"Facebook token for {out['name']} is invalid or expired - run "
                               f"scripts/fb_refresh_tokens.py ({exc})"[:300])
        out["errors"].append(f"page: {exc}")
        out["page"] = {}
    since = int((datetime.now() - timedelta(days=days)).timestamp())
    insights: dict[str, Any] = {}
    # Asked one by one: Meta retires metrics often, one bad name must not hide the rest.
    for metric in ("page_impressions_unique", "page_post_engagements", "page_follows", "page_views_total",
                   "page_video_views", "page_daily_follows_unique"):
        try:
            data = _fb_get(f"{page_id}/insights", token, version, metric=metric, period="day", since=since)
            values = [v for v in (_fb_insight_values(d) for d in data.get("data", [])) for v in v]
            nums = [v for v in values if isinstance(v, (int, float))]
            insights[metric] = {"total": sum(nums), "daily": nums[-days:]}
        except Exception as exc:
            out["errors"].append(f"{metric}: {exc}"[:200])
    out["insights"] = insights

    reels = []
    try:
        data = _fb_get(f"{page_id}/video_reels", token, version, fields="id,description,created_time,length",
                       limit=15)
        for v in data.get("data", []):
            item = {"id": v["id"], "text": (v.get("description") or "")[:140], "created": v.get("created_time"),
                    "length_s": v.get("length")}
            try:
                vi = _fb_get(f"{v['id']}/video_insights", token, version)
                for d in vi.get("data", []):
                    vals = _fb_insight_values(d)
                    if vals and isinstance(vals[-1], (int, float)):
                        item[d["name"]] = vals[-1]
                    elif vals and isinstance(vals[-1], dict):
                        item[d["name"]] = sum(x for x in vals[-1].values() if isinstance(x, (int, float)))
            except Exception as exc:
                item["insights_error"] = str(exc)[:120]
            reels.append(item)
    except Exception as exc:
        out["errors"].append(f"reels: {exc}"[:200])
    out["reels"] = reels

    posts = []
    try:
        data = _fb_get(f"{page_id}/posts", token, version, limit=15,
                       fields="id,message,created_time,shares,reactions.summary(true).limit(0),"
                              "comments.summary(true).limit(0)")
        for p in data.get("data", []):
            posts.append({"id": p["id"], "text": (p.get("message") or "")[:140], "created": p.get("created_time"),
                          "reactions": p.get("reactions", {}).get("summary", {}).get("total_count", 0),
                          "comments": p.get("comments", {}).get("summary", {}).get("total_count", 0),
                          "shares": (p.get("shares") or {}).get("count", 0)})
    except Exception as exc:
        out["errors"].append(f"posts: {exc}"[:200])
    out["posts"] = posts
    return out


def collect(days: int = 28) -> dict[str, Any]:
    snap: dict[str, Any] = {"date": date.today().isoformat(), "collected_at": datetime.now().isoformat(timespec="seconds"),
                            "period_days": days, "errors": {}}
    try:
        from veronica.integrations.youtube_api import channel_report

        snap["youtube"] = channel_report(days)
    except Exception as exc:
        snap["errors"]["youtube"] = str(exc)[:300]
    for key in FB_PAGES:
        name = "facebook_" + (key or "main")
        try:
            snap[name] = collect_facebook(key, days)
        except Exception as exc:
            snap["errors"][name] = str(exc)[:300]
    _SNAP_DIR.mkdir(parents=True, exist_ok=True)
    (_SNAP_DIR / f"{snap['date']}.json").write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
    return snap


def snapshots() -> list[Path]:
    return sorted(_SNAP_DIR.glob("*.json")) if _SNAP_DIR.exists() else []


def _load_snapshot(path: Optional[Path]) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------------------
# 2. KPIs (deterministic)
# ---------------------------------------------------------------------------

def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _kpis_for(snap: dict) -> dict[str, dict]:
    k: dict[str, dict] = {}
    yt = snap.get("youtube") or {}
    if yt:
        t = yt.get("totals") or {}
        views = _num(t.get("views"))
        eng = _num(t.get("likes")) + _num(t.get("comments")) + _num(t.get("shares"))
        k["youtube"] = {
            "subscribers": _num(yt.get("channel", {}).get("subscriberCount")),
            "views": views,
            "watch_hours": round(_num(t.get("estimatedMinutesWatched")) / 60, 1),
            "avg_view_pct": round(_num(t.get("averageViewPercentage")), 1),
            "avg_view_s": round(_num(t.get("averageViewDuration")), 1),
            "net_subs": _num(t.get("subscribersGained")) - _num(t.get("subscribersLost")),
            "engagement_rate": round(100 * eng / views, 2) if views else 0.0,
        }
    for key in FB_PAGES:
        fb = snap.get("facebook_" + (key or "main")) or {}
        if not fb:
            continue
        ins = fb.get("insights") or {}
        reels = fb.get("reels") or []
        plays = sum(_num(r.get("blue_reels_play_count") or r.get("fb_reels_total_plays")) for r in reels)
        reach = _num((ins.get("page_impressions_unique") or {}).get("total"))
        eng = _num((ins.get("page_post_engagements") or {}).get("total"))
        k["facebook_" + (key or "main")] = {
            "followers": _num((fb.get("page") or {}).get("followers_count") or (fb.get("page") or {}).get("fan_count")),
            "reach": reach,
            "engagements": eng,
            "reel_plays": plays,
            "new_follows": _num((ins.get("page_daily_follows_unique") or ins.get("page_follows") or {}).get("total")),
            "engagement_rate": round(100 * eng / reach, 2) if reach else 0.0,
        }
    return k


def kpis() -> dict[str, Any]:
    """Latest KPIs per platform with change vs the previous snapshot."""
    snaps = snapshots()
    cur = _kpis_for(_load_snapshot(snaps[-1] if snaps else None))
    prev = _kpis_for(_load_snapshot(snaps[-2] if len(snaps) > 1 else None))
    out = {}
    for platform, values in cur.items():
        before = prev.get(platform, {})
        out[platform] = {name: {"value": v, "change": (round(v - before[name], 2) if name in before else None)}
                         for name, v in values.items()}
    return out


def history(metric_platform: str = "youtube", days: int = 60) -> list[dict]:
    """Daily views/subs (YouTube) from the latest snapshot for the charts."""
    snap = _load_snapshot(snapshots()[-1] if snapshots() else None)
    if metric_platform == "youtube":
        return [{"day": r.get("day"), "views": r.get("views", 0), "subs": r.get("subscribersGained", 0),
                 "minutes": r.get("estimatedMinutesWatched", 0)} for r in (snap.get("youtube") or {}).get("daily", [])][-days:]
    fb = snap.get(metric_platform) or {}
    reach = ((fb.get("insights") or {}).get("page_impressions_unique") or {}).get("daily") or []
    start = date.today() - timedelta(days=len(reach))
    return [{"day": (start + timedelta(days=i)).isoformat(), "reach": v} for i, v in enumerate(reach)]


# ---------------------------------------------------------------------------
# Strategy (read by the video generators)
# ---------------------------------------------------------------------------

def strategy() -> dict:
    try:
        return json.loads(_STRATEGY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def content_rules_text(kind: str) -> str:
    """The learned rules for one kind of video, as one prompt line (or '')."""
    rules = (strategy().get("content_rules") or {}).get(kind) or []
    return " ".join(f"- {r}" for r in rules[:6] if isinstance(r, str))[:900]


def preferred_story_themes(themes: list[str]) -> list[str]:
    """Story themes reordered by the strategy's priority keywords (best first)."""
    prio = [p.lower() for p in strategy().get("story_theme_priority") or [] if isinstance(p, str)]
    if not prio:
        return themes

    def rank(theme: str) -> int:
        t = theme.lower()
        return next((i for i, p in enumerate(prio) if p in t), len(prio))

    best = sorted(themes, key=rank)
    # Keep variety: the best theme twice, then the others.
    return [best[0]] + best


def _save_strategy(data: dict) -> dict:
    data = dict(data)
    data["generated_at"] = datetime.now().isoformat(timespec="seconds")
    old = strategy()
    if old:
        hist_dir = _DIR / "strategy_history"
        hist_dir.mkdir(parents=True, exist_ok=True)
        (hist_dir / f"{old.get('generated_at', 'old').replace(':', '')}.json").write_text(
            json.dumps(old, indent=2, ensure_ascii=False), encoding="utf-8")
    _DIR.mkdir(parents=True, exist_ok=True)
    _STRATEGY_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


_STRATEGY_SCHEMA = """{
  "summary": "3-4 plain sentences for Boss: how the channel and Pages are doing and the one thing to do next",
  "health": {"youtube": 0-100, "facebook_main": 0-100, "facebook_storyvault": 0-100},
  "insights": [{"platform": "youtube|facebook_main|facebook_storyvault|all", "title": "...", "detail": "what the numbers show, with the numbers", "impact": "high|medium|low"}],
  "actions": [{"platform": "...", "title": "...", "why": "...", "how": "exact steps or exact text to use", "owner": "veronica|you", "effort": "5 min|30 min|ongoing"}],
  "content_rules": {"hackerrank": ["short imperative rules for the next HackerRank Shorts"], "story": ["rules for Story Vault Reels"], "topic": ["rules for topic videos"]},
  "story_theme_priority": ["keywords of story themes, best first, e.g. 'folklore', 'unsolved', 'history', 'emotional', 'world'"],
  "title_formula": {"youtube": "...", "facebook": "..."},
  "best_post_hours_ist": [hours 0-23],
  "experiments": [{"hypothesis": "...", "change": "...", "metric": "...", "check_after_days": 7}]
}"""


# ---------------------------------------------------------------------------
# 3. The deep agent
# ---------------------------------------------------------------------------

_AGENTS_MD = """# Growth agent memory

Channel: YouTube "A CS Tech" style coding Shorts (HackerRank Python solutions, Hindi narration).
Facebook Pages: "A CS Tech" (same coding Shorts as Reels) and "The Story Vault" (Hindi mystery/folklore story Reels).
Audience: Indian students, freshers and general Indian viewers. All videos are narrated in Hindi by a happy,
warm female voice; YouTube shows auto-translated English captions.

## Rules for myself
- Base every conclusion on numbers in the snapshot; say when data is too thin (fewer than ~5 videos).
- Change one or two things at a time and record them as experiments, then judge them next time.
- Profile edits on YouTube/Facebook are for Boss (owner "you"); content rules are for Veronica.

## Lessons learned
(append dated bullet points below)
"""


def ensure_memory() -> None:
    (MEM_ROOT / "platforms").mkdir(parents=True, exist_ok=True)
    if not (MEM_ROOT / "AGENTS.md").exists():
        (MEM_ROOT / "AGENTS.md").write_text(_AGENTS_MD, encoding="utf-8")
    if not (MEM_ROOT / "experiments.md").exists():
        (MEM_ROOT / "experiments.md").write_text("# Experiments log\n\n", encoding="utf-8")


def _content_log() -> list[dict]:
    """What was posted recently, with titles, from all pipelines."""
    items: list[dict] = []
    try:
        st = json.loads((_PROJECT_DIR / "data" / "shorts" / "state.json").read_text(encoding="utf-8"))
        for r in st.get("runs", [])[-20:]:
            if r.get("status") == "uploaded":
                items.append({"type": "hackerrank", "date": r.get("date"), "title": r.get("name"),
                              "youtube": r.get("youtube_url"), "facebook": r.get("facebook_url")})
    except (OSError, ValueError):
        pass
    try:
        from veronica.content.story_vault_service import stories

        for s in stories()[-20:]:
            items.append({"type": "story", "date": (s.get("posted_at") or s.get("created", ""))[:10],
                          "title": s.get("title"), "theme": s.get("theme"), "status": s.get("status"),
                          "facebook": s.get("facebook_url")})
    except Exception:
        pass
    return items


def _compact_snapshot(snap: dict) -> dict:
    """The snapshot without bulky daily arrays (keeps the prompt small and fast)."""
    s = json.loads(json.dumps(snap))
    yt = s.get("youtube") or {}
    if yt.get("daily"):
        yt["daily"] = yt["daily"][-14:]
    for key in list(s):
        if key.startswith("facebook_"):
            for m in (s[key].get("insights") or {}).values():
                if isinstance(m, dict) and m.get("daily"):
                    m["daily"] = m["daily"][-14:]
    return s


@tool
def get_metrics() -> str:
    """Latest analytics snapshot for YouTube and both Facebook Pages (JSON), plus KPIs with change vs the previous snapshot."""
    snap = _load_snapshot(snapshots()[-1] if snapshots() else None)
    return json.dumps({"kpis": kpis(), "snapshot": _compact_snapshot(snap)}, ensure_ascii=False)[:30000]


@tool
def get_posted_content() -> str:
    """The videos Veronica posted recently (type, date, title, theme, links)."""
    return json.dumps(_content_log(), ensure_ascii=False)[:8000]


@tool
def get_previous_strategy() -> str:
    """The strategy saved last time (rules, experiments) so you can judge whether it worked."""
    return json.dumps(strategy(), ensure_ascii=False)[:8000] or "{}"


@tool
def save_strategy(strategy_json: str) -> str:
    """Save the new strategy. strategy_json must be ONE JSON object in the required schema. Call exactly once, at the end."""
    try:
        data = json.loads(re.search(r"\{.*\}", strategy_json, re.S).group(0))
    except Exception as exc:
        return f"ERROR: not valid JSON ({exc}). Fix it and call save_strategy again."
    missing = [k for k in ("summary", "insights", "actions", "content_rules") if k not in data]
    if missing:
        return f"ERROR: missing keys {missing}. Call save_strategy again with them."
    _save_strategy(data)
    return "Saved."


_SYSTEM_PROMPT = f"""You are Veronica's growth strategist for Boss's YouTube channel and two Facebook Pages.
Your memory files are under /memories/ (AGENTS.md, experiments.md, platforms/youtube.md, platforms/facebook.md);
read them first, they hold what you learned on earlier days.

Every run:
1. Call get_metrics, get_posted_content and get_previous_strategy.
2. Judge last time's experiments against the new numbers (did retention / engagement / followers move?).
3. Find what drives growth: which titles, topics, story themes, lengths and hooks got more views, retention,
   comments, shares and follows; where traffic comes from; who the audience is.
4. Update memory: append dated lessons to /memories/AGENTS.md ("## Lessons learned"), and the experiment
   outcomes + new experiments to /memories/experiments.md. Keep entries short and factual.
5. Call save_strategy once with JSON in exactly this schema:
{_STRATEGY_SCHEMA}

Rules: Indian audience, Hindi narration with a happy female voice is fixed (do not suggest changing it). Concrete,
specific and short: exact title patterns, exact hook lines, exact hashtags, exact profile text. If the data is
thin or an API failed, say so in the summary and give best-practice actions for small Indian Shorts/Reels
channels. Then end with a two-line summary."""


def _get_agent():
    global _agent
    with _agent_lock:
        if _agent is not None:
            return _agent
        from deepagents import create_deep_agent
        from deepagents.backends import CompositeBackend, FilesystemBackend, StateBackend
        from langchain.agents.middleware import ModelCallLimitMiddleware, ModelFallbackMiddleware
        from langgraph.checkpoint.memory import InMemorySaver

        from veronica.jobs.job_deep_agent import _build_models

        models = _build_models()
        if not models:
            raise RuntimeError("No LLM provider for the growth agent (NVIDIA_API_KEY or GEMINI_API_KEY).")
        ensure_memory()
        middleware = [ModelCallLimitMiddleware(run_limit=_AGENT_CALL_LIMIT, exit_behavior="end")]
        if len(models) > 1:
            middleware.insert(0, ModelFallbackMiddleware(models[1], *models[2:]))
        _agent = create_deep_agent(
            model=models[0],
            tools=[get_metrics, get_posted_content, get_previous_strategy, save_strategy],
            system_prompt=_SYSTEM_PROMPT,
            backend=CompositeBackend(default=StateBackend(),
                                     routes={"/memories/": FilesystemBackend(root_dir=MEM_ROOT, virtual_mode=True)}),
            memory=["/memories/AGENTS.md"],
            middleware=middleware,
            checkpointer=InMemorySaver(),
            name="growth-agent",
        )
        return _agent


def _quick_strategy() -> dict:
    """One LLM call, same schema: used when the deep agent can't run."""
    from veronica.core.llm_router import fast_chat

    raw = fast_chat(
        "Analyze these analytics and recent posts and return ONLY one JSON object in this schema:\n"
        f"{_STRATEGY_SCHEMA}\n\nMEMORY:\n{(MEM_ROOT / 'AGENTS.md').read_text(encoding='utf-8')[-3000:]}\n\n"
        f"METRICS:\n{get_metrics.invoke({})[:14000]}\n\nPOSTED:\n{get_posted_content.invoke({})[:3000]}\n\n"
        f"PREVIOUS STRATEGY:\n{get_previous_strategy.invoke({})[:3000]}",
        task_type="reasoning", system_prompt="You are a YouTube/Facebook growth strategist for Indian creators. "
                                             "Indian audience, Hindi narration with a happy female voice is fixed.",
        temperature=0.3, max_tokens=4000,
    )
    data = json.loads(re.search(r"\{.*\}", raw or "", re.S).group(0))
    data["engine"] = "quick"
    saved = _save_strategy(data)
    with open(MEM_ROOT / "AGENTS.md", "a", encoding="utf-8") as f:
        f.write(f"- {date.today()}: {str(data.get('summary', ''))[:300]}\n")
    return saved


def analyze(collect_first: bool = True) -> dict[str, Any]:
    """Collect metrics, run the deep agent, return the saved strategy."""
    global _status
    if not _run_lock.acquire(blocking=False):
        return {"status": "busy", "summary": "The growth analysis is already running."}
    try:
        ensure_memory()
        _status = {"state": "collecting", "since": datetime.now().isoformat(timespec="seconds")}
        snap = collect() if collect_first else {}
        _status = {"state": "thinking", "since": datetime.now().isoformat(timespec="seconds"),
                   "errors": snap.get("errors")}
        before = strategy().get("generated_at")
        engine = "deep_agent"
        try:
            _get_agent().invoke(
                {"messages": [{"role": "user", "content": f"Today is {date.today()}. Run today's growth review."}]},
                config={"configurable": {"thread_id": f"growth-{uuid.uuid4().hex[:8]}"}, "recursion_limit": 120},
            )
            if strategy().get("generated_at") == before:
                raise RuntimeError("the agent ended without saving a strategy")
        except Exception as exc:
            logger.warning("Growth deep agent failed (%s); using the quick analysis", exc)
            engine = "quick"
            _quick_strategy()
        result = strategy()
        result["engine"] = engine
        result["data_errors"] = snap.get("errors") or {}
        _STRATEGY_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        _status = {"state": "done", "at": datetime.now().isoformat(timespec="seconds"), "engine": engine}
        return {"status": "done", "engine": engine, "summary": result.get("summary", "")}
    except Exception as exc:
        logger.exception("Growth analysis failed")
        _status = {"state": "failed", "error": str(exc)[:300]}
        return {"status": "failed", "error": str(exc)[:300]}
    finally:
        _run_lock.release()


def analyzed_today() -> bool:
    return (strategy().get("generated_at") or "").startswith(date.today().isoformat())


def status() -> dict:
    return dict(_status)


def memory_text() -> str:
    ensure_memory()
    return (MEM_ROOT / "AGENTS.md").read_text(encoding="utf-8")
