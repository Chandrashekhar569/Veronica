export type AgentStatus =
  "idle" | "queued" | "thinking" | "active" | "waiting" | "complete" | "error";

export type CoreState = "idle" | "listening" | "thinking" | "executing" | "complete" | "error";

export interface AgentDefinition {
  id: string;
  name: string;
  /** Short technical descriptor shown in the detail panel */
  role: string;
  tools: string[];
  /** Which operating mode this agent belongs to */
  mode?: "veronica" | "teacher" | "interviewer";
  /**
   * Specialists working under a lead agent (e.g. the Teacher's pronunciation
   * coach). Squad members only appear on the stage in their own mode's view.
   */
  squad?: string;
  /** Position on the network graph, -1..1 space */
  x: number;
  y: number;
}

export interface AgentRuntime {
  status: AgentStatus;
  task: string | null;
  startedAt: number | null;
  durationMs: number | null;
  actions: string[];
  output: string | null;
  error: string | null;
  /** Token consumption for this agent's last run */
  tokens: { input: number; output: number } | null;
}

export type AgentState = AgentDefinition & AgentRuntime;

export interface TimelineEvent {
  id: string;
  at: number;
  label: string;
  tone: "info" | "agent" | "success" | "error";
}

export interface TaskResult {
  summary: string;
  agentsUsed: number;
  actions: number;
  durationMs: number;
}

export interface TaskError {
  agent: string;
  message: string;
  reason: string;
  detail?: string | undefined;
}

/** Live-link state. Distinct from `core` — a dead socket is not a failed task. */
export type ConnectionState = "connecting" | "online" | "offline";

/**
 * Persistent user state that outlives a single command — the things worth
 * opening the app for. Sourced from english_teacher.py, naukri_service.py and
 * gmail_service.py. Every field is optional: the UI shows a "not reporting"
 * state rather than inventing numbers the backend has not sent.
 */
export interface Threads {
  english?: { streakDays: number; xp: number; xpToNext: number; level: string };
  jobs?: { applied: number; newMatches: number };
  inbox?: { needsReply: number };
  /** Daily YouTube Short (shorts_service.py). */
  shorts?: {
    status:
      | "idle"
      | "running"
      | "uploaded"
      | "failed"
      | "needs_user"
      | "interrupted"
      | "waiting_video"
      | "off";
    step?: string;
    problem?: string;
    url?: string;
    posted: number;
  };
}

/** A typed, actionable result. `kind` selects which card renders it. */
export type Artifact =
  | { kind: "text"; body: string }
  | { kind: "email"; from: string; subject: string; body: string }
  | { kind: "sources"; items: { title: string; site: string }[] }
  | { kind: "code"; file: string; added: number; removed: number; preview: string }
  | { kind: "document"; name: string; format: string; pages: number };

export interface CommandCenterState {
  core: CoreState;
  phase: string;
  agents: Record<string, AgentRuntime>;
  timeline: TimelineEvent[];
  result: TaskResult | null;
  error: TaskError | null;
  lastCommand: string | null;
  connected: boolean;
  connection: ConnectionState;
  source: "demo" | "live";
  tokenHistory: TokenHistoryPoint[];
  /** Monotonic counter used to mint timeline ids without a module global. */
  seq: number;
  /** In-flight utterance; cleared when the command starts running. */
  transcript: string;
  /** Latest mic amplitude 0..1. */
  level: number;
  threads: Threads;
  artifact: Artifact | null;
}

export interface TokenHistoryPoint {
  time: number;
  input: number;
  output: number;
}

/**
 * Events an execution source (demo runner today, real backend later)
 * emits to drive every visual in the command center.
 */
export type AgentEvent =
  | { type: "command"; text: string }
  | { type: "core"; state: CoreState; phase?: string }
  | { type: "phase"; phase: string }
  | {
      type: "agent";
      id: string;
      status: AgentStatus;
      task?: string | null;
      action?: string;
      output?: string;
      error?: string;
      tokens?: { input: number; output: number };
    }
  | { type: "log"; label: string; tone?: TimelineEvent["tone"] }
  | { type: "result"; result: TaskResult }
  | { type: "error"; error: TaskError }
  | { type: "connection"; state: ConnectionState; detail?: string }
  /** Live speech-to-text. `final` marks the end of an utterance. */
  | { type: "transcript"; text: string; final?: boolean }
  /** Microphone amplitude, 0..1, for the presence visualisation. */
  | { type: "level"; value: number }
  | { type: "threads"; threads: Threads }
  | { type: "artifact"; artifact: Artifact }
  | { type: "reset" };

/** Any backend adapter implements this. */
export interface ExecutionSource {
  readonly kind: "demo" | "live";
  run(command: string, emit: (event: AgentEvent) => void, signal: AbortSignal): Promise<void>;
  /**
   * Optional long-lived event stream. Kept separate from `run` on purpose:
   * a persistent subscription must not occupy the single-command slot, or
   * the user can never issue a command while the stream is open.
   */
  subscribe?(emit: (event: AgentEvent) => void, signal: AbortSignal): void;
}
