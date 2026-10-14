import { createFileRoute, Link } from "@tanstack/react-router";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AgentPanel } from "@/components/command-center/AgentPanel";
import { OrchestratorStage } from "@/components/command-center/OrchestratorStage";
import {
  ActivityPanel,
  ResponsePanel,
  RosterPanel,
  SystemCorePanel,
  ThreadsPanel,
  TokenPanel,
} from "@/components/command-center/Panels";
import { isBusy } from "@/components/command-center/status";
import { useVoiceInput } from "@/hooks/use-voice-input";
import { demoSource } from "@/lib/agents/demo-source";
import { createLiveSource, resolveSourceUrl } from "@/lib/agents/live-source";
import { MODES, TOOL_COUNT, type ModeId } from "@/lib/agents/registry";
import { useCommandCenter } from "@/lib/agents/store";
import type { ConnectionState } from "@/lib/agents/types";
import {
  GraduationCap,
  MessageSquare,
  Mic,
  Rocket,
  Network,
  Radio,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Veronica" },
      {
        name: "description",
        content:
          "A voice-first AI assistant for your machine: mail, messages, files, code, learning and job search.",
      },
      { property: "og:title", content: "Veronica" },
      {
        property: "og:description",
        content: "Talk to Veronica. She handles your mail, files, code and job search.",
      },
      { property: "og:type", content: "website" },
    ],
  }),
  component: Home,
});

const SUGGESTIONS = [
  "check my mail and draft a reply",
  "find matching jobs on naukri",
  "teach me english pronunciation",
];

const MODE_ICON = { veronica: MessageSquare, teacher: GraduationCap, interviewer: Mic } as const;

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

function LinkChip({ connection }: { connection: ConnectionState }) {
  const map = {
    online: { label: "Live", color: "var(--signal)" },
    connecting: { label: "Linking", color: "var(--warn)" },
    offline: { label: "Simulated", color: "var(--warn)" },
  } as const;
  const { label, color } = map[connection];
  return (
    <span
      className="hud-mono flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[0.62rem] tracking-[0.14em]"
      style={{ color }}
    >
      <i
        className={`h-1.5 w-1.5 rounded-full ${connection !== "offline" ? "vc-breathe" : ""}`}
        style={{ background: color, boxShadow: `0 0 8px ${color}` }}
        aria-hidden
      />
      {label.toUpperCase()}
    </span>
  );
}

function Clock() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);
  return (
    <span className="hud-mono hidden text-[0.7rem] text-muted-foreground sm:block">
      {now ? now.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }) : "--:--"}
    </span>
  );
}

