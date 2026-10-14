import {
  Activity,
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  Flame,
  Info,
  Mail,
  Sparkles,
  Users,
  Youtube,
  Zap,
} from "lucide-react";
import type { ReactNode } from "react";
import type {
  AgentState,
  Artifact,
  CoreState,
  TaskError,
  TaskResult,
  Threads,
  TimelineEvent,
  TokenHistoryPoint,
} from "@/lib/agents/types";
import { AIError } from "./AIResponse";
import { colorFor } from "./agent-colors";
import { getAgentIcon } from "./agent-icons";
import { ResultCard } from "./ResultCard";
import { STATUS_META, clock, isBusy } from "./status";
import { ThoughtTrace } from "./ThoughtTrace";

export function HudPanel({
  title,
  icon,
  right,
  children,
  className = "",
  bodyClass = "",
}: {
  title: string;
  icon?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClass?: string;
}) {
  return (
    <section className={`hud flex min-h-0 flex-col ${className}`}>
      <header className="flex items-center justify-between px-3.5 pb-2 pt-3">
        <h2 className="hud-title flex items-center gap-2">
          {icon && <span className="text-cyan">{icon}</span>}
          {title}
        </h2>
        {right}
      </header>
      <div className={`min-h-0 flex-1 px-3.5 pb-3.5 ${bodyClass}`}>{children}</div>
    </section>
  );
}

/* ── System core ───────────────────────────────────────────────────────── */

const CORE_META: Record<CoreState, { label: string; color: string }> = {
  idle: { label: "Standby", color: "var(--cyan)" },
  listening: { label: "Listening", color: "var(--cyan)" },
  thinking: { label: "Thinking", color: "var(--violet)" },
  executing: { label: "Executing", color: "var(--cyan)" },
  complete: { label: "Complete", color: "var(--signal)" },
  error: { label: "Fault", color: "var(--destructive)" },
};

export function SystemCorePanel({
  core,
  phase,
  agents,
}: {
  core: CoreState;
  phase: string;
  agents: AgentState[];
}) {
  const meta = CORE_META[core];
  const engaged = agents.filter((a) => a.status !== "idle").length;
  const live = agents.filter((a) => isBusy(a.status)).length;

  return (
    <HudPanel title="System core" icon={<Zap className="h-3.5 w-3.5" />}>
      <div
        className="hud-mono text-[1.7rem] font-semibold uppercase leading-none tracking-[0.06em]"
        style={{ color: meta.color, textShadow: `0 0 22px ${meta.color}` }}
      >
        {meta.label}
      </div>
      <p className="mt-1.5 truncate text-[0.72rem] text-muted-foreground">{phase}</p>

      {/* One bar per agent: an at-a-glance equaliser of who is working. */}
      <div className="mt-3.5 flex h-11 items-end gap-1" aria-hidden>
        {agents.map((a) => {
          const c = colorFor(a.id);
          const busy = isBusy(a.status);
          const pct = busy ? 100 : a.status === "complete" ? 56 : a.status === "error" ? 70 : 14;
          return (
            <span
              key={a.id}
              className="flex-1 rounded-[2px] transition-[height,opacity] duration-500"
              style={{
                height: `${pct}%`,
                background: `linear-gradient(to top, ${c.hex}55, ${c.hex})`,
                opacity: a.status === "idle" ? 0.35 : 1,
                boxShadow: busy ? `0 0 10px ${c.hex}` : undefined,
              }}
            />
          );
        })}
      </div>

      <dl className="mt-3 space-y-1.5 border-t border-white/[0.06] pt-2.5 text-[0.72rem]">
        <Row label="Working now" value={`${live}`} accent={live ? "var(--cyan)" : undefined} />
        <Row label="Engaged this run" value={`${engaged} / ${agents.length}`} />
      </dl>
    </HudPanel>
  );
}

function Row({ label, value, accent }: { label: string; value: string; accent?: string | undefined }) {
  return (
    <div className="flex items-baseline justify-between">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="hud-mono text-[0.78rem] text-foreground" style={accent ? { color: accent } : undefined}>
        {value}
      </dd>
    </div>
  );
}

/* ── Agent roster ──────────────────────────────────────────────────────── */

