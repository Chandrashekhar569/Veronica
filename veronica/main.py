import asyncio
import io
import json
import logging
import os
import queue
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import websockets
import sounddevice as sd
from google import genai
from google.genai import types

from veronica.core.paths import ENV_FILE
from veronica.core.llm_router import fast_transcribe, fast_chat
from veronica.core.veronica_ui_bridge import start_ui_bridge, emit as ui_emit

from veronica.integrations.gmail_service import (
    execute_gmail_function,
    get_gmail_service,
    get_gmail_tools,
    is_gmail_authenticated,
    is_gmail_configured,
    GMAIL_LANGCHAIN_TOOLS,
)
from veronica.integrations.web_tools import (
    execute_web_function,
    get_web_tools,
    WEB_LANGCHAIN_TOOLS,
)
from veronica.tools.pc_tools import (
    execute_pc_function,
    get_pc_tools,
    PC_LANGCHAIN_TOOLS,
)
from veronica.learning.knowledge_service import (
    execute_knowledge_function,
    get_knowledge_tools,
    KNOWLEDGE_LANGCHAIN_TOOLS,
)
from veronica.learning.english_teacher import (
    execute_english_function,
    get_english_tools,
    ENGLISH_LANGCHAIN_TOOLS,
)
from veronica.learning.teacher_agents import (
    execute_teacher_function,
    get_teacher_tools,
    TEACHER_LANGCHAIN_TOOLS,
    TEACHER_TOOL_AGENTS,
)
from veronica.learning.interview_service import (
    execute_interview_function,
    get_interview_tools,
    INTERVIEW_LANGCHAIN_TOOLS,
)
from veronica.integrations.office_service import (
    execute_office_function,
    get_office_tools,
    OFFICE_LANGCHAIN_TOOLS,
)
from veronica.jobs.naukri_service import (
    execute_naukri_function,
    get_naukri_tools,
    NAUKRI_LANGCHAIN_TOOLS,
)
from veronica.integrations.browser_service import (
    current_browser_state,
    execute_browser_function,
    get_browser_tools,
    BROWSER_LANGCHAIN_TOOLS,
)
from veronica.core.prompt_loader import build_prompt_plan
from veronica.jobs.job_apply_service import (
    execute_job_apply_function,
    get_job_apply_tools,
    JOB_APPLY_LANGCHAIN_TOOLS,
)
from veronica.content.shorts_service import (
    execute_shorts_function,
    get_shorts_tools,
    start_daily_shorts_scheduler,
    SHORTS_LANGCHAIN_TOOLS,
)
from veronica.content.social_post_service import (
    execute_social_function,
    get_social_tools,
    SOCIAL_LANGCHAIN_TOOLS,
)
from veronica.content.content_autopilot import start_content_autopilot
from veronica.content.topic_video_service import (
    execute_topic_function,
    get_topic_tools,
    start_topic_video_worker,
    TOPIC_LANGCHAIN_TOOLS,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# warnings.filterwarnings("ignore", category=UserWarning, module="sounddevice")

def load_env_file(env_path: str | Path = ENV_FILE) -> None:
    """Load simple KEY=VALUE pairs from a local .env file if present."""
    path = Path(env_path)
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key or key in os.environ:
            continue

        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]

        os.environ[key] = value


load_env_file()

ASSISTANT_NAME = "Veronica"
DEFAULT_MODEL = "gemini-3.1-flash-live-preview"
INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2
CHUNK_FRAMES = 1024
MIC_QUEUE_MAXSIZE = 32
MAX_MESSAGES = 100
# Every tool call gets its own worker thread. asyncio's default pool is only
# cpu_count+4 threads, and long background jobs (browser tasks, job applications,
# email agent) hold one for minutes, so new requests would queue behind them.
# The work is network / browser / subprocess bound, so threads run in parallel.
TOOL_POOL = ThreadPoolExecutor(max_workers=48, thread_name_prefix="veronica-tool")
INACTIVITY_TIMEOUT = 30  # Seconds of silence before Veronica sleeps
# The system instruction lives in system_prompt.yaml and is assembled per session by
# prompt_loader.build_prompt_plan (see build_live_config).


def get_model_name() -> str:
    configured_model = os.getenv("GEMINI_MODEL", "").strip()
    if configured_model and "live" in configured_model.lower():
        return configured_model
    return DEFAULT_MODEL


def get_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Missing API key. Set GEMINI_API_KEY or GOOGLE_API_KEY before running."
        )
    return api_key


def _merge_tool_declarations(enable_gmail: bool = True) -> list[dict] | None:
    """Merge all function declarations into a single tools list."""
    all_declarations = []

    # Web tools are always available (no auth needed)
    for tool_group in get_web_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # PC tools are always available
    for tool_group in get_pc_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))
        
    # Office tools are always available
    for tool_group in get_office_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Knowledge base tools are always available
    for tool_group in get_knowledge_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # English teaching tools are always available
    for tool_group in get_english_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Teacher-mode specialist agents (pronunciation, fluency, roleplay, ...)
    for tool_group in get_teacher_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Interview prep tools are always available
    for tool_group in get_interview_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Naukri auto-apply tools are always available
    for tool_group in get_naukri_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # CV-based job applications: Naukri + company career portals
    for tool_group in get_job_apply_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Daily HackerRank -> NotebookLM -> YouTube Shorts job
    for tool_group in get_shorts_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Post a video to Boss's Facebook Page and/or YouTube (asks before posting)
    for tool_group in get_social_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # NotebookLM teaching video on any topic (AI, Python, SQL, Pandas, Power BI...)
    for tool_group in get_topic_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # General Edge browser control (navigate, read, fill forms, apply, upload)
    for tool_group in get_browser_tools():
        all_declarations.extend(tool_group.get("function_declarations", []))

    # Gmail tools only if authenticated
    if enable_gmail:
        for tool_group in get_gmail_tools():
            all_declarations.extend(tool_group.get("function_declarations", []))

    if not all_declarations:
        return None
    return [{"function_declarations": all_declarations}]


