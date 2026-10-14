# Connect this UI to the real Veronica app

This folder is a standalone **TanStack Start (React + Vite)** frontend for the Veronica
assistant. It renders the agent network, live activity timeline, metrics and mode
navigation. It contains **no assistant logic** — it only visualises events that the
Python runtime pushes to it over a WebSocket.

Goal: after this integration, whenever `main.py` actually uses a tool/agent, the UI
lights up the matching node, shows the tool name inside the agent card, appends a
timeline entry and highlights the current mode (Veronica / Teacher / Interviewer).

---

## 1. Where the code lives

```
Veronica/
├── main.py
├── gmail_service.py, web_tools.py, pc_tools.py, ...
└── UI/                 <-- paste the entire contents of this project here
    ├── package.json
    ├── vite.config.ts
    ├── src/
    └── CONNECT.md
```

Run the UI:

```bash
cd Veronica/UI
npm install
npm run dev          # http://localhost:8080
```

Run the backend as usual:

```bash
cd Veronica
uv run python -m veronica
```

The two processes are independent; they talk over a WebSocket.

---

## 2. Point the UI at the backend

Create `Veronica/UI/.env`:

```
VITE_VERONICA_WS=ws://localhost:8765/events
```

Behaviour:

- **No `VITE_VERONICA_WS`** → the UI runs in **DEMO MODE** (`src/lib/agents/demo-source.ts`)
  and cycles scripted commands so the visuals stay alive. The header badge shows `DEMO`.
- **With `VITE_VERONICA_WS`** → the UI runs in **LIVE** mode
  (`src/lib/agents/live-source.ts`). On load it opens the socket and sends one frame:

  ```json
  { "type": "command", "text": "__subscribe__" }
  ```

  Treat that frame as "a client attached — start streaming". From then on the backend
  only pushes events; the UI never sends anything else (the command input box was
  removed on purpose — Veronica is driven by voice/CLI, not by the dashboard).

Restart `npm run dev` after editing `.env`.

---

## 3. Event protocol (backend → UI)

Every WebSocket frame is a single JSON object. The authoritative TypeScript
definition is `AgentEvent` in `src/lib/agents/types.ts`. Unknown frames are ignored,
so it is safe to send more than the UI understands.

| Frame | Purpose |
| --- | --- |
| `{"type":"core","state":"idle\|listening\|thinking\|executing\|complete\|error","phase":"Understanding request"}` | Central core ring + CORE STATUS metric |
| `{"type":"phase","phase":"Agents executing"}` | Progress strip text only |
| `{"type":"agent","id":"mail","status":"queued\|thinking\|active\|waiting\|complete\|error","task":"Scanning inbox","action":"gmail_service","output":"14 threads","error":null}` | Agent node: status colour, light-flow on its connection line, and **`action` is the tool name printed inside the card** |
| `{"type":"log","label":"mail agent activated","tone":"info\|agent\|success\|error"}` | LIVE ACTIVITY timeline row |
| `{"type":"result","result":{"summary":"...","agentsUsed":2,"actions":5,"durationMs":4200}}` | Final response card |
| `{"type":"error","error":{"agent":"mail","message":"Failed to send","reason":"SMTP timeout","detail":"..."}}` | Error card |
| `{"type":"reset"}` | Clear everything back to idle |

Rules that make the animation look right:

1. Send `agent` + `status:"active"` **before** the tool runs, and one `agent` frame with
   a new `action` for **each** tool call (the card shows the latest one).
2. Send `status:"complete"` (or `"error"`) when the tool finishes, otherwise the node
   stays lit forever.
3. Send `core:"complete"` or a `result` frame at the end of each user request, and
   `reset` when a new request starts.

---

## 4. Agent IDs (must match exactly)

Defined in `src/lib/agents/registry.ts`. Use the `id` column in `agent` frames.

| id | UI name | Backend service | mode |
| --- | --- | --- | --- |
| `research` | Knowledge | knowledge_service / vector store | veronica |
| `browser` | Web Search | web_tools | veronica |
| `mail` | Mail | gmail_service | veronica |
| `system` | System Control | pc_tools (files, folders, commands) | veronica |
| `coder` | Coder | code_agent_graph | veronica |
| `office` | Office | office_service (docx/xlsx/pptx) | veronica |
| `weather` | Weather | weather service | veronica |
| `teacher` | Teacher | english/spoken-english service | teacher |
| `interview` | Interviewer | interview_service | interviewer |
| `naukri` | Jobs | naukri_service | veronica |
| `youtube` | YouTube Shorts | shorts_service (daily HackerRank → NotebookLM → Short) | veronica |

