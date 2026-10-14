import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import { AGENTS } from "./registry";
import type {
  AgentEvent,
  AgentRuntime,
  AgentState,
  CommandCenterState,
  ExecutionSource,
} from "./types";

const emptyRuntime = (): AgentRuntime => ({
  status: "idle",
  task: null,
  startedAt: null,
  durationMs: null,
  actions: [],
  output: null,
  error: null,
  tokens: null,
});

const initialAgents = () =>
  Object.fromEntries(AGENTS.map((a) => [a.id, emptyRuntime()])) as Record<string, AgentRuntime>;

export const initialState: CommandCenterState = {
  core: "idle",
  phase: "Awaiting your command",
  agents: initialAgents(),
  timeline: [],
  result: null,
  error: null,
  lastCommand: null,
  connected: false,
  connection: "offline",
  source: "demo",
  tokenHistory: [],
  seq: 0,
  transcript: "",
  level: 0,
  threads: {},
  artifact: null,
};

/**
 * Append a timeline entry.
 *
 * The id counter lives in state rather than in a module-level variable so the
 * reducer stays pure — React invokes reducers twice under StrictMode and
 * expects identical output for identical input.
 */
function log(
  state: CommandCenterState,
  label: string,
  tone: "info" | "agent" | "success" | "error" = "info",
): CommandCenterState {
  const seq = state.seq + 1;
  const timeline = [...state.timeline, { id: `e${seq}`, at: Date.now(), label, tone }];
  return { ...state, seq, timeline: timeline.slice(-60) };
}

/** Fields that survive a reset — connection and history are not task state. */
function preserved(state: CommandCenterState) {
  return {
    connected: state.connected,
    connection: state.connection,
    source: state.source,
    tokenHistory: state.tokenHistory,
    seq: state.seq,
    // Threads describe the user, not the current command.
    threads: state.threads,
  };
}

export function reducer(state: CommandCenterState, event: AgentEvent): CommandCenterState {
  switch (event.type) {
    case "reset":
      return { ...initialState, ...preserved(state) };

    case "command":
      return log(
        {
          ...initialState,
          ...preserved(state),
          lastCommand: event.text,
          core: "thinking",
          phase: "Understanding request",
        },
        "Request received",
      );

    case "transcript":
      // A finalised utterance stays on screen until the command replaces it.
      return { ...state, transcript: event.text, core: event.final ? state.core : "listening" };

    case "level":
      return state.level === event.value ? state : { ...state, level: event.value };

    case "threads":
      return { ...state, threads: { ...state.threads, ...event.threads } };

    case "artifact":
      return { ...state, artifact: event.artifact };

    case "connection": {
      if (state.connection === event.state) return state;
      const next = { ...state, connection: event.state, connected: event.state === "online" };
      if (event.state === "online") return log(next, "Live link established", "success");
      // Only a genuine drop is worth a timeline entry. The retry loop cycles
      // offline→connecting→offline indefinitely while the runtime is down, and
      // logging each pass would bury the actual task events. The persistent
      // SIMULATED badge already communicates the steady state.
      if (event.state === "offline" && state.connection === "online") {
        return log(next, event.detail ?? "Live link lost", "error");
      }
      return next;
    }

    case "core":
      return { ...state, core: event.state, phase: event.phase ?? state.phase };

    case "phase":
      return { ...state, phase: event.phase };

    case "agent": {
      const prev = state.agents[event.id] ?? emptyRuntime();
      const next: AgentRuntime = {
        ...prev,
        status: event.status,
        task: event.task === undefined ? prev.task : event.task,
        startedAt:
          prev.startedAt ??
          (event.status === "idle" || event.status === "queued" ? null : Date.now()),
        actions: event.action ? [...prev.actions, event.action].slice(-8) : prev.actions,
        output: event.output ?? prev.output,
        error: event.error ?? prev.error,
        tokens: event.tokens ?? prev.tokens,
      };
      if (event.status === "complete" || event.status === "error") {
        next.durationMs = next.startedAt ? Date.now() - next.startedAt : prev.durationMs;
      }

      let nextTokenHistory = state.tokenHistory;
      if (
        event.tokens &&
        (!prev.tokens ||
          prev.tokens.input !== event.tokens.input ||
          prev.tokens.output !== event.tokens.output)
      ) {
        const totalInput = event.tokens.input;
        const totalOutput = event.tokens.output;

        // Find existing total across all agents in the current state to append delta,
        // Actually, it's easier to just compute the new total tokens for all agents
        const nextAgents = { ...state.agents, [event.id]: next };
        const used = Object.values(nextAgents).filter((a) => a.tokens);
        const sumInput = used.reduce((sum, a) => sum + (a.tokens?.input ?? 0), 0);
        const sumOutput = used.reduce((sum, a) => sum + (a.tokens?.output ?? 0), 0);

        nextTokenHistory = [
          ...nextTokenHistory,
          { time: Date.now(), input: sumInput, output: sumOutput },
        ].slice(-30);
      }

      return {
        ...state,
        agents: { ...state.agents, [event.id]: next },
        tokenHistory: nextTokenHistory,
      };
    }

    case "log":
      return log(state, event.label, event.tone ?? "info");

    case "result":
      return { ...log(state, "Task completed", "success"), result: event.result, core: "complete" };

    case "error":
      return {
        ...log(state, `${event.error.agent}: ${event.error.message}`, "error"),
        error: event.error,
        core: "error",
      };

    default:
      return state;
  }
}

export function useCommandCenter(source: ExecutionSource) {
  const [state, dispatch] = useReducer(reducer, {
    ...initialState,
    source: source.kind,
    connection: source.kind === "live" ? "connecting" : "offline",
  });
  const abortRef = useRef<AbortController | null>(null);
  const runningRef = useRef(false);

  // Long-lived subscription for live backends. Deliberately uses its own
  // AbortController so it never blocks or is cancelled by a command run.
  useEffect(() => {
    if (!source.subscribe) return;
    const controller = new AbortController();
    source.subscribe((e) => {
      if (!controller.signal.aborted) dispatch(e);
    }, controller.signal);
    return () => controller.abort();
  }, [source]);

  const run = useCallback(
    async (command: string) => {
      // A command issued while one is already running supersedes it rather
      // than being silently dropped.
      if (runningRef.current) abortRef.current?.abort();
      runningRef.current = true;
      const controller = new AbortController();
      abortRef.current = controller;
      dispatch({ type: "command", text: command });
      try {
        await source.run(
          command,
          (e) => {
            if (!controller.signal.aborted) dispatch(e);
          },
          controller.signal,
        );
      } catch (err) {
        if (!controller.signal.aborted) {
          dispatch({
            type: "error",
            error: {
              agent: "AI Core",
              message: "Execution halted",
              reason: err instanceof Error ? err.message : "Unknown fault",
              detail: err instanceof Error ? err.stack : undefined,
            },
          });
        }
      } finally {
        // Only the newest run may clear the flag — a superseded run finishing
        // late must not mark a still-active command as idle.
        if (abortRef.current === controller) runningRef.current = false;
      }
    },
    [source],
  );

  const abort = useCallback(() => {
    abortRef.current?.abort();
    runningRef.current = false;
    dispatch({ type: "reset" });
  }, []);

  useEffect(() => () => abortRef.current?.abort(), []);

  const agents: AgentState[] = useMemo(
    () => AGENTS.map((a) => ({ ...a, ...(state.agents[a.id] ?? emptyRuntime()) })),
    [state.agents],
  );

  const busy =
    state.core === "thinking" || state.core === "executing" || state.core === "listening";

  return { state, agents, run, abort, busy, dispatch };
}