def build_live_config(
    enable_gmail: bool = True,
    resume_handle: str | None = None,
    recap: str = "",
) -> types.LiveConnectConfig:
    """Build the live session config with all available tools.

    resume_handle continues the previous server-side session (full memory).
    recap is appended to the system prompt when a fresh session has to start.
    """
    tools = _merge_tool_declarations(enable_gmail=enable_gmail)

    # Prompt = core + the modules for tools that are really loaded (and in the
    # active VERONICA_PROFILE); the profile also trims the tool list.
    declarations = tools[0]["function_declarations"] if tools else []
    plan = build_prompt_plan(d["name"] for d in declarations)
    if plan.allowed_tools is not None:
        declarations = [d for d in declarations if d["name"] in plan.allowed_tools]
        tools = [{"function_declarations": declarations}] if declarations else None
    logger.info(
        "System prompt: profile=%s, modules=%s, %d chars, %d tools",
        plan.profile, ",".join(plan.modules), len(plan.text), len(declarations),
    )

    system_text = plan.text
    if recap:
        system_text += "\n\n" + recap

    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=system_text,
        tools=tools,
        # Without these, every reconnect (15 min limit, GoAway, full context)
        # starts a brand-new model session with no memory of the conversation.
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow(),
        ),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name="Kore",
                )
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=150,
                silence_duration_ms=600,
            ),
        ),
    )


class VoiceActivityDetector:
    def __init__(self, sample_rate: int = 16000, chunk_size: int = 1024) -> None:
        self.sample_rate = sample_rate
        self.chunk_size = chunk_size
        self.ambient_noise = 200.0  # Initial ambient noise level guess
        self.is_speaking = False
        self.silence_chunks = 0
        self.speech_buffer = bytearray()
        # Configurable thresholds
        self.speech_threshold_multiplier = 2.2
        self.min_speech_threshold = 350.0
        self.silence_duration_sec = 0.8
        self.ambient_smoothing = 0.05

    def reset(self) -> None:
        """Reset VAD state but preserve ambient noise calibration."""
        self.is_speaking = False
        self.silence_chunks = 0
        self.speech_buffer = bytearray()

    def process_chunk(self, chunk: bytes) -> bytes | None:
        """
        Process a raw 16-bit PCM chunk.
        Returns a full utterance (bytes) if speech has ended, else None.
        """
        audio_data = np.frombuffer(chunk, dtype=np.int16)
        if len(audio_data) == 0:
            return None

        # Calculate RMS of the chunk
        rms = float(np.sqrt(np.mean(audio_data.astype(np.float32) ** 2)))

        # Determine if this chunk is speech or silence
        # Speech is active if RMS is significantly above ambient noise
        # Or above a hard minimum threshold
        speech_threshold = max(self.ambient_noise * self.speech_threshold_multiplier, self.min_speech_threshold)
        is_speech_chunk = rms > speech_threshold

        if is_speech_chunk:
            if not self.is_speaking:
                self.is_speaking = True
                self.speech_buffer = bytearray()
            self.speech_buffer.extend(chunk)
            self.silence_chunks = 0
        else:
            if self.is_speaking:
                self.speech_buffer.extend(chunk)
                self.silence_chunks += 1

                # Silence limit based on configured duration
                silence_limit = int(self.silence_duration_sec * (self.sample_rate / self.chunk_size))
                if self.silence_chunks >= silence_limit:
                    self.is_speaking = False
                    utterance = bytes(self.speech_buffer)
                    self.speech_buffer = bytearray()
                    return utterance
            else:
                # Update ambient noise level slowly
                self.ambient_noise = self.ambient_noise * (1 - self.ambient_smoothing) + rms * self.ambient_smoothing

        return None


def pcm_to_wav(pcm_data: bytes, sample_rate: int = 16000, channels: int = 1, sample_width: int = 2) -> bytes:
    wav_io = io.BytesIO()
    with wave.open(wav_io, 'wb') as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_data)
    return wav_io.getvalue()


def contains_wake_word(text: str) -> bool:
    if not text:
        return False
    # Clean the text and search for veronica
    text_clean = text.lower().replace(".", "").replace(",", "").replace("!", "").strip()
    words = text_clean.split()
    wake_words = {"veronica", "varonica", "weronica", "veronika", "ronica", "ronika", "wironica", "veronic", "veronicas"}
    for w in words:
        if w in wake_words:
            return True
    return False


@dataclass
class ConversationMessage:
    role: str
    text: str