`shorts_service` also sends `{"type":"threads","threads":{"shorts":{"status":"running","step":"...","problem":"Loops","url":"...","posted":5}}}`
for the Threads panel, and re-sends it to every client on connect (`add_snapshot` in `veronica_ui_bridge.py`),
because the daily run happens in the background, not in response to a request.

Adding a new agent = add one entry to `AGENTS` in `registry.ts` (id, name, role, tools,
mode). Nothing else needs changing.

---

## 5. Mode highlighting (left menu)

The left menu shows **Veronica / Teacher / Interviewer**. It is derived automatically:

- any busy agent whose `mode` is `interviewer` (i.e. `id: "interview"`) → **Interviewer** highlighted
- else any busy agent with `mode: "teacher"` (i.e. `id: "teacher"`) → **Teacher** highlighted
- otherwise → **Veronica** highlighted

So the backend does **not** send a "mode" event. To highlight Teacher during an English
lesson, simply emit `{"type":"agent","id":"teacher","status":"active","action":"pronunciation"}`
while the lesson runs, and `status:"complete"` when it ends. Same for `interview`.

---

## 6. Minimal Python bridge

Install: `pip install websockets`

```python
# veronica_ui_bridge.py
import asyncio, json, threading, queue
import websockets

_clients = set()
_outbox: "queue.Queue[dict]" = queue.Queue()

def emit(event: dict) -> None:
    """Call this from anywhere in Veronica (sync code is fine)."""
    _outbox.put(event)

async def _handler(ws):
    _clients.add(ws)
    try:
        async for _msg in ws:      # first frame is {"type":"command","text":"__subscribe__"}
            pass
    finally:
        _clients.discard(ws)

async def _pump():
    while True:
        try:
            event = _outbox.get_nowait()
        except queue.Empty:
            await asyncio.sleep(0.05)
            continue
        dead = []
        for ws in list(_clients):
            try:
                await ws.send(json.dumps(event))
            except Exception:
                dead.append(ws)
        for ws in dead:
            _clients.discard(ws)

async def _main():
    async with websockets.serve(_handler, "localhost", 8765):
        await _pump()

def start_ui_bridge():
    threading.Thread(target=lambda: asyncio.run(_main()), daemon=True).start()
```

Wire it into `main.py`:

```python
from veronica_ui_bridge import start_ui_bridge, emit

start_ui_bridge()   # once, at startup

# when a user request begins
emit({"type": "reset"})
emit({"type": "core", "state": "thinking", "phase": "Understanding request"})

# before a tool runs
emit({"type": "agent", "id": "mail", "status": "active", "task": "Checking inbox"})
emit({"type": "log", "label": "mail agent activated", "tone": "agent"})

# per tool call
emit({"type": "agent", "id": "mail", "status": "active", "action": "gmail_service"})

# when it finishes
emit({"type": "agent", "id": "mail", "status": "complete", "output": "14 threads reviewed"})
emit({"type": "core", "state": "complete", "phase": "Done"})
emit({"type": "result", "result": {"summary": reply_text, "agentsUsed": 1, "actions": 3, "durationMs": 4200}})
```

The cleanest integration is a small decorator/wrapper around each existing service call
so every tool automatically emits `active` → `action` → `complete`.

Note: if the WebSocket endpoint path is `/events`, serve it accordingly and keep the
`.env` URL in sync.

---

## 7. Checklist

- [ ] UI copied into `Veronica/UI`, `npm install` succeeds
- [ ] `.env` contains `VITE_VERONICA_WS`
- [ ] Backend bridge running, header badge reads **LIVE** (not DEMO)
- [ ] Triggering a Gmail request lights the Mail node and shows `gmail_service` in the card
- [ ] Starting a mock interview highlights **Interviewer** in the left menu
- [ ] Starting an English lesson highlights **Teacher**
- [ ] Timeline fills with real events; no browser console errors

## 8. Production build

```bash
cd Veronica/UI
npm run build
npm run start        # or serve the build output behind any static host
```