export function RosterPanel({
  agents,
  selectedId,
  onSelect,
}: {
  agents: AgentState[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <HudPanel
      title="Agent roster"
      icon={<Users className="h-3.5 w-3.5" />}
      className="flex-1"
      bodyClass="overflow-y-auto"
      right={
        <span className="hud-mono text-[0.6rem] text-muted-foreground">{agents.length} online</span>
      }
    >
      <ul className="-mx-1.5 flex flex-col">
        {agents.map((a) => {
          const Icon = getAgentIcon(a.id);
          const meta = STATUS_META[a.status];
          const live = isBusy(a.status);
          return (
            <li key={a.id}>
              <button
                type="button"
                onClick={() => onSelect(a.id)}
                aria-current={selectedId === a.id ? "true" : undefined}
                className="tone-row flex w-full items-center gap-2.5 rounded-md px-1.5 py-[0.24rem] text-left"
              >
                <Icon className="h-[1.05rem] w-[1.05rem] shrink-0" aria-hidden />
                <span className="min-w-0 flex-1 truncate text-[0.76rem] text-foreground/90">
                  {a.name}
                </span>
                <span
                  className="hud-mono text-[0.58rem] tracking-[0.12em]"
                  style={{ color: a.status === "idle" ? "oklch(0.6 0.03 250)" : meta.color }}
                >
                  {meta.label}
                </span>
                <i
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${live ? "vc-breathe" : ""}`}
                  style={{
                    background: meta.color,
                    boxShadow: live ? `0 0 8px ${meta.color}` : undefined,
                    opacity: a.status === "idle" ? 0.4 : 1,
                  }}
                  aria-hidden
                />
              </button>
            </li>
          );
        })}
      </ul>
    </HudPanel>
  );
}

/* ── Token flow ────────────────────────────────────────────────────────── */

export function TokenPanel({ history }: { history: TokenHistoryPoint[] }) {
  const W = 240;
  const H = 74;
  const last = history.at(-1);
  const max = Math.max(1, ...history.map((p) => Math.max(p.input, p.output)));
  const line = (pick: (p: TokenHistoryPoint) => number) =>
    history
      .map((p, i) => {
        const x = (i / Math.max(1, history.length - 1)) * W;
        const y = H - 4 - (pick(p) / max) * (H - 12);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
  const has = history.length >= 2;

  return (
    <HudPanel title="Token flow" icon={<Activity className="h-3.5 w-3.5" />}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="none"
        className="h-[3.6rem] w-full"
        role="img"
        aria-label="Token usage over the current session"
      >
        <defs>
          <linearGradient id="tk-in" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#3b8bff" stopOpacity=".38" />
            <stop offset="1" stopColor="#3b8bff" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75].map((g) => (
          <line
            key={g}
            x1="0"
            x2={W}
            y1={H * g}
            y2={H * g}
            stroke="white"
            strokeOpacity=".06"
            strokeDasharray="2 4"
          />
        ))}
        {has ? (
          <>
            <polygon points={`0,${H} ${line((p) => p.input)} ${W},${H}`} fill="url(#tk-in)" />
            <polyline
              points={line((p) => p.input)}
              fill="none"
              stroke="#4d9bff"
              strokeWidth="1.6"
              vectorEffect="non-scaling-stroke"
            />
            <polyline
              points={line((p) => p.output)}
              fill="none"
              stroke="#ff9a3c"
              strokeWidth="1.6"
              vectorEffect="non-scaling-stroke"
            />
          </>
        ) : (
          <line
            x1="0"
            x2={W}
            y1={H - 6}
            y2={H - 6}
            stroke="#4d9bff"
            strokeOpacity=".4"
            strokeDasharray="3 5"
          />
        )}
      </svg>
      <div className="mt-2 grid grid-cols-2 gap-3">
        <Stat label="Input" value={last?.input} color="#4d9bff" />
        <Stat label="Output" value={last?.output} color="#ff9a3c" />
      </div>
    </HudPanel>
  );
}

function Stat({ label, value, color }: { label: string; value: number | undefined; color: string }) {
  return (
    <div>
      <div className="flex items-center gap-1.5 text-[0.6rem] uppercase tracking-[0.14em] text-muted-foreground">
        <i className="h-1.5 w-3 rounded-sm" style={{ background: color }} aria-hidden />
        {label}
      </div>
      <div className="hud-mono mt-0.5 text-[1.05rem] font-medium" style={{ color }}>
        {value != null ? value.toLocaleString() : "—"}
      </div>
    </div>
  );
}

/* ── Threads: learning streak gauge, jobs, inbox ───────────────────────── */

const ARC = Math.PI * 56;

export function ThreadsPanel({ threads }: { threads: Threads }) {
  const { english, jobs, inbox, shorts } = threads;
  const empty = !english && !jobs && !inbox && !shorts;
  const pct = english
    ? Math.min(1, english.xp / Math.max(1, english.xp + english.xpToNext))
    : 0;

  return (
    <HudPanel title="Threads" icon={<Flame className="h-3.5 w-3.5" />}>
      {empty ? (
        <p className="rounded-lg border border-dashed border-white/10 px-3 py-5 text-center text-[0.7rem] leading-relaxed text-muted-foreground">
          Not reporting yet.
          <br />
          Start the Veronica runtime to see your streak, jobs and inbox.
        </p>
      ) : (
        <>
          {english && (
            <div className="relative mx-auto w-[9.5rem]">
              <svg viewBox="0 0 140 84" className="w-full" role="img" aria-label="English XP progress">
                <defs>
                  <linearGradient id="gauge" x1="0" x2="1">
                    <stop offset="0" stopColor="#2f8bff" />
                    <stop offset="0.55" stopColor="#7a6bff" />
                    <stop offset="1" stopColor="#ff8a2a" />
                  </linearGradient>
                </defs>
                <path
                  d="M14 72 A56 56 0 0 1 126 72"
                  fill="none"
                  stroke="white"
                  strokeOpacity=".08"
                  strokeWidth="9"
                  strokeLinecap="round"
                />
                <path
                  d="M14 72 A56 56 0 0 1 126 72"
                  fill="none"
                  stroke="url(#gauge)"
                  strokeWidth="9"
                  strokeLinecap="round"
                  strokeDasharray={`${pct * ARC} ${ARC}`}
                  style={{ transition: "stroke-dasharray 900ms cubic-bezier(0.16,1,0.3,1)", filter: "drop-shadow(0 0 6px #4d8bff88)" }}
                />
              </svg>
              <div className="absolute inset-x-0 bottom-0 text-center">
                <div className="hud-mono text-[1.6rem] font-semibold leading-none">
                  {english.streakDays}
                </div>
                <div className="mt-1 text-[0.58rem] uppercase tracking-[0.16em]" style={{ color: "var(--warn)" }}>
                  day streak
                </div>
              </div>
            </div>
          )}
          <dl className="mt-3 space-y-2 border-t border-white/[0.06] pt-3 text-[0.72rem]">
            {english && (
              <Row
                label="English XP"
                value={`${english.xp} / ${english.xp + english.xpToNext} · ${english.level}`}
              />
            )}
            {jobs && (
              <div className="flex items-baseline justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground">
                  <Briefcase className="h-3 w-3" /> Jobs applied
                </dt>
                <dd className="hud-mono text-[0.78rem]">
                  {jobs.applied}
                  {jobs.newMatches > 0 && (
                    <span className="ml-2 text-[0.66rem]" style={{ color: "var(--signal)" }}>
                      +{jobs.newMatches} new
                    </span>
                  )}
                </dd>
              </div>
            )}
            {inbox && (
              <div className="flex items-baseline justify-between">
                <dt className="flex items-center gap-1.5 text-muted-foreground">
                  <Mail className="h-3 w-3" /> Needs reply
                </dt>
                <dd className="hud-mono text-[0.78rem]" style={{ color: inbox.needsReply ? "var(--warn)" : undefined }}>
                  {inbox.needsReply}
                </dd>
              </div>
            )}
            {shorts && <ShortsRow shorts={shorts} />}
          </dl>
        </>
      )}
    </HudPanel>
  );
}

const SHORTS_STATUS: Record<NonNullable<Threads["shorts"]>["status"], { label: string; color?: string }> = {
  idle: { label: "Not yet today" },
  running: { label: "Making…", color: "var(--cyan)" },
  uploaded: { label: "Posted today", color: "var(--signal)" },
  failed: { label: "Failed", color: "var(--destructive)" },
  needs_user: { label: "Sign in needed", color: "var(--warn)" },
  interrupted: { label: "Paused", color: "var(--warn)" },
  waiting_video: { label: "Video queued", color: "var(--cyan)" },
  off: { label: "Off" },
};

function ShortsRow({ shorts }: { shorts: NonNullable<Threads["shorts"]> }) {
  const meta = SHORTS_STATUS[shorts.status] ?? SHORTS_STATUS.idle;
  const detail = shorts.status === "running" ? shorts.step : shorts.problem;
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <dt className="flex items-center gap-1.5 text-muted-foreground">
          <Youtube className="h-3 w-3" /> Daily Short
        </dt>
        <dd className="hud-mono text-[0.78rem]" style={{ color: meta.color }}>
          {shorts.status === "uploaded" && shorts.url ? (
            <a href={shorts.url} target="_blank" rel="noreferrer" className="underline-offset-2 hover:underline">
              {meta.label}
            </a>
          ) : (
            meta.label
          )}
        </dd>
      </div>
      {detail && (
        <p className="mt-0.5 truncate text-[0.64rem] text-muted-foreground" title={detail}>
          {detail}
        </p>
      )}
      <p className="text-[0.6rem] text-muted-foreground/70">{shorts.posted} posted in total</p>
    </div>
  );
}

/* ── Live activity ─────────────────────────────────────────────────────── */

const TONE: Record<TimelineEvent["tone"], { color: string; icon: ReactNode }> = {
  info: { color: "var(--cyan)", icon: <Info className="h-3.5 w-3.5" /> },
  agent: { color: "var(--violet)", icon: <Sparkles className="h-3.5 w-3.5" /> },
  success: { color: "var(--signal)", icon: <CheckCircle2 className="h-3.5 w-3.5" /> },
  error: { color: "var(--destructive)", icon: <AlertTriangle className="h-3.5 w-3.5" /> },
};

export function ActivityPanel({ timeline }: { timeline: TimelineEvent[] }) {
  const rows = [...timeline].reverse().slice(0, 7);
  return (
    <HudPanel
      title="Live activity"
      icon={<Activity className="h-3.5 w-3.5" />}
      className="min-h-[9rem]"
      bodyClass="overflow-y-auto"
    >
      {rows.length === 0 ? (
        <p className="py-4 text-center text-[0.7rem] text-muted-foreground">
          Nothing yet — events appear here as agents work.
        </p>
      ) : (
        <ul className="-mx-1.5 flex flex-col">
          {rows.map((e, i) => {
            const tone = TONE[e.tone];
            return (
              <li
                key={e.id}
                className={`tone-row flex items-center gap-2.5 rounded-md px-1.5 py-[0.38rem] ${i === 0 ? "vc-in" : ""}`}
              >
                <span
                  className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md"
                  style={{
                    color: tone.color,
                    background: `color-mix(in oklch, ${tone.color} 14%, transparent)`,
                  }}
                >
                  {tone.icon}
                </span>
                <span className="min-w-0 flex-1 truncate text-[0.74rem] text-foreground/90">
                  {e.label}
                </span>
                <span className="hud-mono shrink-0 text-[0.58rem] text-muted-foreground">
                  {clock(e.at)}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </HudPanel>
  );
}

/* ── Response ──────────────────────────────────────────────────────────── */

export function ResponsePanel({
  agents,
  busy,
  result,
  artifact,
  error,
  suggestions,
  onSelect,
  onAction,
  onRetry,
}: {
  agents: AgentState[];
  busy: boolean;
  result: TaskResult | null;
  artifact: Artifact | null;
  error: TaskError | null;
  suggestions: string[];
  onSelect: (id: string) => void;
  onAction: (text: string) => void;
  onRetry: () => void;
}) {
  const engaged = agents.some((a) => a.status !== "idle");
  const showError = !busy && error !== null;
  const showResult = !busy && result !== null;

  return (
    <HudPanel
      title={showError ? "Needs attention" : showResult ? "Response" : busy ? "Working" : "Try saying"}
      icon={<Sparkles className="h-3.5 w-3.5" />}
      className="flex-1"
      bodyClass="overflow-y-auto"
    >
      {showError ? (
        <AIError error={error!} onRetry={onRetry} />
      ) : showResult ? (
        <ResultCard result={result!} artifact={artifact} onAction={onAction} />
      ) : busy || engaged ? (
        <ThoughtTrace agents={agents} onSelect={onSelect} />
      ) : (
        <div className="flex flex-col gap-2">
          {suggestions.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => onAction(s)}
              className="suggestion rounded-lg px-3 py-2 text-left text-[0.74rem]"
            >
              “{s}”
            </button>
          ))}
        </div>
      )}
    </HudPanel>
  );
}
