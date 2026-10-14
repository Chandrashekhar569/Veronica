import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  CheckCircle2,
  Circle,
  ExternalLink,
  Lightbulb,
  Loader2,
  Mic,
  MicOff,
  Radar,
  Send,
  SkipForward,
  Square,
  Timer,
  User,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, scoreColor, type Session, type Turn } from "@/lib/interview/api";
import { Report } from "./Report";
import {
  ActivityFeed,
  Btn,
  Chip,
  ErrorNote,
  HudPanel,
  RichText,
  Spinner,
  fmtTime,
  speak,
  stopSpeaking,
  useDictation,
} from "./shared";

const ORIGIN_META = {
  real: { label: "Real question", color: "var(--signal)" },
  resume: { label: "From your CV", color: "var(--violet)" },
  generated: { label: "Tailored", color: "var(--cyan)" },
  "follow-up": { label: "Follow-up", color: "var(--warn)" },
} as const;

export function Room({ id, onExit }: { id: string; onExit: () => void }) {
  const qc = useQueryClient();
  const { data: s, error } = useQuery({
    queryKey: ["iv-session", id],
    queryFn: () => api.session(id),
    refetchInterval: (q) => {
      const d = q.state.data;
      return !d || d.busy || d.status === "preparing" ? 1500 : false;
    },
  });

  if (error && !s) return <ErrorNote error={error} />;
  if (!s) return <Spinner label="Loading interview…" />;
  if (s.status === "completed" && s.report)
    return (
      <Report
        session={s}
        onRefresh={() => qc.invalidateQueries({ queryKey: ["iv-session", id] })}
      />
    );
  if (s.status === "completed" && !s.report && !s.busy)
    return <ReportFailed s={s} onRetried={(next) => qc.setQueryData(["iv-session", id], next)} />;
  if (s.status === "preparing") return <Preparing s={s} />;
  if (s.status === "error")
    return (
      <div className="space-y-3">
        <ErrorNote error={s.error ?? "Preparation failed"} />
        <Btn onClick={onExit}>Back</Btn>
      </div>
    );
  return <Live s={s} />;
}