class ConversationState:
    def __init__(self, model: str, on_update=None) -> None:
        self._lock = threading.Lock()
        self._model = model
        self._assistant_name = ASSISTANT_NAME
        self._status = "idle"
        self._error = ""
        self._messages: list[ConversationMessage] = []
        self._interruptions = 0
        self._is_active = False
        self._pending_bg_tasks = 0  # Prevents auto-sleep while tools run
        self.last_activity_time = time.time()
        self.on_update = on_update
        # Latest Live API resumption handle; lets a reconnect keep model memory.
        self.resume_handle: str | None = None
        # Background-tool results that finished while the session was reconnecting.
        self._pending_notifications: list[str] = []

    def queue_notification(self, text: str) -> None:
        with self._lock:
            self._pending_notifications.append(text)

    def pop_notifications(self) -> list[str]:
        with self._lock:
            pending, self._pending_notifications = self._pending_notifications, []
        return pending

    def recap(self, limit: int = 40) -> str:
        """Recent conversation + browser state, for seeding a fresh session."""
        with self._lock:
            recent = [m for m in self._messages if m.role in ("user", "assistant", "system")]
        recent = recent[-limit:]
        lines = [f"{m.role}: {m.text[:400]}" for m in recent]
        browser = current_browser_state()
        if not lines and not browser:
            return ""
        parts = [
            "## Context carried over from before the reconnect",
            "The live connection was restarted. Continue the same conversation "
            "and any unfinished task from where it left off; do not greet again.",
        ]
        if lines:
            parts.append("Recent conversation (oldest first):\n" + "\n".join(lines))
        if browser:
            parts.append("Edge browser is open. Current state: " + json.dumps(browser, ensure_ascii=False)[:1500])
        return "\n\n".join(parts)

    def trigger_broadcast(self) -> None:
        if self.on_update:
            try:
                self.on_update()
            except Exception as e:
                logger.error("Error triggering update callback: %s", e)

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._is_active

    @is_active.setter
    def is_active(self, value: bool) -> None:
        changed = False
        with self._lock:
            if self._is_active != value:
                self._is_active = value
                changed = True
        if changed:
            self.trigger_broadcast()

    def update_activity(self) -> None:
        with self._lock:
            self.last_activity_time = time.time()
        self.trigger_broadcast()

    def set_status(self, status: str) -> None:
        with self._lock:
            self._status = status
        self.trigger_broadcast()

    def set_error(self, error: str) -> None:
        with self._lock:
            self._error = error
            self._status = "error"
        self.trigger_broadcast()

    def add_message(self, role: str, text: str) -> None:
        if not text:
            return
        with self._lock:
            self._messages.append(ConversationMessage(role=role, text=text))
            if len(self._messages) > MAX_MESSAGES:
                self._messages = self._messages[-MAX_MESSAGES:]
        self.trigger_broadcast()

    def clear_messages(self) -> None:
        with self._lock:
            self._messages.clear()
        self.trigger_broadcast()

    def note_interruption(self) -> None:
        with self._lock:
            self._interruptions += 1
        self.trigger_broadcast()

    def begin_bg_task(self) -> None:
        """Increment pending background task counter (prevents auto-sleep)."""
        with self._lock:
            self._pending_bg_tasks += 1
            self.last_activity_time = time.time()
        self.trigger_broadcast()

    def end_bg_task(self) -> None:
        """Decrement pending background task counter."""
        with self._lock:
            self._pending_bg_tasks = max(0, self._pending_bg_tasks - 1)
            self.last_activity_time = time.time()
        self.trigger_broadcast()

    @property
    def has_pending_tasks(self) -> bool:
        with self._lock:
            return self._pending_bg_tasks > 0

    def snapshot(self) -> dict[str, Any]:
        gmail_cfg = is_gmail_configured()
        gmail_auth = is_gmail_authenticated()
        with self._lock:
            return {
                "assistant_name": self._assistant_name,
                "model": self._model,
                "status": self._status,
                "error": self._error,
                "interruptions": self._interruptions,
                "messages": [asdict(message) for message in self._messages],
                "gmail_configured": gmail_cfg,
                "gmail_authenticated": gmail_auth,
                "is_active": self._is_active,
            }


class AudioPlayer:
    """Continuously plays PCM audio chunks on a background output stream."""

    def __init__(self) -> None:
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._stream: sd.RawOutputStream | None = None

    def start(self) -> None:
        try:
            self._stream = sd.RawOutputStream(
                samplerate=OUTPUT_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_FRAMES,
                callback=self._callback,
            )
            self._stream.start()
        except Exception as exc:
            raise RuntimeError(
                "Could not open the default speaker output device."
            ) from exc

    def enqueue(self, audio_bytes: bytes) -> None:
        if audio_bytes:
            self._queue.put_nowait(audio_bytes)

    def interrupt(self) -> None:
        with self._lock:
            self._buffer.clear()
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break

    def close(self) -> None:
        self.interrupt()
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _callback(self, outdata, frames, time_info, status) -> None:
        needed = frames * CHANNELS * SAMPLE_WIDTH_BYTES
        chunk = bytearray()
        underrun = False

        with self._lock:
            while len(self._buffer) < needed:
                try:
                    self._buffer.extend(self._queue.get_nowait())
                except queue.Empty:
                    break

            if self._buffer:
                take = min(needed, len(self._buffer))
                chunk.extend(self._buffer[:take])
                del self._buffer[:take]
            else:
                underrun = True

        if len(chunk) < needed:
            chunk.extend(b"\x00" * (needed - len(chunk)))
            underrun = True

        if underrun:
            logger.debug("AudioPlayer underrun: needed %d bytes, had %d", needed, len(chunk))

        outdata[:] = bytes(chunk)


