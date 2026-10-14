"""
Content Autopilot: what Veronica does with the channels every time she starts
(and re-checks every hour while running). Each step is idempotent per day.

  1. hackerrank_post   today's HackerRank Short -> YouTube + "A CS Tech" Facebook
                       Page (shorts_service.run_daily_short_pipeline; the video
                       was assigned to NotebookLM on the previous run)
  2. story_post        download the finished story video -> "The Story Vault"
                       Facebook Page (story_vault_service.post_ready_story)
  3. hackerrank_queue  assign the next HackerRank problem to NotebookLM
  4. story_queue       research a new story and assign it to NotebookLM
  5. growth            analyze YouTube + both Pages, update the strategy the
                       generators follow (growth_agent.analyze), once a day

The UI (/autopilot) reads and drives it through a small local API on
127.0.0.1:8771 (proxied by the Vite dev server as /ap-api).
Config: data/autopilot/config.json, state: data/autopilot/state.json.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from veronica.core.paths import PROJECT_ROOT
from typing import Any, Callable

from veronica.content import shorts_service as ss

logger = logging.getLogger(__name__)

_PROJECT_DIR = PROJECT_ROOT
_DIR = _PROJECT_DIR / "data" / "autopilot"
_CONFIG_PATH = _DIR / "config.json"
_STATE_PATH = _DIR / "state.json"
API_PORT = 8771
_STARTUP_DELAY_S = 60

STEPS: list[dict[str, str]] = [
    {"id": "hackerrank_post", "title": "Post HackerRank Short",
     "what": "Downloads yesterday's NotebookLM video and posts it on YouTube and the A CS Tech Facebook Page."},
    {"id": "story_post", "title": "Post Story Vault Reel",
     "what": "Downloads the finished story video and posts it as a Reel on The Story Vault."},
    {"id": "hackerrank_queue", "title": "Queue next HackerRank problem",
     "what": "Solves and tests the next problem, then assigns its Hindi video to NotebookLM."},
    {"id": "story_queue", "title": "Research next story",
     "what": "Researches a fresh Indian mystery/folklore story, writes the Hindi script, assigns it to NotebookLM."},
    {"id": "growth", "title": "Analyze & improve",
     "what": "Reads YouTube + Facebook analytics; the deep agent updates the rules every new video follows."},
]
_DEFAULT_CONFIG = {"enabled": True, "interval_min": 60, "steps": {s["id"]: True for s in STEPS}}

_lock = threading.Lock()
_cycle_lock = threading.Lock()
_started = False


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _read(path: Path, default: dict) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return json.loads(json.dumps(default))


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def config() -> dict:
    cfg = _read(_CONFIG_PATH, _DEFAULT_CONFIG)
    cfg.setdefault("steps", {})
    for s in STEPS:
        cfg["steps"].setdefault(s["id"], True)
    return cfg


def set_config(enabled: bool | None = None, steps: dict | None = None) -> dict:
    with _lock:
        cfg = config()
        if enabled is not None:
            cfg["enabled"] = bool(enabled)
        for k, v in (steps or {}).items():
            if k in cfg["steps"]:
                cfg["steps"][k] = bool(v)
        _write(_CONFIG_PATH, cfg)
        return cfg


def state() -> dict:
    st = _read(_STATE_PATH, {"steps": {}, "cycle": {}})
    st.setdefault("steps", {})
    st.setdefault("cycle", {})
    return st


def _set_step(step_id: str, **fields) -> None:
    with _lock:
        st = state()
        cur = st["steps"].setdefault(step_id, {})
        cur.update(fields)
        _write(_STATE_PATH, st)
    _emit_step(step_id, fields)


def _set_cycle(**fields) -> None:
    with _lock:
        st = state()
        st["cycle"].update(fields)
        _write(_STATE_PATH, st)


def _emit_step(step_id: str, fields: dict) -> None:
    try:
        from veronica.core.veronica_ui_bridge import emit

        title = next((s["title"] for s in STEPS if s["id"] == step_id), step_id)
        status = fields.get("status", "")
        tone = {"done": "success", "failed": "error", "needs_user": "error"}.get(status, "agent")
        emit({"type": "log", "label": f"Autopilot · {title}: {fields.get('summary') or status}", "tone": tone})
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

def _today() -> str:
    return date.today().isoformat()


def _hackerrank_post() -> dict:
    run = ss._today_run(ss._state())
    if run and run.get("status") == "uploaded" and not ss._has_unverified_uploads(ss._state()):
        return {"status": "done", "summary": f"Posted today: {run.get('youtube_url')}",
                "youtube_url": run.get("youtube_url"), "facebook_url": run.get("facebook_url")}
    result = ss.run_daily_short_pipeline()
    ss._notify(result)
    status = {"uploaded": "done", "already_posted_today": "done", "waiting_video": "waiting"}.get(
        result.get("status"), result.get("status") or "failed")
    return {"status": status, "summary": result.get("summary") or result.get("error") or result.get("status"),
            "youtube_url": result.get("youtube_url"), "facebook_url": result.get("facebook_url")}


def _story_post() -> dict:
    from veronica.content import story_vault_service as sv

    if sv.posted_today():
        return {"status": "done", "summary": "Today's story is already on The Story Vault."}
    r = sv.post_ready_story()
    status = {"posted": "done", "nothing_ready": "skipped", "waiting_video": "waiting"}.get(r.get("status"),
                                                                                             r.get("status") or "failed")
    return {"status": status, "summary": r.get("summary") or r.get("error"), "facebook_url": r.get("facebook_url")}


def _hackerrank_queue() -> dict:
    r = ss.queue_next_problem()
    status = {"queued": "done", "already_queued": "done"}.get(r.get("status"), r.get("status") or "failed")
    return {"status": status, "summary": r.get("summary") or r.get("error")}


def _story_queue() -> dict:
    from veronica.content import story_vault_service as sv

    r = sv.research_and_queue_story()
    status = {"queued": "done", "already_queued": "done"}.get(r.get("status"), r.get("status") or "failed")
    return {"status": status, "summary": r.get("summary") or r.get("error")}


def _growth() -> dict:
    from veronica.content import growth_agent as ga

    if ga.analyzed_today():
        return {"status": "done", "summary": "Already analyzed today."}
    r = ga.analyze()
    return {"status": "done" if r.get("status") == "done" else r.get("status", "failed"),
            "summary": r.get("summary") or r.get("error")}


_RUNNERS: dict[str, Callable[[], dict]] = {
    "hackerrank_post": _hackerrank_post, "story_post": _story_post, "hackerrank_queue": _hackerrank_queue,
    "story_queue": _story_queue, "growth": _growth,
}


def _done_today(step_id: str) -> bool:
    s = state()["steps"].get(step_id) or {}
    return s.get("status") in ("done", "skipped") and (s.get("finished_at") or "").startswith(_today())


def run_step(step_id: str, force: bool = False) -> dict:
    if step_id not in _RUNNERS:
        return {"status": "failed", "summary": f"Unknown step {step_id}"}
    if not force and _done_today(step_id):
        return state()["steps"][step_id]
    _set_step(step_id, status="running", summary="", started_at=datetime.now().isoformat(timespec="seconds"))
    t0 = time.time()
    try:
        result = _RUNNERS[step_id]()
    except Exception as exc:
        logger.exception("Autopilot step %s failed", step_id)
        result = {"status": "failed", "summary": str(exc)[:400]}
    result = {k: v for k, v in result.items() if v is not None}
    result.update(finished_at=datetime.now().isoformat(timespec="seconds"), seconds=round(time.time() - t0))
    _set_step(step_id, **result)
    return result


def run_cycle(only: str | None = None, force: bool = False) -> dict:
    """The whole chain (or one step), in order. One cycle at a time."""
    if not _cycle_lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        cfg = config()
        _set_cycle(running=True, started_at=datetime.now().isoformat(timespec="seconds"))
        results = {}
        for s in STEPS:
            sid = s["id"]
            if only and sid != only:
                continue
            if not only and not cfg["steps"].get(sid, True):
                continue
            if ss._shutdown.is_set():
                break
            results[sid] = run_step(sid, force=force or bool(only))
        nxt = datetime.now() + timedelta(minutes=int(cfg.get("interval_min", 60)))
        _set_cycle(running=False, finished_at=datetime.now().isoformat(timespec="seconds"),
                   next_at=nxt.isoformat(timespec="seconds"))
        return {"status": "done", "results": results}
    finally:
        _cycle_lock.release()


def run_in_background(only: str | None = None, force: bool = False) -> dict:
    if _cycle_lock.locked():
        return {"status": "busy", "summary": "Autopilot is already running."}
    threading.Thread(target=run_cycle, kwargs={"only": only, "force": force}, name="autopilot-run",
                     daemon=True).start()
    return {"status": "started"}


def _loop() -> None:
    time.sleep(_STARTUP_DELAY_S)
    while not ss._shutdown.is_set():
        try:
            if config().get("enabled", True):
                run_cycle()
        except Exception:
            logger.exception("Autopilot cycle error")
        wait = max(5, int(config().get("interval_min", 60))) * 60
        # Wake earlier if a NotebookLM video is due before the next hourly check.
        try:
            wait = min(wait, ss._next_check_s(ss._state()))
        except Exception:
            pass
        _set_cycle(next_at=(datetime.now() + timedelta(seconds=wait)).isoformat(timespec="seconds"))
        deadline = time.time() + wait
        while time.time() < deadline and not ss._shutdown.is_set():
            time.sleep(15)


# ---------------------------------------------------------------------------
# Dashboard data
# ---------------------------------------------------------------------------

def dashboard() -> dict[str, Any]:
    from veronica.content import growth_agent as ga
    from veronica.content import story_vault_service as sv

    sst = ss._state()
    runs = [{k: r.get(k) for k in ("date", "name", "status", "step", "youtube_url", "facebook_url", "error")}
            for r in sst.get("runs", [])[-8:]]
    pending = ss._unfinished_slug(sst)
    prog = ss._progress(pending) if pending else {}
    ready = ss._ready_after(prog) if prog else None
    try:
        from veronica.integrations.youtube_api import is_authorized

        yt_ok = is_authorized()
    except Exception:
        yt_ok = False
    cfg = config()
    st = state()
    return {
        "now": datetime.now().isoformat(timespec="seconds"),
        "config": cfg,
        "steps": [{**s, "enabled": cfg["steps"].get(s["id"], True), **(st["steps"].get(s["id"]) or {})}
                  for s in STEPS],
        "cycle": {**st["cycle"], "running": _cycle_lock.locked()},
        "browser_step": ss._current_step,
        "language": ss.VIDEO_LANGUAGE,
        "voice": ss.NARRATOR_VOICE,
        "hackerrank": {"posted": len(sst.get("used", [])), "runs": list(reversed(runs)),
                       "queued": {"slug": pending, "notebook_url": prog.get("notebook_url"),
                                  "ready_after": ready.isoformat() if ready else None} if pending else None},
        "stories": list(reversed(sv.stories()[-12:])),
        "growth": {"status": ga.status(), "kpis": ga.kpis(), "strategy": ga.strategy(),
                   "youtube_daily": ga.history("youtube"), "storyvault_daily": ga.history("facebook_storyvault"),
                   "main_daily": ga.history("facebook_main"), "snapshots": len(ga.snapshots())},
        "connections": {"youtube_api": yt_ok},
    }


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, code: int, body: Any) -> None:
        data = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin", "")
        return not origin or origin.startswith(("http://localhost", "http://127.0.0.1"))

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return {}

    def do_GET(self):
        if not self._origin_ok():
            return self._send(403, {"error": "forbidden"})
        if self.path.startswith("/api/state"):
            try:
                return self._send(200, dashboard())
            except Exception as exc:
                logger.exception("Autopilot dashboard failed")
                return self._send(500, {"error": str(exc)})
        if self.path.startswith("/api/memory"):
            from veronica.content import growth_agent as ga

            return self._send(200, {"memory": ga.memory_text()})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._origin_ok():
            return self._send(403, {"error": "forbidden"})
        body = self._body()
        if self.path.startswith("/api/run"):
            step = body.get("step") or None
            if step and step not in _RUNNERS:
                return self._send(400, {"error": "unknown step"})
            return self._send(200, run_in_background(step, force=bool(body.get("force"))))
        if self.path.startswith("/api/config"):
            return self._send(200, set_config(body.get("enabled"), body.get("steps")))
        self._send(404, {"error": "not found"})


def start_api(port: int = API_PORT) -> None:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    except OSError as exc:
        logger.warning("Autopilot API not started on %d: %s", port, exc)
        return
    threading.Thread(target=server.serve_forever, name="autopilot-api", daemon=True).start()
    logger.info("Autopilot API on http://127.0.0.1:%d", port)


def start_content_autopilot() -> None:
    """Called once from main.py at startup."""
    global _started
    if _started:
        return
    _started = True
    ss.start_daily_shorts_scheduler(loop=False)  # dashboard snapshots only; the chain runs the Short
    start_api()
    threading.Thread(target=_loop, name="content-autopilot", daemon=True).start()
    logger.info("Content Autopilot started")


if __name__ == "__main__":  # UI development without the voice assistant
    logging.basicConfig(level=logging.INFO)
    start_api()
    print(f"Autopilot API (read + manual runs) on http://127.0.0.1:{API_PORT}  - Ctrl+C to stop")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
