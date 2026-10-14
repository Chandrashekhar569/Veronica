"""
HTTP API for Interview Studio (see interview_studio.py).

Run standalone:   python -m veronica.interview.interview_api   -> http://127.0.0.1:8770
Or from code:     start_interview_api()            (daemon thread)

Stdlib only. Binds to 127.0.0.1 and only answers CORS for localhost origins,
because the API reads the user's CV and profile.

Routes
  GET    /api/health
  GET    /api/dashboard
  GET    /api/profile
  GET    /api/question-bank
  GET    /api/sessions
  POST   /api/sessions                      {config}
  GET    /api/sessions/<id>
  DELETE /api/sessions/<id>
  POST   /api/sessions/<id>/answer          {answer, duration_s}
  POST   /api/sessions/<id>/skip
  POST   /api/sessions/<id>/hint
  POST   /api/sessions/<id>/end
  POST   /api/sessions/<id>/improve         {turn_index}
  GET    /api/review?due=1
  POST   /api/review/<card>/grade           {quality}
  DELETE /api/review/<card>
"""

from __future__ import annotations

import json
import logging
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from veronica.interview import interview_studio as studio

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8770
_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")
_MAX_BODY = 256 * 1024


class _Handler(BaseHTTPRequestHandler):
    server_version = "InterviewStudio/1.0"

    # -- plumbing ---------------------------------------------------------
    def log_message(self, fmt, *args):  # route through logging instead of stderr
        logger.debug("%s - %s", self.address_string(), fmt % args)

    def _cors(self):
        origin = self.headers.get("Origin", "")
        if _ORIGIN_RE.match(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send(self, status: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > _MAX_BODY:
            raise ValueError("Request body too large")
        if not length:
            return {}
        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        query = parse_qs(url.query)
        try:
            if method != "GET" and self.headers.get("Origin") and \
                    not _ORIGIN_RE.match(self.headers["Origin"]):
                return self._send(403, {"error": "Origin not allowed"})
            result = self._route(method, parts, query)
            if result is None:
                return self._send(404, {"error": "Not found"})
            status, payload = result
            self._send(status, payload)
        except KeyError:
            self._send(404, {"error": "Not found"})
        except (ValueError, json.JSONDecodeError) as exc:
            self._send(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._send(409, {"error": str(exc)})
        except Exception as exc:
            logger.exception("interview api error")
            self._send(500, {"error": f"Internal error: {exc}"})

    # -- routes -----------------------------------------------------------
    def _route(self, method: str, p: list[str], q: dict):
        if len(p) < 2 or p[0] != "api":
            return None
        res = p[1]

        if res == "health" and method == "GET":
            return 200, {"ok": True}
        if res == "dashboard" and method == "GET":
            return 200, studio.dashboard()
        if res == "profile" and method == "GET":
            return 200, {**studio.profile_hint(), "defaults": studio.DEFAULT_CONFIG,
                         "rounds": studio.ROUND_TYPES, "personas": studio.PERSONAS,
                         "levels": studio.LEVELS}
        if res == "question-bank" and method == "GET":
            return 200, {"questions": studio.question_bank()}

        if res == "sessions":
            if len(p) == 2:
                if method == "GET":
                    return 200, {"sessions": [studio.session_summary(s)
                                              for s in studio.list_sessions()]}
                if method == "POST":
                    s = studio.create_session(self._body().get("config") or {})
                    return 201, studio.public_view(s)
                return None
            sid = p[2]
            if len(p) == 3:
                if method == "GET":
                    return 200, studio.public_view(studio.load_session(sid))
                if method == "DELETE":
                    return (200, {"deleted": True}) if studio.delete_session(sid) else None
                return None
            if method != "POST" or len(p) != 4:
                return None
            action, body = p[3], self._body()
            if action == "answer":
                s = studio.submit_answer(sid, str(body.get("answer", "")),
                                         body.get("duration_s"))
                return 200, studio.public_view(s)
            if action == "skip":
                return 200, studio.public_view(studio.skip_question(sid))
            if action == "hint":
                return 200, {"hint": studio.get_hint(sid)}
            if action == "end":
                return 200, studio.public_view(studio.end_session(sid))
            if action == "improve":
                return 200, {"improved_answer": studio.improve_answer(
                    sid, int(body.get("turn_index", -1)))}
            return None

        if res == "review":
            if len(p) == 2 and method == "GET":
                return 200, {"cards": studio.get_deck(due_only=q.get("due", ["0"])[0] == "1")}
            if len(p) == 4 and p[3] == "grade" and method == "POST":
                return 200, studio.grade_card(p[2], int(self._body().get("quality", 3)))
            if len(p) == 3 and method == "DELETE":
                return (200, {"deleted": True}) if studio.delete_card(p[2]) else None
        return None


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind a port that is already
    # in use, so duplicate API instances would silently split the traffic.
    # Claim the port exclusively instead; a second start then fails fast.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def make_server(port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return _Server((host, port), _Handler)


def start_interview_api(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Serve the API on a daemon thread and return the server."""
    server = make_server(port)
    studio.recover_interrupted()  # only after we own the port, so it runs once
    threading.Thread(target=server.serve_forever, daemon=True, name="interview-api").start()
    logger.info("Interview Studio API on http://127.0.0.1:%d", port)
    return server


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Interview Studio API")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        srv = make_server(args.port)
    except OSError:
        print(f"Port {args.port} is busy — Interview Studio API is probably already running.")
        raise SystemExit(0)
    resumed = studio.recover_interrupted()  # only after we own the port, so it runs once
    print(f"Interview Studio API -> http://127.0.0.1:{args.port}  (Ctrl+C to stop)"
          + (f" — resumed {resumed} interrupted session(s)" if resumed else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