class MicrophoneStreamer:
    """Captures PCM microphone chunks and forwards them into an asyncio queue."""

    def __init__(
        self, loop: asyncio.AbstractEventLoop, audio_queue: asyncio.Queue[bytes]
    ) -> None:
        self._loop = loop
        self._audio_queue = audio_queue
        self._stream: sd.RawInputStream | None = None

    def start(self) -> None:
        try:
            self._stream = sd.RawInputStream(
                samplerate=INPUT_SAMPLE_RATE,
                channels=CHANNELS,
                dtype="int16",
                blocksize=CHUNK_FRAMES,
                callback=self._callback,
            )
            self._stream.start()
        except Exception as exc:
            raise RuntimeError(
                "Could not open the default microphone input device."
            ) from exc

    def close(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def _callback(self, indata, frames, time_info, status) -> None:
        chunk = bytes(indata)
        self._loop.call_soon_threadsafe(self._push_chunk, chunk)

    def _push_chunk(self, chunk: bytes) -> None:
        if not chunk:
            return

        if self._audio_queue.full():
            try:
                self._audio_queue.get_nowait()
                logger.debug("Microphone queue full, dropped oldest chunk")
            except asyncio.QueueEmpty:
                pass

        self._audio_queue.put_nowait(chunk)


class TranscriptCollector:
    """Captures final transcript lines and stores them in shared state.

    Handles overlapping speech by tracking partial transcripts separately
    and only committing when a segment is marked as finished.
    """

    def __init__(self, state: ConversationState) -> None:
        self._state = state
        self._last_user_final = ""
        self._last_model_final = ""
        self._user_partial = ""
        self._model_partial = ""

    def add_user(self, transcription: types.Transcription) -> None:
        self._last_user_final = self._add_if_finished(
            role="user",
            transcription=transcription,
            previous=self._last_user_final,
        )

    def add_model(self, transcription: types.Transcription) -> None:
        self._last_model_final = self._add_if_finished(
            role="assistant",
            transcription=transcription,
            previous=self._last_model_final,
        )

    def _add_if_finished(
        self, role: str, transcription: types.Transcription, previous: str
    ) -> str:
        text = (transcription.text or "").strip()
        if not text:
            return previous

        # Only commit when the transcription is marked as finished
        # and the text is different from what we already committed
        if transcription.finished and text != previous:
            self._state.add_message(role=role, text=text)
            return text
        return previous


class LiveVoiceAssistant:
    """Reusable background voice session for CLI and Streamlit."""

    def __init__(self, model: str | None = None) -> None:
        self.model = model or get_model_name()
        self.state = ConversationState(model=self.model)
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None

    def start(self) -> None:
        if self.is_running():
            return

        self.state.set_status("starting")
        self._thread = threading.Thread(target=self._run_in_thread, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        if self._loop is not None and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)

        if self._thread is not None:
            self._thread.join(timeout=timeout)

        if self.state.snapshot()["status"] != "error":
            self.state.set_status("stopped")

    def clear_messages(self) -> None:
        self.state.clear_messages()

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def snapshot(self) -> dict[str, Any]:
        return self.state.snapshot()

    def _run_in_thread(self) -> None:
        try:
            asyncio.run(self._run_session())
        except Exception as exc:
            self.state.set_error(str(exc))
        finally:
            self._loop = None
            self._stop_event = None

    async def _run_session(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        
        connected_clients = set()
        self.active_session = None

        async def broadcast_state():
            if not connected_clients:
                return
            snapshot = self.state.snapshot()
            try:
                from veronica.learning.knowledge_service import list_books
                snapshot["books"] = list_books.invoke({}).get("books", [])
            except Exception as e:
                logger.error("Error listing books for UI: %s", e)
                snapshot["books"] = []

            payload = json.dumps({
                "type": "state",
                "data": snapshot
            })
            # Send to all clients, log failures but don't crash
            if connected_clients:
                results = await asyncio.gather(
                    *[ws_client.send(payload) for ws_client in connected_clients],
                    return_exceptions=True
                )
                for i, result in enumerate(results):
                    if isinstance(result, Exception):
                        logger.warning("WebSocket broadcast failed for client %d: %s", i, result)

        def trigger_broadcast_sync():
            if self._loop and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(broadcast_state(), self._loop)

        self.state.on_update = trigger_broadcast_sync

        async def ws_handler(websocket):
            connected_clients.add(websocket)
            try:
                snapshot = self.state.snapshot()
                try:
                    from veronica.learning.knowledge_service import list_books
                    snapshot["books"] = list_books.invoke({}).get("books", [])
                except Exception:
                    snapshot["books"] = []
                await websocket.send(json.dumps({
                    "type": "state",
                    "data": snapshot
                }))

                async for message_str in websocket:
                    try:
                        data = json.loads(message_str)
                        # Validate message structure
                        if not isinstance(data, dict):
                            logger.warning("Invalid WebSocket message: not a dict")
                            continue

                        msg_type = data.get("type")
                        if not msg_type or not isinstance(msg_type, str):
                            logger.warning("Invalid WebSocket message: missing or invalid type")
                            continue

                        if msg_type == "command":
                            cmd_text = data.get("text")
                            if cmd_text and isinstance(cmd_text, str):
                                # Sanitize command text
                                cmd_text = cmd_text.strip()[:500]  # Limit length
                                self.state.add_message("user", cmd_text)
                                if self.active_session:
                                    await self.active_session.send_realtime_input(text=cmd_text)
                                else:
                                    self.state.add_message("system", "Error: Assistant session is not active.")
                        elif msg_type == "toggle_mute":
                            self.state.is_active = not self.state.is_active
                            if self.state.is_active:
                                self.state.update_activity()
                                self.state.add_message("system", "Veronica activated via UI.")
                            else:
                                self.state.add_message("system", "Veronica muted via UI.")
                        elif msg_type == "load_book":
                            pdf_path = data.get("path")
                            book_name = data.get("name")
                            if pdf_path and book_name and isinstance(pdf_path, str) and isinstance(book_name, str):
                                # Validate pdf_path to prevent path traversal
                                pdf_path = pdf_path.strip()
                                book_name = book_name.strip()[:100]
                                if pdf_path and book_name and not any(p in pdf_path for p in ["..", "~", "|", ";", "&"]):
                                    self.state.add_message("system", f"Loading book '{book_name}'...")
                                    from veronica.learning.knowledge_service import load_book
                                    res = await self._loop.run_in_executor(
                                        None, lambda: load_book.invoke({"pdf_path": pdf_path, "book_name": book_name})
                                    )
                                    if "error" in res:
                                        self.state.add_message("system", f"Error loading book: {res['error']}")
                                    else:
                                        self.state.add_message("system", f"Successfully loaded book '{book_name}'!")
                                else:
                                    self.state.add_message("system", "Error: Invalid file path or book name.")
                        elif msg_type == "delete_book":
                            book_name = data.get("name")
                            if book_name and isinstance(book_name, str):
                                book_name = book_name.strip()[:100]
                                if book_name:
                                    from veronica.learning.knowledge_service import delete_book
                                    await self._loop.run_in_executor(
                                        None, lambda: delete_book.invoke({"book_name": book_name})
                                    )
                                    self.state.add_message("system", f"Deleted book '{book_name}'.")
                    except json.JSONDecodeError:
                        logger.warning("Invalid JSON in WebSocket message")
                    except Exception as e:
                        logger.error("Error processing websocket message: %s", e)
            except websockets.exceptions.ConnectionClosed:
                pass
            finally:
                connected_clients.discard(websocket)

        # Start WebSocket server
        ws_server = await websockets.serve(ws_handler, "0.0.0.0", 8765)
        logger.info("WebSocket server listening on port 8765")

        # Start UI event bridge (port 8766) for the TanStack dashboard
        start_ui_bridge(port=8766)

        # Content Autopilot: post today's Short (YouTube + A CS Tech) and Story Vault
        # Reel, queue tomorrow's videos in NotebookLM, analyze growth; then hourly.
        start_content_autopilot()
        start_topic_video_worker()

        try:
            client = genai.Client(api_key=get_api_key())

            # Initialise Gmail (non-blocking — just checks token, no browser)
            gmail_available = is_gmail_authenticated()
            config = build_live_config(enable_gmail=gmail_available)

            audio_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=MIC_QUEUE_MAXSIZE)
            microphone = MicrophoneStreamer(loop=self._loop, audio_queue=audio_queue)
            player = AudioPlayer()
            transcripts = TranscriptCollector(state=self.state)

            microphone.start()
            player.start()

            first_connect = True
            while not self._stop_event.is_set():
                resume_handle = self.state.resume_handle
                try:
                    # Re-check Gmail auth on each reconnect attempt
                    gmail_available = is_gmail_authenticated()
                    # Resume the old session if we can; otherwise seed a recap.
                    recap = "" if (first_connect or resume_handle) else self.state.recap()
                    config = build_live_config(
                        enable_gmail=gmail_available,
                        resume_handle=resume_handle,
                        recap=recap,
                    )

                    async with client.aio.live.connect(model=self.model, config=config) as session:
                        self.active_session = session
                        self.state.set_status("running")

                        if first_connect:
                            gmail_status = "📧 Gmail connected" if gmail_available else "📧 Gmail not connected"
                            self.state.add_message(
                                "system",
                                f"{ASSISTANT_NAME} is live with model: {self.model}. {gmail_status}. Speak naturally.",
                            )
                        else:
                            how = "resumed session" if resume_handle else "restored from recap"
                            self.state.add_message("system", f"Reconnected ({how}).")
                        first_connect = False

                        for note in self.state.pop_notifications():
                            await session.send_realtime_input(text=note)

                        get_session = lambda: self.active_session

                        sender = asyncio.create_task(
                            send_microphone_audio(
                                get_session_fn=get_session,
                                audio_queue=audio_queue,
                                state=self.state,
                                client=client
                            )
                        )
                        receiver = asyncio.create_task(
                            receive_audio_and_transcripts(
                                get_session_fn=get_session,
                                player=player,
                                transcripts=transcripts,
                                state=self.state,
                            )
                        )

                        # Wait until stop event is set OR a task crashes (e.g. 15min timeout drops the connection)
                        stop_task = asyncio.create_task(self._stop_event.wait())
                        done, pending = await asyncio.wait(
                            [sender, receiver, stop_task],
                            return_when=asyncio.FIRST_COMPLETED
                        )

                        self.active_session = None
                        sender.cancel()
                        receiver.cancel()
                        await asyncio.gather(sender, receiver, return_exceptions=True)

                        if stop_task in done:
                            break

                        logger.warning("Gemini Live session dropped. Reconnecting...")
                        self.state.add_message("system", "Connection dropped. Reconnecting...")
                        await asyncio.sleep(1) # Small backoff before reconnect

                except Exception as e:
                    self.active_session = None
                    if resume_handle and self.state.resume_handle == resume_handle:
                        # Handle may be expired/invalid; next attempt uses a recap instead.
                        logger.warning("Resuming with saved handle failed; falling back to recap")
                        self.state.resume_handle = None
                    logger.warning(f"Session connection error: {e}. Retrying in 3s...")
                    await asyncio.sleep(3)
                    
            microphone.close()
            player.close()
            
        except Exception as exc:
            logger.exception("Error in assistant session loop")
            self.state.set_error(str(exc))
            # Keep WebSocket server alive for UI diagnostics
            await self._stop_event.wait()
        finally:
            ws_server.close()
            await ws_server.wait_closed()
            if self.state.snapshot()["status"] != "error":
                self.state.set_status("stopped")
                self.state.add_message("system", "Live session stopped.")


async def check_wake_word_and_activate(
    utterance: bytes,
    state: ConversationState,
    get_session_fn,
    client: genai.Client,
    audio_buffer: list[bytes] | None = None,
) -> None:
    try:
        # Convert PCM to WAV
        wav_bytes = pcm_to_wav(utterance, sample_rate=INPUT_SAMPLE_RATE)
        
        # Use Groq Whisper (fast ~200ms) with Gemini Flash fallback (~1s)
        text = await asyncio.get_running_loop().run_in_executor(
            None, fast_transcribe, wav_bytes
        )
        logger.info("Wake word transcription result: %s", text)
        
        if contains_wake_word(text):
            state.add_message("system", f"Veronica activated by voice. Command: {text}")
            state.is_active = True
            state.update_activity()
            
            # Replay any audio that was buffered during wake detection
            if audio_buffer:
                for buffered_chunk in audio_buffer:
                    current_session = get_session_fn()
                    if current_session:
                        await current_session.send_realtime_input(
                            audio=types.Blob(
                                data=buffered_chunk,
                                mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE}",
                            )
                        )
                audio_buffer.clear()
            
            # Send the transcribed text to the live session
            current_session = get_session_fn()
            if current_session:
                await current_session.send_realtime_input(text=text)
    except Exception as exc:
        logger.exception("Wake-word check failed")