function Home() {
  const liveUrl = useMemo(() => resolveSourceUrl(), []);
  const source = useMemo(() => (liveUrl ? createLiveSource(liveUrl) : demoSource), [liveUrl]);

  const { state, agents, run, abort, busy } = useCommandCenter(source);
  const [selected, setSelected] = useState<string | null>(null);

  const submit = useCallback((text: string) => run(text), [run]);
  const voice = useVoiceInput(submit);

  const simulated = source.kind === "demo" || state.connection === "offline";
  const busyMode: ModeId | null =
    agents.find((a) => isBusy(a.status) && a.mode === "interviewer")?.mode ??
    agents.find((a) => isBusy(a.status) && a.mode === "teacher")?.mode ??
    (agents.some((a) => isBusy(a.status)) ? "veronica" : null);

  // The view follows whichever mode is working, and stays there when the work
  // ends so the Teacher squad doesn't vanish between turns. Tabs pin it too.
  const [activeMode, setActiveMode] = useState<ModeId>("veronica");
  useEffect(() => {
    if (busyMode) setActiveMode(busyMode);
  }, [busyMode]);
  const visibleAgents = useMemo(
    () =>
      // Teacher and Interviewer have their own tabs, so they only appear there.
      agents.filter((a) =>
        activeMode === "teacher"
          ? a.mode === "teacher"
          : !a.squad && (a.mode ?? "veronica") === activeMode,
      ),
    [agents, activeMode],
  );

  const selectedAgent = agents.find((a) => a.id === selected) ?? null;
  const live = agents.filter((a) => isBusy(a.status)).length;
  const retry = useCallback(() => {
    if (state.lastCommand) run(state.lastCommand);
  }, [run, state.lastCommand]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        voice.toggle();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [voice]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && busy && abort();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, abort]);

  const listening = state.core === "listening" && state.transcript;
  const statusColor =
    state.core === "error"
      ? "var(--destructive)"
      : state.core === "complete"
        ? "var(--signal)"
        : "var(--cyan)";

  return (
    <div className="relative flex min-h-screen w-full flex-col overflow-x-hidden bg-void text-foreground lg:h-screen lg:overflow-hidden">
      <div className="vc-stage-bg pointer-events-none absolute inset-0" aria-hidden />

      {/* ── Top bar ─────────────────────────────────────────────────────── */}
      <header className="relative z-10 flex h-16 shrink-0 items-start justify-between px-5 pt-3">
        <div className="flex items-center gap-3">
          <span className="hex-clip flex h-9 w-8 items-center justify-center bg-gradient-to-br from-[#4aa3ff] to-[#2f5bff] text-void">
            <Sparkles className="h-4 w-4" strokeWidth={2.4} />
          </span>
          <div className="leading-tight">
            <div className="font-display text-[1.05rem] font-semibold tracking-[0.18em]">
              VERONICA
            </div>
            <div className="text-[0.56rem] uppercase tracking-[0.2em] text-muted-foreground">
              Personal intelligence
            </div>
          </div>
        </div>

        <nav className="hidden items-start gap-9 md:flex" aria-label="Modes">
          {MODES.map((m) => {
            const Icon = MODE_ICON[m.id];
            return (
              <button
                type="button"
                key={m.id}
                className="mode-tab"
                aria-current={activeMode === m.id ? "true" : undefined}
                title={m.description}
                onClick={() => setActiveMode(m.id)}
              >
                <Icon className="h-3.5 w-3.5" />
                {m.label}
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-3">
          <Link
            to="/interview"
            className="hud-mono flex items-center gap-1.5 rounded-full border border-cyan/40 bg-cyan/[0.06] px-3 py-1 text-[0.62rem] tracking-[0.14em] text-cyan hover:bg-cyan/[0.12]"
          >
            <Mic className="h-3 w-3" />
            INTERVIEW STUDIO
          </Link>
          <Link
            to="/autopilot"
            className="hud-mono flex items-center gap-1.5 rounded-full border border-signal/40 bg-signal/[0.06] px-3 py-1 text-[0.62rem] tracking-[0.14em] text-signal hover:bg-signal/[0.12]"
          >
            <Rocket className="h-3 w-3" />
            AUTOPILOT
          </Link>
          <LinkChip connection={state.connection} />
          <Clock />
          <div className="hidden text-right leading-tight sm:block">
            <div className="text-[0.74rem]">{greeting()}</div>
            <div className="text-[0.56rem] uppercase tracking-[0.16em] text-muted-foreground">
              <kbd className="hud-mono">⌘K</kbd> to speak
            </div>
          </div>
        </div>
      </header>

      {/* ── Three-column body ───────────────────────────────────────────── */}
      <main className="relative z-10 grid min-h-0 flex-1 grid-cols-1 gap-3 px-4 pb-3 lg:grid-cols-[15rem_minmax(0,1fr)_17rem] 2xl:grid-cols-[17rem_minmax(0,1fr)_19rem]">
        <aside className="order-2 flex min-h-0 flex-col gap-3 lg:order-1" aria-label="System">
          <SystemCorePanel core={state.core} phase={state.phase} agents={agents} />
          <RosterPanel agents={visibleAgents} selectedId={selected} onSelect={setSelected} />
          <TokenPanel history={state.tokenHistory} />
        </aside>

        <section className="order-1 flex min-h-[34rem] min-w-0 flex-col lg:order-2 lg:min-h-0">
          {(listening || (busy && state.lastCommand)) && (
            <p className="truncate pt-2 text-center text-[0.8rem] text-muted-foreground">
              {listening ? (
                <span className="text-foreground">
                  {state.transcript}
                  <span className="vc-caret" aria-hidden />
                </span>
              ) : (
                <>“{state.lastCommand}”</>
              )}
            </p>
          )}

          <div className="min-h-0 flex-1">
            <OrchestratorStage
              agents={visibleAgents}
              core={state.core}
              level={state.level}
              phase={state.phase}
              selectedId={selected}
              onSelect={setSelected}
            />
          </div>

          <div className="mx-auto flex items-center gap-3 rounded-full border border-white/10 bg-black/30 px-4 py-1.5 backdrop-blur">
            <ShieldCheck className="h-3.5 w-3.5" style={{ color: statusColor }} />
            <span className="text-[0.6rem] uppercase tracking-[0.18em] text-muted-foreground">
              System status
            </span>
            <span
              className="hud-mono text-[0.68rem] font-medium uppercase tracking-[0.14em]"
              style={{ color: statusColor }}
            >
              {busy ? `Working · ${live} active` : state.core === "error" ? "Attention" : "Ready"}
            </span>
            <span className="flex gap-1" aria-hidden>
              {[0, 1, 2].map((i) => (
                <i
                  key={i}
                  className={`h-1.5 w-1.5 rounded-full ${busy ? "vc-breathe" : ""}`}
                  style={{
                    background: statusColor,
                    opacity: busy ? undefined : 0.5,
                    animationDelay: `${i * 200}ms`,
                  }}
                />
              ))}
            </span>
          </div>

          {simulated && (
            <p className="mt-2 text-center font-tech text-[0.58rem] tracking-[0.14em] text-warn/60">
              SIMULATED — START THE VERONICA RUNTIME FOR LIVE EXECUTION
            </p>
          )}
        </section>

        <aside className="order-3 flex min-h-0 flex-col gap-3" aria-label="Activity">
          <ThreadsPanel threads={state.threads} />
          <ActivityPanel timeline={state.timeline} />
          <ResponsePanel
            agents={agents}
            busy={busy}
            result={state.result}
            artifact={state.artifact}
            error={state.error}
            suggestions={SUGGESTIONS}
            onSelect={setSelected}
            onAction={submit}
            onRetry={retry}
          />
        </aside>
      </main>

      {/* ── Capability strip ────────────────────────────────────────────── */}
      <footer className="relative z-10 hidden shrink-0 px-4 pb-3 max-lg:block [@media(min-height:780px)]:block">
        <div className="hud grid grid-cols-2 gap-y-3 px-2 py-3 md:grid-cols-5">
          {[
            { icon: Mic, title: "Voice input", sub: "Hands-free commands" },
            { icon: Network, title: `${agents.length} agents`, sub: "Specialised & orchestrated" },
            { icon: Wrench, title: `${TOOL_COUNT} tools`, sub: "Mail, files, code, web" },
            {
              icon: Radio,
              title: state.connection === "online" ? "Live link" : "Simulated link",
              sub: state.connection === "online" ? "Streaming from runtime" : "Demo events only",
            },
            { icon: ShieldCheck, title: "Runs locally", sub: "Your machine, your data" },
          ].map(({ icon: Icon, title, sub }) => (
            <div key={title} className="cap-item flex items-center gap-3 px-4">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[oklch(0.6_0.2_255_/_14%)] text-cyan shadow-[inset_0_0_0_1px_oklch(0.7_0.15_240_/_25%)]">
                <Icon className="h-4 w-4" />
              </span>
              <span className="min-w-0 leading-tight">
                <span className="block truncate text-[0.72rem] font-semibold uppercase tracking-[0.1em]">
                  {title}
                </span>
                <span className="block truncate text-[0.62rem] text-muted-foreground">{sub}</span>
              </span>
            </div>
          ))}
        </div>
      </footer>

      <AgentPanel agent={selectedAgent} onClose={() => setSelected(null)} />
    </div>
  );
}
