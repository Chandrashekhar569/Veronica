"""
Veronica UI Bridge — lightweight WebSocket server that streams AgentEvent
frames to the TanStack Start dashboard.

Run via start_ui_bridge() once at startup. Then call emit({...}) from
anywhere in the codebase (sync or async) to push events to all connected
UI clients.

Protocol reference: UI/CONNECT.md §3
"""

import asyncio
import json
import logging
import queue
import threading

import websockets

logger = logging.getLogger(__name__)

_clients: set = set()
_outbox: "queue.Queue[dict]" = queue.Queue()
# Callables returning an AgentEvent describing current state (e.g. "threads").
# Sent to each client as it connects, so a dashboard opened mid-way through a
# long background job still shows it rather than waiting for the next change.
_snapshots: list = []

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def emit(event: dict) -> None:
    """Enqueue an AgentEvent dict for broadcast to all connected UI clients.

    Safe to call from any thread (sync code is fine).
    """
    _outbox.put(event)


def add_snapshot(provider) -> None:
    """Register a zero-arg callable whose AgentEvent (or None) is sent on connect."""
    if provider not in _snapshots:
        _snapshots.append(provider)


def start_ui_bridge(port: int = 8766) -> None:
    """Start the UI event bridge on a daemon thread.

    The server listens on *port* and streams AgentEvent JSON frames to every
    connected WebSocket client.
    """
    threading.Thread(
        target=lambda: asyncio.run(_main(port)),
        daemon=True,
        name="ui-bridge",
    ).start()
    logger.info("UI event bridge starting on port %d", port)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

async def _handler(ws):
    """Handle a single UI client connection."""
    _clients.add(ws)
    remote = ws.remote_address
    logger.info("UI client connected: %s", remote)
    try:
        for provider in list(_snapshots):
            try:
                event = provider()
            except Exception as exc:
                logger.warning("UI snapshot provider failed: %s", exc)
                continue
            if event:
                await ws.send(json.dumps(event))
        async for _msg in ws:
            # The UI sends {"type":"command","text":"__subscribe__"} once on
            # connect. We don't need to act on it — just keep the socket open
            # and let the pump push events.
            pass
    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        _clients.discard(ws)
        logger.info("UI client disconnected: %s", remote)


async def _pump():
    """Drain the outbox queue and fan-out each event to every client."""
    while True:
        try:
            event = _outbox.get_nowait()
        except queue.Empty:
            await asyncio.sleep(0.05)
            continue

        payload = json.dumps(event)
        dead: list = []
        for ws in list(_clients):
            try:
                await ws.send(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            _clients.discard(ws)


async def _main(port: int):
    """Entry-point coroutine: serve WebSocket + run the pump forever."""
    async with websockets.serve(_handler, "localhost", port):
        logger.info("UI event bridge listening on ws://localhost:%d", port)
        await _pump()  # runs forever