async def send_microphone_audio(
    get_session_fn,
    audio_queue: asyncio.Queue[bytes],
    state: ConversationState,
    client: genai.Client
) -> None:
    vad = VoiceActivityDetector()
    wake_audio_buffer: list[bytes] = []  # Buffer audio during wake word API call
    _wake_tasks: set[asyncio.Task] = set()  # Strong refs prevent GC
    
    while True:
        chunk = await audio_queue.get()
        
        if state.is_active:
            # We are active. Stream audio to Gemini Live.
            current_session = get_session_fn()
            if current_session:
                await current_session.send_realtime_input(
                    audio=types.Blob(
                        data=chunk,
                        mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE}",
                    )
                )
            
            # If user audio energy is above threshold, update activity time
            audio_data = np.frombuffer(chunk, dtype=np.int16)
            if len(audio_data) > 0:
                rms = float(np.sqrt(np.mean(audio_data.astype(np.float32) ** 2)))
                if rms > 350.0:
                    state.update_activity()
            
            # Check for inactivity timeout — but SKIP if background tasks are running
            if not state.has_pending_tasks:
                if time.time() - state.last_activity_time > INACTIVITY_TIMEOUT:
                    state.is_active = False
                    state.add_message("system", "Veronica went to sleep. Say 'Veronica' to wake her up.")
                    # Reset VAD state but preserve ambient noise calibration
                    vad.reset()
                    wake_audio_buffer.clear()
        else:
            # We are waiting for the wake word.
            # Buffer audio chunks during wake detection so we don't lose speech
            if _wake_tasks:
                wake_audio_buffer.append(chunk)
                # Cap buffer at ~3 seconds of audio
                max_buf = int(3.0 * (INPUT_SAMPLE_RATE / CHUNK_FRAMES))
                if len(wake_audio_buffer) > max_buf:
                    wake_audio_buffer.pop(0)
            
            # Run local voice activity detection to capture an utterance.
            utterance = vad.process_chunk(chunk)
            if utterance:
                # We have a full utterance! Let's transcribe it asynchronously.
                wake_audio_buffer.clear()
                task = asyncio.create_task(
                    check_wake_word_and_activate(
                        utterance=utterance,
                        state=state,
                        get_session_fn=get_session_fn,
                        client=client,
                        audio_buffer=wake_audio_buffer,
                    )
                )
                _wake_tasks.add(task)
                task.add_done_callback(_wake_tasks.discard)


