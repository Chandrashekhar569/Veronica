import { demoSource } from "./demo-source";
import type { AgentEvent, ExecutionSource } from "./types";

/**
 * LIVE SOURCE — real backend adapter.
 *
 * The Veronica runtime (veronica_ui_bridge.py) exposes a WebSocket that
 * streams `AgentEvent` JSON frames. Point VITE_VERONICA_WS at it.
 *
 * Design notes:
 * - The socket is a long-lived *subscription*, not a task. It is established
 *   via `subscribe()` so it never occupies the command slot.
 * - A backend that is simply not running is a connection state, not a task
 *   failure. We report it via `connection` events and keep retrying with
 *   backoff rather than tearing the whole surface down with a fatal error.
 */

const FIRST_RETRY_MS = 1_000;
const MAX_RETRY_MS = 15_000;

/** How long a command may go unanswered before we say so. */
const RESPONSE_TIMEOUT_MS = 6_000;

export function createLiveSource(url: string): ExecutionSource {
  // Shared socket so `run` can push a command onto the open subscription.
  let socket: WebSocket | null = null;
  // Bumped by every inbound frame; lets `run` tell "working" from "ignored".
  let lastFrameAt = 0;

  const isOpen = () => socket?.readyState === WebSocket.OPEN;

  return {
    kind: "live",

    subscribe(emit, signal) {
      let retry = FIRST_RETRY_MS;
      let timer: ReturnType<typeof setTimeout> | undefined;
      let stopped = false;

      const cleanup = () => {
        stopped = true;
        if (timer) clearTimeout(timer);
        try {
          socket?.close();
        } catch {
          /* noop */
        }
        socket = null;
      };

      signal.addEventListener("abort", cleanup);

      const connect = () => {
        if (stopped) return;
        emit({ type: "connection", state: "connecting" });

        let ws: WebSocket;
        try {
          ws = new WebSocket(url);
        } catch {
          scheduleRetry();
          return;
        }
        socket = ws;

        ws.onopen = () => {
          if (stopped) return;
          retry = FIRST_RETRY_MS; // successful connect resets the backoff
          emit({ type: "connection", state: "online" });
        };

        ws.onmessage = (msg) => {
          lastFrameAt = Date.now();
          try {
            emit(JSON.parse(msg.data as string) as AgentEvent);
          } catch {
            /* ignore malformed frame */
          }
        };

        // A refused or dropped connection is expected whenever the Python
        // runtime simply isn't running. Report and retry — never throw.
        ws.onerror = () => {
          /* onclose always follows; retry is scheduled there */
        };

        ws.onclose = () => {
          if (stopped) return;
          socket = null;
          emit({
            type: "connection",
            state: "offline",
            detail: `No Veronica runtime at ${url}`,
          });
          scheduleRetry();
        };
      };

      const scheduleRetry = () => {
        if (stopped) return;
        timer = setTimeout(connect, retry);
        retry = Math.min(retry * 2, MAX_RETRY_MS);
      };

      connect();
    },

    run(command, emit, signal) {
      // Not connected: fall back to the local simulation rather than failing.
      // The subscription keeps retrying in the background, and the UI labels
      // itself SIMULATED so this is never mistaken for real execution.
      if (!isOpen()) return demoSource.run(command, emit, signal);

      try {
        socket!.send(JSON.stringify({ type: "command", text: command }));
      } catch (err) {
        return Promise.reject(err instanceof Error ? err : new Error("Failed to send command"));
      }

      // Results stream back over the shared subscription. Watch for the case
      // where the runtime accepts the frame and never answers — today
      // veronica_ui_bridge.py is receive-only and drops inbound commands, which
      // would otherwise leave the UI stuck on "working" forever.
      const sentAt = Date.now();
      return new Promise<void>((resolve, reject) => {
        const timer = setTimeout(() => {
          if (lastFrameAt > sentAt) {
            resolve(); // The runtime is streaming; the command landed.
            return;
          }
          reject(
            new Error(
              "The runtime accepted the command but sent nothing back — " +
                "veronica_ui_bridge.py currently ignores inbound commands.",
            ),
          );
        }, RESPONSE_TIMEOUT_MS);

        signal.addEventListener("abort", () => {
          clearTimeout(timer);
          resolve();
        });
      });
    },
  };
}

export function resolveSourceUrl(): string | null {
  const url = import.meta.env["VITE_VERONICA_WS"] as string | undefined;
  return url && url.length > 0 ? url : null;
}