function ReportFailed({ s, onRetried }: { s: Session; onRetried: (next: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const retry = async () => {
    setBusy(true);
    setError(null);
    try {
      onRetried(await api.end(s.id));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="hud mx-auto max-w-2xl space-y-3 p-5">
      <h2 className="font-display tracking-wider">The report could not be written</h2>
      <p className="text-sm text-muted-foreground">
        Your {s.turns.length} answers and their scores are saved. This is usually a temporary AI
        provider problem.
      </p>
      <ErrorNote error={error ?? s.error} />
      <Btn variant="primary" onClick={retry} disabled={busy}>
        {busy ? "Retrying…" : "Retry report"}
      </Btn>
    </div>
  );
}

/* ── Preparing: the research → resume → planner pipeline ──────────────────── */

function Preparing({ s }: { s: Session }) {
  const seen = new Set(s.activity.map((a) => a.agent));
  const last = s.activity.at(-1)?.agent;
  const steps = [
    {
      id: "researcher",
      label: "Researcher",
      desc: "Finding real reported questions online",
      on: s.config.use_web,
    },
    {
      id: "resume",
      label: "Resume analyst",
      desc: "Reading your CV and profile",
      on: s.config.use_resume,
    },
    { id: "planner", label: "Planner", desc: "Designing your interview loop", on: true },
  ].filter((x) => x.on);
  return (
    <div className="mx-auto grid max-w-4xl gap-3 md:grid-cols-[18rem_minmax(0,1fr)]">
      <HudPanel title="Agents" icon={<Radar className="h-3.5 w-3.5" />}>
        <ol className="space-y-3">
          {steps.map((st) => {
            const active = last === st.id;
            const done = seen.has(st.id) && !active;
            return (
              <li key={st.id} className="flex gap-3">
                {done ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 text-signal" />
                ) : active ? (
                  <Loader2 className="mt-0.5 h-4 w-4 animate-spin text-cyan" />
                ) : (
                  <Circle className="mt-0.5 h-4 w-4 text-muted-foreground/50" />
                )}
                <div>
                  <div className={`text-sm ${active ? "text-cyan" : ""}`}>{st.label}</div>
                  <div className="text-[0.72rem] text-muted-foreground">{st.desc}</div>
                </div>
              </li>
            );
          })}
        </ol>
        <p className="mt-4 text-[0.72rem] text-muted-foreground">
          Web research takes 30–90 seconds the first time; results are cached for a week.
        </p>
      </HudPanel>
      <HudPanel title="Live activity" bodyClass="max-h-[60vh] overflow-auto">
        <ActivityFeed items={s.activity} max={30} />
      </HudPanel>
    </div>
  );
}

/* ── Live interview ───────────────────────────────────────────────────────── */

function Live({ s }: { s: Session }) {
  const qc = useQueryClient();
  const [answer, setAnswer] = useState("");
  const [voiceOn, setVoiceOn] = useState(true);
  const [hint, setHint] = useState<string | null>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const startRef = useRef(Date.now());
  const transcriptRef = useRef<HTMLDivElement>(null);

  const q = s.current;
  const qKey = q ? `${q.plan_id}:${q.is_followup}:${q.question}` : "";
  const practice = s.config.mode === "practice";
  const busy = Boolean(s.busy) || Boolean(pending);

  const dictation = useDictation(
    useCallback((text: string) => setAnswer((a) => (a ? `${a.trimEnd()} ${text}` : text)), []),
  );

  // New question: reset timer + hint, read it aloud with the interviewer's acknowledgement.
  const lastTurn = s.turns.at(-1);
  useEffect(() => {
    if (!q) return;
    startRef.current = Date.now();
    setElapsed(0);
    setHint(null);
    const ack = lastTurn?.evaluation?.acknowledgement;
    const lead = s.turns.length === 0 ? s.intro : ack;
    speak(`${lead ? lead + " " : ""}${q.question}`, voiceOn);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qKey]);

  useEffect(() => {
    if (!q || busy) return;
    const t = setInterval(() => setElapsed((Date.now() - startRef.current) / 1000), 500);
    return () => clearInterval(t);
  }, [q, busy]);

  // Scoring failed server-side: put the kept answer back instead of losing it.
  const restored = useRef<string | null>(null);
  useEffect(() => {
    if (s.draft && s.draft !== restored.current) {
      restored.current = s.draft;
      setAnswer((a) => a || s.draft || "");
    }
  }, [s.draft]);

  useEffect(() => () => stopSpeaking(), []);
  useEffect(() => {
    transcriptRef.current?.scrollTo({
      top: transcriptRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [s.turns.length, qKey]);

  const refresh = (next: Session) => qc.setQueryData(["iv-session", s.id], next);

  const run = async (label: string, fn: () => Promise<void>) => {
    setPending(label);
    setActionError(null);
    try {
      await fn();
    } catch (e) {
      setActionError(e);
    } finally {
      setPending(null);
    }
  };

  const submit = () =>
    run("answer", async () => {
      dictation.stop();
      stopSpeaking();
      const next = await api.answer(
        s.id,
        answer,
        Math.round((Date.now() - startRef.current) / 1000),
      );
      setAnswer("");
      refresh(next);
    });

  const remaining = s.config.time_per_question - elapsed;
  const answered = s.turns.filter((t) => !t.is_followup).length;
  const progress = s.plan.length ? Math.min(100, (answered / s.plan.length) * 100) : 0;

  const onKey = (e: React.KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && answer.trim() && !busy) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="flex min-h-0 flex-col gap-3">
        {/* Progress */}
        <div className="flex items-center gap-3">
          <div
            className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]"
            role="progressbar"
            aria-valuenow={Math.round(progress)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <div
              className="h-full bg-gradient-to-r from-cyan to-violet transition-all"
              style={{ width: `${progress}%` }}
            />
          </div>
          <span className="hud-mono text-[0.72rem] text-muted-foreground">
            {Math.min(answered + 1, s.plan.length)}/{s.plan.length}
          </span>
        </div>

        {/* Transcript */}
        <div ref={transcriptRef} className="hud max-h-[46vh] min-h-48 space-y-4 overflow-auto p-4">
          {s.intro && <Bubble who="interviewer" text={s.intro} />}
          {s.turns.map((t, i) => (
            <TurnView key={i} t={t} practice={practice} />
          ))}
          {s.busy === "evaluating" && (
            <div className="pl-9">
              <Spinner label="Interviewer is reviewing your answer…" />
            </div>
          )}
          {s.busy === "reporting" && (
            <div className="pl-9">
              <Spinner label="Coach is writing your report…" />
            </div>
          )}
        </div>

        {/* Current question + answer box */}
        {q && !s.busy && (
          <section className="hud space-y-3 p-4" aria-label="Current question">
            <div className="flex flex-wrap items-center gap-2">
              <Chip color="var(--cyan)">{s.round_labels[q.round] ?? q.round}</Chip>
              <Chip color={ORIGIN_META[q.origin].color}>{ORIGIN_META[q.origin].label}</Chip>
              <Chip>{q.difficulty}</Chip>
              {q.source_url && (
                <a
                  href={q.source_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 text-[0.68rem] text-muted-foreground hover:text-cyan"
                >
                  source <ExternalLink className="h-3 w-3" />
                </a>
              )}
              <span
                className="hud-mono ml-auto flex items-center gap-1 text-sm"
                style={{
                  color:
                    remaining < 0
                      ? "var(--destructive)"
                      : remaining < 30
                        ? "var(--warn)"
                        : "var(--muted-foreground)",
                }}
              >
                <Timer className="h-3.5 w-3.5" /> {fmtTime(remaining)}
              </span>
            </div>
            <p className="text-lg leading-relaxed">{q.question}</p>
            {hint && (
              <p className="flex gap-2 rounded-md border border-warn/30 bg-warn/[0.06] px-3 py-2 text-sm text-warn">
                <Lightbulb className="mt-0.5 h-4 w-4 shrink-0" /> {hint}
              </p>
            )}
            <div className="relative">
              <textarea
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
                onKeyDown={onKey}
                aria-label="Your answer"
                placeholder={
                  dictation.supported
                    ? "Speak with the mic or type your answer…  (Ctrl+Enter to submit)"
                    : "Type your answer…  (Ctrl+Enter to submit)"
                }
                className="min-h-36 w-full rounded-lg border border-white/12 bg-black/30 p-3 text-[0.95rem] leading-relaxed focus:border-cyan/60 focus:outline-none focus:ring-2 focus:ring-ring/40"
              />
              {dictation.interim && (
                <p className="pointer-events-none absolute bottom-2 left-3 right-3 truncate text-sm italic text-cyan/80">
                  {dictation.interim}
                </p>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {dictation.supported && (
                <Btn
                  onClick={dictation.toggle}
                  aria-pressed={dictation.listening}
                  className={dictation.listening ? "border-destructive/60 text-destructive" : ""}
                >
                  {dictation.listening ? (
                    <MicOff className="h-4 w-4" />
                  ) : (
                    <Mic className="h-4 w-4" />
                  )}
                  {dictation.listening ? "Stop mic" : "Answer by voice"}
                </Btn>
              )}
              <Btn
                disabled={busy}
                onClick={() =>
                  run("hint", async () => {
                    setHint((await api.hint(s.id)).hint);
                  })
                }
              >
                <Lightbulb className="h-4 w-4" /> {pending === "hint" ? "…" : "Hint"}
              </Btn>
              <Btn
                disabled={busy}
                onClick={() =>
                  run("skip", async () => {
                    refresh(await api.skip(s.id));
                  })
                }
              >
                <SkipForward className="h-4 w-4" /> Skip
              </Btn>
              <span className="hud-mono ml-auto text-[0.7rem] text-muted-foreground">
                {answer.trim() ? answer.trim().split(/\s+/).length : 0} words
              </span>
              <Btn variant="primary" disabled={busy || !answer.trim()} onClick={submit}>
                <Send className="h-4 w-4" /> {pending === "answer" ? "Sending…" : "Submit answer"}
              </Btn>
            </div>
            <ErrorNote error={actionError} />
          </section>
        )}
      </div>

      {/* Side rail */}
      <aside className="flex min-h-0 flex-col gap-3">
        <HudPanel title="Session" bodyClass="space-y-2 text-sm">
          <div className="font-medium">
            {s.config.company || "General"} · {s.config.role}
          </div>
          <div className="flex flex-wrap gap-1.5">
            <Chip>{s.config.level}</Chip>
            <Chip color="var(--violet)">{s.config.persona}</Chip>
            <Chip color={practice ? "var(--signal)" : "var(--warn)"}>
              {practice ? "practice" : "real"}
            </Chip>
          </div>
          <div className="flex gap-2 pt-1">
            <Btn
              onClick={() => {
                setVoiceOn((v) => !v);
                stopSpeaking();
              }}
              aria-pressed={voiceOn}
              title="Read questions aloud"
            >
              {voiceOn ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}
            </Btn>
            <Btn
              variant="danger"
              disabled={busy || s.turns.length === 0}
              className="flex-1"
              onClick={() =>
                confirm("End the interview now and get your report?") &&
                run("end", async () => {
                  refresh(await api.end(s.id));
                })
              }
            >
              <Square className="h-3.5 w-3.5" /> End & get report
            </Btn>
          </div>
        </HudPanel>

        {s.research?.company_brief && (
          <HudPanel title="Company intel" bodyClass="space-y-2 text-[0.8rem] text-foreground/85">
            <p>{s.research.company_brief}</p>
            {s.research.process.length > 0 && (
              <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
                {s.research.process.slice(0, 5).map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            )}
          </HudPanel>
        )}

        <HudPanel title="Agent activity" bodyClass="max-h-72 overflow-auto">
          <ActivityFeed items={s.activity} max={14} />
        </HudPanel>
      </aside>
    </div>
  );
}

function Bubble({
  who,
  text,
  children,
}: {
  who: "interviewer" | "you";
  text?: string;
  children?: React.ReactNode;
}) {
  const me = who === "you";
  return (
    <div className={`flex gap-2.5 ${me ? "flex-row-reverse" : ""}`}>
      <span
        className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${me ? "bg-violet/20 text-violet" : "bg-cyan/15 text-cyan"}`}
      >
        {me ? <User className="h-3.5 w-3.5" /> : <Bot className="h-3.5 w-3.5" />}
      </span>
      <div
        className={`max-w-[85%] rounded-xl px-3.5 py-2.5 text-[0.9rem] leading-relaxed ${me ? "bg-violet/[0.08] border border-violet/20" : "bg-white/[0.04] border border-white/10"}`}
      >
        {text}
        {children}
      </div>
    </div>
  );
}

function TurnView({ t, practice }: { t: Turn; practice: boolean }) {
  const ev = t.evaluation;
  const showFeedback = practice && ev && !ev.hidden && ev.overall != null;
  return (
    <>
      <Bubble who="interviewer">
        {t.is_followup && (
          <span className="mr-1.5 text-[0.68rem] uppercase tracking-wider text-warn">
            Follow-up
          </span>
        )}
        {t.question}
      </Bubble>
      <Bubble who="you">
        {t.skipped ? <em className="text-muted-foreground">Skipped</em> : t.answer}
      </Bubble>
      {showFeedback && <Feedback t={t} />}
      {ev?.acknowledgement && !showFeedback && !t.skipped && (
        <p className="pl-9 text-[0.82rem] italic text-muted-foreground">“{ev.acknowledgement}”</p>
      )}
    </>
  );
}

function Feedback({ t }: { t: Turn }) {
  const ev = t.evaluation!;
  const [open, setOpen] = useState(false);
  const color = scoreColor(ev.overall);
  const dims = useMemo(() => Object.entries(ev.scores ?? {}), [ev.scores]);
  return (
    <div
      className="ml-9 rounded-lg border p-3"
      style={{ borderColor: `color-mix(in oklch, ${color} 35%, transparent)` }}
    >
      <div className="flex flex-wrap items-center gap-3">
        <span className="hud-mono text-xl font-semibold" style={{ color }}>
          {ev.overall}
        </span>
        <span className="text-[0.7rem] uppercase tracking-widest" style={{ color }}>
          {ev.verdict}
        </span>
        <div className="flex flex-wrap gap-2 text-[0.68rem] text-muted-foreground">
          {dims.map(([d, v]) => (
            <span key={d}>
              {d} <b className="hud-mono text-foreground">{v}</b>
            </span>
          ))}
        </div>
        <button
          type="button"
          className="ml-auto text-[0.72rem] text-cyan hover:underline"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
        >
          {open ? "Hide model answer" : "Show model answer"}
        </button>
      </div>
      {ev.gaps && ev.gaps.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[0.8rem] text-foreground/85">
          {ev.gaps.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      )}
      {ev.tip && <p className="mt-2 text-[0.8rem] text-signal">Tip: {ev.tip}</p>}
      {open && ev.ideal_answer && (
        <p className="mt-2 whitespace-pre-wrap rounded-md bg-black/30 p-2.5 text-[0.82rem] leading-relaxed">
          <RichText text={ev.ideal_answer} />
        </p>
      )}
    </div>
  );
}