async def receive_audio_and_transcripts(
    get_session_fn,
    player: AudioPlayer,
    transcripts: TranscriptCollector,
    state: ConversationState,
) -> None:
    loop = asyncio.get_running_loop()

    # Buffer for per-turn token usage; emitted on agent completion
    _turn_token_buffer: list[tuple[int, int]] = []

    while True:
        session = get_session_fn()
        if not session:
            await asyncio.sleep(0.1)
            continue

        async for response in session.receive():
            # ── Keep the newest resumption handle so a reconnect keeps memory ──
            resumption = getattr(response, "session_resumption_update", None)
            if resumption and resumption.resumable and resumption.new_handle:
                state.resume_handle = resumption.new_handle

            # ── Server is about to close the connection: reconnect now ──
            go_away = getattr(response, "go_away", None)
            if go_away:
                logger.info("Gemini Live GoAway (time left: %s); reconnecting", go_away.time_left)
                return

            # ── Capture token usage from the live response ──
            usage = getattr(response, "usage_metadata", None)
            if usage:
                _turn_input = getattr(usage, "prompt_token_count", 0) or 0
                _turn_output = getattr(usage, "response_token_count", 0) or 0
                if _turn_input or _turn_output:
                    _turn_token_buffer.append((_turn_input, _turn_output))

            # ── Handle tool / function calls from the model ──
            tool_call = getattr(response, "tool_call", None)
            if tool_call and hasattr(tool_call, "function_calls"):

                def _pick_dispatcher(fname):
                    """Return (icon, dispatcher) for a function name."""
                    if fname in [t.name for t in GMAIL_LANGCHAIN_TOOLS]:
                        return "📧", execute_gmail_function
                    elif fname in [t.name for t in WEB_LANGCHAIN_TOOLS]:
                        return ("🔍" if fname == "web_search" else "🌤️"), execute_web_function
                    elif fname in [t.name for t in PC_LANGCHAIN_TOOLS]:
                        return "💻", execute_pc_function
                    elif fname in [t.name for t in KNOWLEDGE_LANGCHAIN_TOOLS]:
                        return "📚", execute_knowledge_function
                    elif fname in [t.name for t in ENGLISH_LANGCHAIN_TOOLS]:
                        return "🗣️", execute_english_function
                    elif fname in TEACHER_TOOL_AGENTS:
                        return "🎓", execute_teacher_function
                    elif fname in [t.name for t in INTERVIEW_LANGCHAIN_TOOLS]:
                        return "🎯", execute_interview_function
                    elif fname in [t.name for t in OFFICE_LANGCHAIN_TOOLS]:
                        return "📊", execute_office_function
                    elif fname in [t.name for t in NAUKRI_LANGCHAIN_TOOLS]:
                        return "💼", execute_naukri_function
                    elif fname in [t.name for t in JOB_APPLY_LANGCHAIN_TOOLS]:
                        return "💼", execute_job_apply_function
                    elif fname in [t.name for t in SHORTS_LANGCHAIN_TOOLS]:
                        return "🎬", execute_shorts_function
                    elif fname in [t.name for t in SOCIAL_LANGCHAIN_TOOLS]:
                        return "📤", execute_social_function
                    elif fname in [t.name for t in TOPIC_LANGCHAIN_TOOLS]:
                        return "🎬", execute_topic_function
                    elif fname in [t.name for t in BROWSER_LANGCHAIN_TOOLS]:
                        return "🌐", execute_browser_function
                    else:
                        return "⚙️", lambda n, a: {"error": f"Unknown function: {n}"}

                def _fname_to_agent_id(fname):
                    """Map a function name to a UI agent ID (CONNECT.md §4)."""
                    if fname in [t.name for t in GMAIL_LANGCHAIN_TOOLS]:
                        return "mail"
                    if fname in [t.name for t in WEB_LANGCHAIN_TOOLS]:
                        return "weather" if fname == "check_weather" else "browser"
                    if fname in [t.name for t in PC_LANGCHAIN_TOOLS]:
                        return "coder" if fname in ("run_code_agent", "apply_proposed_changes") else "system"
                    if fname in [t.name for t in KNOWLEDGE_LANGCHAIN_TOOLS]:
                        return "research"
                    if fname in [t.name for t in ENGLISH_LANGCHAIN_TOOLS]:
                        return "teacher"
                    if fname in TEACHER_TOOL_AGENTS:
                        return TEACHER_TOOL_AGENTS[fname]
                    if fname in [t.name for t in INTERVIEW_LANGCHAIN_TOOLS]:
                        return "interview"
                    if fname in [t.name for t in OFFICE_LANGCHAIN_TOOLS]:
                        return "office"
                    if fname in [t.name for t in NAUKRI_LANGCHAIN_TOOLS]:
                        return "naukri"
                    if fname in [t.name for t in JOB_APPLY_LANGCHAIN_TOOLS]:
                        return "naukri"
                    if fname in [t.name for t in SHORTS_LANGCHAIN_TOOLS + SOCIAL_LANGCHAIN_TOOLS + TOPIC_LANGCHAIN_TOOLS]:
                        return "youtube"
                    if fname in [t.name for t in BROWSER_LANGCHAIN_TOOLS]:
                        return "browser"
                    return "system"  # fallback

                # Notify UI that the core is executing
                ui_emit({"type": "core", "state": "executing", "phase": "Agents executing"})

                # Log all calls first
                calls_info = []
                for fc in tool_call.function_calls:
                    fname = fc.name
                    fargs = dict(fc.args) if fc.args else {}
                    icon, dispatcher = _pick_dispatcher(fname)
                    agent_id = _fname_to_agent_id(fname)
                    state.add_message("system", f"{icon} Calling {fname}…")
                    logger.info("Tool call: %s(%s)", fname, fargs)
                    calls_info.append((fc, fname, fargs, dispatcher, agent_id))

                    # UI: mark agent as active before execution
                    ui_emit({"type": "agent", "id": agent_id, "status": "active", "task": f"Running {fname}", "action": fname})
                    ui_emit({"type": "log", "label": f"{agent_id} agent activated", "tone": "agent"})

                # Track running background tasks to prevent GC
                _bg_tasks: set[asyncio.Task] = set()

                # Run ALL tool calls CONCURRENTLY (not one-by-one)
                async def _execute_one(fc, fname, fargs, dispatcher, agent_id):
                    is_bg_tool = fname in [
                        "ask_email_agent", "run_code_agent", "web_search", "run_browser_task",
                        "apply_jobs_naukri", "auto_apply_jobs", "apply_to_job_url", "confirm_job_step",
                        "apply_saved_company_jobs",
                    ]
                    
                    if is_bg_tool:
                        state.begin_bg_task()

                        async def bg_task():
                            try:
                                result = await loop.run_in_executor(
                                    TOOL_POOL, dispatcher, fname, fargs
                                )
                                logger.info("Background tool result for %s completed", fname)
                                
                                # Extract result summary or fallback safely
                                summary = ""
                                if isinstance(result, dict):
                                    summary = result.get('summary') or result.get('error') or str(result)
                                else:
                                    summary = str(result)

                                if fname == "ask_email_agent":
                                    notification_text = (
                                        "System Notification: The background email check is complete.\n"
                                        f"Result details: {summary}\n\n"
                                        "Instructions: Present the email summary naturally and concisely to the user now."
                                    )
                                elif fname == "run_code_agent":
                                    notification_text = (
                                        "System Notification: The background code agent run is complete.\n"
                                        f"Result details: {summary}\n\n"
                                        "Instructions: Inform the user that the code review/proposal is ready, summarize key changes, and ask if they want to apply them."
                                    )
                                elif fname == "run_browser_task":
                                    status = result.get("status") if isinstance(result, dict) else ""
                                    if status == "needs_confirmation":
                                        notification_text = (
                                            "System Notification: The browser task is paused before a real action.\n"
                                            f"Details: {summary}\n"
                                            f"pending_actions: {json.dumps(result.get('pending_actions') or [], ensure_ascii=False)[:1500]}\n\n"
                                            "Instructions: Tell Boss exactly what the next click will do (e.g. send which "
                                            "message to whom, or submit which form) and wait for a clear yes. After a yes, "
                                            "call browser_batch with these pending_actions and confirm=true. Never approve on your own."
                                        )
                                    else:
                                        notification_text = (
                                            "System Notification: The browser task has finished.\n"
                                            f"Status: {status}\nResult details: {summary}\n\n"
                                            "Instructions: Tell Boss the result naturally and briefly. If it needs Boss "
                                            "(login, CAPTCHA, a missing detail), say exactly what is needed."
                                        )
                                elif fname in ("auto_apply_jobs", "apply_to_job_url", "confirm_job_step",
                                               "apply_jobs_naukri", "apply_saved_company_jobs"):
                                    if isinstance(result, dict) and result.get("status") == "needs_confirmation":
                                        notification_text = (
                                            "System Notification: The job application is paused and needs Boss's approval.\n"
                                            f"Details: {summary}\n\n"
                                            "Instructions: Tell Boss in plain words exactly what is about to happen (which "
                                            "company, which job, and whether it creates an account or submits the "
                                            "application). Wait for a clear yes or no, then call confirm_job_step with "
                                            "approve=true or approve=false. Never approve on your own."
                                        )
                                    else:
                                        notification_text = (
                                            "System Notification: The job application run has finished.\n"
                                            f"Result details: {summary}\n"
                                            f"This run: {str(result.get('this_run', ''))[:800] if isinstance(result, dict) else ''}\n\n"
                                            "Instructions: Tell Boss how many jobs were applied to and at which companies, "
                                            "and list any jobs that need his attention (CAPTCHA, missing details) with the reason."
                                        )
                                else:
                                    notification_text = (
                                        "System Notification: The background search/task is complete.\n"
                                        f"Result details: {summary}\n\n"
                                        "Instructions: Summarize these results naturally for the user now."
                                    )
                                
                                # Deliver now, or hold it until the session reconnects
                                current_session = get_session_fn()
                                if current_session:
                                    try:
                                        await current_session.send_realtime_input(text=notification_text)
                                    except Exception:
                                        state.queue_notification(notification_text)
                                else:
                                    state.queue_notification(notification_text)
                            except Exception as bg_exc:
                                logger.exception("Background execution failed for %s", fname)
                                state.add_message("system", f"Background task {fname} encountered an error: {bg_exc}")
                                try:
                                    current_session = get_session_fn()
                                    if current_session:
                                        await current_session.send_realtime_input(
                                            text=f"System Notification: The background task {fname} failed with error: {bg_exc}"
                                        )
                                except Exception:
                                    pass
                            finally:
                                state.end_bg_task()
                                # UI: mark agent complete when background task finishes
                                _agent_input = sum(t[0] for t in _turn_token_buffer)
                                _agent_output = sum(t[1] for t in _turn_token_buffer)
                                if _agent_input or _agent_output:
                                    ui_emit({"type": "agent", "id": agent_id, "status": "complete", "output": f"{fname} finished", "tokens": {"input": _agent_input, "output": _agent_output}})
                                else:
                                    ui_emit({"type": "agent", "id": agent_id, "status": "complete", "output": f"{fname} finished"})
                                ui_emit({"type": "log", "label": f"{agent_id} completed", "tone": "success"})
                                
                        task = asyncio.create_task(bg_task())
                        _bg_tasks.add(task)
                        task.add_done_callback(_bg_tasks.discard)
                        
                        queued_summary = ""
                        if fname == "ask_email_agent":
                            queued_summary = "Checking your emails in the background now. I will let you know as soon as I have the details."
                        elif fname == "run_code_agent":
                            queued_summary = "Running the code agent in the background to analyze the code. I will let you know when it's ready."
                        elif fname in ("auto_apply_jobs", "apply_to_job_url", "confirm_job_step",
                                       "apply_saved_company_jobs"):
                            queued_summary = "Working on the job applications now. I will ask you before creating any account or submitting any application."
                        elif fname == "run_browser_task":
                            queued_summary = "The browser agent is working on it now. I will tell you as soon as it is done or needs you."
                        elif fname == "apply_jobs_naukri":
                            queued_summary = "Naukri auto-apply session started! Parsing your CV, searching for matching jobs, and applying. This will take a few minutes. I will update you when done."
                        else:
                            queued_summary = "Searching and processing in the background now. I will update you shortly."
                            
                        return types.FunctionResponse(
                            id=fc.id,
                            name=fname,
                            response={"result": {"summary": queued_summary, "status": "queued"}},
                        )
                    else:
                        result = await loop.run_in_executor(
                            TOOL_POOL, dispatcher, fname, fargs
                        )
                        logger.info("Tool result for %s: %s", fname, str(result)[:200])

                        # UI: mark agent complete for sync tools
                        output_summary = ""
                        if isinstance(result, dict):
                            output_summary = result.get('summary') or result.get('error') or str(result)[:120]
                        else:
                            output_summary = str(result)[:120]
                        # Emit token usage for this agent from the turn buffer
                        _agent_input = sum(t[0] for t in _turn_token_buffer)
                        _agent_output = sum(t[1] for t in _turn_token_buffer)
                        if _agent_input or _agent_output:
                            ui_emit({"type": "agent", "id": agent_id, "status": "complete", "output": output_summary, "tokens": {"input": _agent_input, "output": _agent_output}})
                        else:
                            ui_emit({"type": "agent", "id": agent_id, "status": "complete", "output": output_summary})
                        ui_emit({"type": "log", "label": f"{agent_id} completed", "tone": "success"})

                        return types.FunctionResponse(
                            id=fc.id,
                            name=fname,
                            response={"result": result},
                        )

                _start_time = time.time()
                function_responses = await asyncio.gather(
                    *[_execute_one(fc, fn, fa, dp, aid) for fc, fn, fa, dp, aid in calls_info]
                )

                # Send all results back to the model
                await session.send_tool_response(
                    function_responses=list(function_responses)
                )

                # UI: signal that the core is done processing this batch
                _elapsed_ms = int((time.time() - _start_time) * 1000)
                _agents_used = len(set(aid for _, _, _, _, aid in calls_info))
                ui_emit({"type": "core", "state": "complete", "phase": "Done"})
                ui_emit({"type": "result", "result": {
                    "summary": f"Executed {len(calls_info)} tool(s)",
                    "agentsUsed": _agents_used,
                    "actions": len(calls_info),
                    "durationMs": _elapsed_ms,
                }})
                # Clear token buffer for next turn
                _turn_token_buffer.clear()
                continue

            # ── Handle normal audio / transcript content ──
            content = response.server_content
            if not content:
                continue

            if content.interrupted:
                player.interrupt()
                state.note_interruption()
                state.update_activity()
                state.add_message(
                    "system", "Gemini stopped speaking because you started talking."
                )

            if content.input_transcription:
                transcripts.add_user(content.input_transcription)

            if content.output_transcription:
                transcripts.add_model(content.output_transcription)

            if not content.model_turn:
                continue

            for part in content.model_turn.parts:
                if part.inline_data and part.inline_data.data:
                    player.enqueue(part.inline_data.data)
                    state.update_activity()
                elif part.text:
                    state.add_message("assistant", part.text)
                    state.update_activity()


_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


def set_keep_awake(enabled: bool) -> None:
    """Stop Windows from turning the screen off, sleeping or idle-locking while Veronica runs.

    The request is tied to the calling thread and is released automatically if the
    process exits, so a crash never leaves the PC stuck awake.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        flags = _ES_CONTINUOUS
        if enabled:
            flags |= _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED
        if not ctypes.windll.kernel32.SetThreadExecutionState(flags):
            logger.warning("SetThreadExecutionState failed; screen may still turn off.")
    except Exception as exc:
        logger.warning("Could not change keep-awake state: %s", exc)


def run_cli() -> None:
    # Called on the main thread, which lives until Veronica exits.
    set_keep_awake(True)
    assistant = LiveVoiceAssistant()
    assistant.start()
    print(f"{ASSISTANT_NAME} is starting with model: {assistant.model}")
    print("Legacy HUD WebSocket:  ws://127.0.0.1:8765")
    print("Dashboard event bridge: ws://127.0.0.1:8766  (set as VITE_VERONICA_WS in UI/.env)")
    print("Start the dashboard with 'npm run dev' in UI/ and it will auto-connect.")
    print("Speak naturally. Press Ctrl+C to stop.", flush=True)

    try:
        while assistant.is_running():
            thread = assistant._thread
            if thread is not None:
                thread.join(timeout=0.5)
    except KeyboardInterrupt:
        assistant.stop()
        print("\nStopped live conversation.", flush=True)
    finally:
        set_keep_awake(False)


if __name__ == "__main__":
    run_cli()