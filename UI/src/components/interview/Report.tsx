import {
  BookOpen,
  CalendarDays,
  ChevronDown,
  Download,
  ExternalLink,
  Globe,
  Printer,
  Sparkles,
  ThumbsUp,
  TrendingUp,
} from "lucide-react";
import { useState } from "react";
import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
} from "recharts";
import {
  api,
  DIMENSIONS,
  HIRE_META,
  scoreColor,
  type Session,
  type Turn,
} from "@/lib/interview/api";
import { Btn, Chip, ErrorNote, HudPanel, RichText, ScoreRing, fmtDate, fmtTime } from "./shared";

function toMarkdown(s: Session): string {
  const r = s.report!;
  const lines = [
    `# Interview report — ${s.config.company || "General"} · ${s.config.role} (${s.config.level})`,
    `Date: ${fmtDate(s.created_at)}  `,
    `Overall: **${r.overall_score}/100** — ${HIRE_META[r.hire_signal].label}`,
    "",
    r.summary,
    "",
    "## Rubric",
    ...DIMENSIONS.map((d) => `- ${d}: ${r.dimension_scores[d]}/10`),
    "",
    "## Strengths",
    ...r.strengths.map((x) => `- ${x}`),
    "",
    "## Improve",
    ...r.improvements.map((i) => `- **${i.area}** — ${i.why} → ${i.how}`),
    "",
    "## 7-day plan",
    ...r.action_plan.map((d) => `- Day ${d.day}: ${d.focus} — ${(d.tasks ?? []).join("; ")}`),
    "",
    "## Questions",
  ];
  s.turns.forEach((t, i) => {
    const ev = t.evaluation;
    lines.push(
      `### ${i + 1}. ${t.is_followup ? "(follow-up) " : ""}${t.question}`,
      `Score: ${ev?.overall ?? "—"}`,
      "",
      `**Your answer:** ${t.answer || "(skipped)"}`,
      "",
    );
    if (ev?.gaps?.length) lines.push("**Gaps:**", ...ev.gaps.map((g) => `- ${g}`), "");
    if (ev?.ideal_answer) lines.push(`**Model answer:** ${ev.ideal_answer}`, "");
    if (t.improved_answer) lines.push(`**Your answer, improved:** ${t.improved_answer}`, "");
  });
  if (r.resources.length) {
    lines.push(
      "## Study resources",
      ...r.resources.map((x) => `- ${x.topic}: ${x.title}${x.url ? ` (${x.url})` : ""}`),
    );
  }
  return lines.join("\n");
}

function PartialBanner({ s, onRefresh }: { s: Session; onRefresh: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const regenerate = async () => {
    setError(null);
    try {
      await api.end(s.id);
      onRefresh();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <div role="status" className="hud flex flex-wrap items-center gap-3 p-4 text-sm print:hidden">
      <p className="min-w-0 flex-1">
        <span className="font-medium text-warn">Written feedback is missing.</span>{" "}
        <span className="text-muted-foreground">
          The AI coach was busy when the interview ended. Your scores are final; regenerate to get
          the summary, improvements and 7-day plan.
        </span>
      </p>
      <Btn onClick={regenerate} disabled={Boolean(s.busy)}>
        <Sparkles className="h-4 w-4" /> {s.busy ? "Regenerating…" : "Regenerate"}
      </Btn>
      <ErrorNote error={error} />
    </div>
  );
}

export function Report({ session: s, onRefresh }: { session: Session; onRefresh: () => void }) {
  const r = s.report!;
  const hire = HIRE_META[r.hire_signal];
  const radar = DIMENSIONS.map((d) => ({
    dim: d.charAt(0).toUpperCase() + d.slice(1),
    value: r.dimension_scores[d] ?? 0,
  }));

  const download = () => {
    const blob = new Blob([toMarkdown(s)], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `interview-${(s.config.company || "general").toLowerCase().replace(/\W+/g, "-")}-${s.created_at.slice(0, 10)}.md`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  return (
    <div className="space-y-3 print:text-black">
      {r.partial && <PartialBanner s={s} onRefresh={onRefresh} />}
      <section className="hud flex flex-col gap-5 p-5 md:flex-row md:items-center">
        <ScoreRing score={r.overall_score} size={118} label="overall" />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-display text-lg tracking-wider">
              {s.config.company || "General"} · {s.config.role}
            </h2>
            <span
              className="rounded-full px-3 py-0.5 text-[0.72rem] font-semibold uppercase tracking-[0.14em]"
              style={{
                color: hire.color,
                background: `color-mix(in oklch, ${hire.color} 14%, transparent)`,
              }}
            >
              {hire.label}
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5 text-[0.7rem] text-muted-foreground">
            <span>{fmtDate(s.created_at)}</span>·<span>{s.turns.length} answers</span>·
            <span>avg {fmtTime(r.avg_answer_seconds ?? 0)} per answer</span>
            {s.hints_used ? (
              <>
                ·<span>{s.hints_used} hints</span>
              </>
            ) : null}
          </div>
          <p className="max-w-3xl text-[0.92rem] leading-relaxed text-foreground/90">{r.summary}</p>
          {r.communication_notes && (
            <p className="text-[0.82rem] text-muted-foreground">
              <b>Delivery:</b> {r.communication_notes}
            </p>
          )}
        </div>
        <div className="flex gap-2 print:hidden md:flex-col">
          <Btn onClick={download}>
            <Download className="h-4 w-4" /> Markdown
          </Btn>
          <Btn onClick={() => window.print()}>
            <Printer className="h-4 w-4" /> Print / PDF
          </Btn>
        </div>
      </section>

      <div className="grid gap-3 lg:grid-cols-3">
        <HudPanel title="Rubric" icon={<TrendingUp className="h-3.5 w-3.5" />}>
          <div className="h-56">
            <ResponsiveContainer>
              <RadarChart data={radar} outerRadius="72%">
                <PolarGrid stroke="oklch(1 0 0 / 10%)" />
                <PolarAngleAxis
                  dataKey="dim"
                  tick={{ fill: "oklch(0.66 0.025 250)", fontSize: 11 }}
                />
                <PolarRadiusAxis domain={[0, 10]} tick={false} axisLine={false} />
                <Radar dataKey="value" stroke="var(--cyan)" fill="var(--cyan)" fillOpacity={0.28} />
              </RadarChart>
            </ResponsiveContainer>
          </div>
        </HudPanel>

        <HudPanel title="Rounds" bodyClass="space-y-2.5">
          {Object.entries(r.round_scores).map(([round, score]) => (
            <div key={round}>
              <div className="flex justify-between text-[0.82rem]">
                <span>{s.round_labels[round as keyof typeof s.round_labels] ?? round}</span>
                <span className="hud-mono" style={{ color: scoreColor(score) }}>
                  {score}
                </span>
              </div>
              <div className="mt-1 h-1.5 rounded-full bg-white/[0.06]">
                <div
                  className="h-full rounded-full"
                  style={{ width: `${score}%`, background: scoreColor(score) }}
                />
              </div>
            </div>
          ))}
          <div className="pt-2">
            <div className="mb-1 text-[0.65rem] uppercase tracking-[0.14em] text-muted-foreground">
              Per question
            </div>
            <div className="flex flex-wrap gap-1">
              {r.question_breakdown.map((q, i) => (
                <span
                  key={i}
                  title={q.question}
                  className="hud-mono flex h-7 min-w-7 items-center justify-center rounded px-1 text-[0.7rem]"
                  style={{
                    background: `color-mix(in oklch, ${scoreColor(q.score)} 22%, transparent)`,
                    color: scoreColor(q.score),
                  }}
                >
                  {q.score}
                </span>
              ))}
            </div>
          </div>
        </HudPanel>

        <HudPanel title="Strengths" icon={<ThumbsUp className="h-3.5 w-3.5" />}>
          <ul className="space-y-1.5 text-[0.85rem]">
            {r.strengths.length ? (
              r.strengths.map((x) => (
                <li key={x} className="flex gap-2">
                  <span className="text-signal">+</span>
                  {x}
                </li>
              ))
            ) : (
              <li className="text-muted-foreground">—</li>
            )}
          </ul>
        </HudPanel>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <HudPanel title="What to improve" icon={<Sparkles className="h-3.5 w-3.5" />}>
          <ul className="space-y-3">
            {r.improvements.map((i) => (
              <li key={i.area} className="text-[0.85rem]">
                <div className="font-medium text-warn">{i.area}</div>
                <div className="text-muted-foreground">{i.why}</div>
                <div className="mt-0.5">→ {i.how}</div>
              </li>
            ))}
          </ul>
        </HudPanel>
        <HudPanel title="7-day plan" icon={<CalendarDays className="h-3.5 w-3.5" />}>
          <ol className="space-y-2">
            {r.action_plan.map((d) => (
              <li key={d.day} className="flex gap-3 text-[0.84rem]">
                <span className="hud-mono flex h-6 w-6 shrink-0 items-center justify-center rounded bg-cyan/15 text-cyan">
                  {d.day}
                </span>
                <div>
                  <div className="font-medium">{d.focus}</div>
                  <div className="text-muted-foreground">{(d.tasks ?? []).join(" · ")}</div>
                </div>
              </li>
            ))}
          </ol>
        </HudPanel>
      </div>

      <HudPanel title="Question by question" bodyClass="space-y-2">
        {s.turns.map((t, i) => (
          <QuestionReview
            key={i}
            t={t}
            index={i}
            sessionId={s.id}
            roundLabel={s.round_labels[t.round]}
            onImproved={onRefresh}
          />
        ))}
      </HudPanel>

      <div className="grid gap-3 lg:grid-cols-2">
        {r.resources.length > 0 && (
          <HudPanel title="Study resources" icon={<BookOpen className="h-3.5 w-3.5" />}>
            <ul className="space-y-1.5 text-[0.84rem]">
              {r.resources.map((x, i) => (
                <li key={i} className="flex gap-2">
                  <Chip>{x.book ? "book" : "web"}</Chip>
                  {x.url ? (
                    <a
                      href={x.url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex min-w-0 items-center gap-1 hover:text-cyan"
                    >
                      <span className="truncate">{x.title}</span>{" "}
                      <ExternalLink className="h-3 w-3 shrink-0" />
                    </a>
                  ) : (
                    <span>{x.title}</span>
                  )}
                </li>
              ))}
            </ul>
          </HudPanel>
        )}
        {s.research && s.research.sources.length > 0 && (
          <HudPanel
            title="Sources researched"
            icon={<Globe className="h-3.5 w-3.5" />}
            bodyClass="max-h-64 overflow-auto"
          >
            <ul className="space-y-1 text-[0.8rem]">
              {s.research.sources.slice(0, 15).map((x) => (
                <li key={x.url}>
                  <a
                    href={x.url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="text-muted-foreground hover:text-cyan"
                  >
                    {x.title || x.url}
                  </a>
                </li>
              ))}
            </ul>
          </HudPanel>
        )}
      </div>
    </div>
  );
}

function QuestionReview({
  t,
  index,
  sessionId,
  roundLabel,
  onImproved,
}: {
  t: Turn;
  index: number;
  sessionId: string;
  roundLabel: string;
  onImproved: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const ev = t.evaluation;
  const color = scoreColor(ev?.overall);

  const improve = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.improve(sessionId, index);
      onImproved();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-white/10">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center gap-3 px-3 py-2.5 text-left hover:bg-white/[0.03]"
      >
        <span className="hud-mono w-8 text-right text-sm font-semibold" style={{ color }}>
          {ev?.overall ?? "—"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[0.88rem]">
            {t.is_followup && <span className="mr-1 text-warn">↳</span>}
            {t.question}
          </span>
          <span className="text-[0.68rem] text-muted-foreground">
            {roundLabel}
            {t.topic ? ` · ${t.topic}` : ""}
          </span>
        </span>
        <ChevronDown
          className={`h-4 w-4 shrink-0 text-muted-foreground transition ${open ? "rotate-180" : ""}`}
        />
      </button>
      {open && (
        <div className="space-y-3 border-t border-white/10 px-3 py-3 text-[0.85rem]">
          <div>
            <div className="mb-1 text-[0.65rem] uppercase tracking-[0.14em] text-muted-foreground">
              Your answer
            </div>
            <p className="whitespace-pre-wrap">
              {t.answer || <em className="text-muted-foreground">Skipped</em>}
            </p>
          </div>
          {ev?.scores && (
            <div className="flex flex-wrap gap-3 text-[0.72rem] text-muted-foreground">
              {Object.entries(ev.scores).map(([d, v]) => (
                <span key={d}>
                  {d} <b className="hud-mono text-foreground">{v}</b>/10
                </span>
              ))}
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            {!!ev?.strengths?.length && (
              <ul className="space-y-0.5">
                {ev.strengths.map((x) => (
                  <li key={x} className="text-signal">
                    + {x}
                  </li>
                ))}
              </ul>
            )}
            {!!ev?.gaps?.length && (
              <ul className="space-y-0.5">
                {ev.gaps.map((x) => (
                  <li key={x} className="text-warn">
                    – {x}
                  </li>
                ))}
              </ul>
            )}
          </div>
          {ev?.ideal_answer && (
            <div>
              <div className="mb-1 text-[0.65rem] uppercase tracking-[0.14em] text-muted-foreground">
                Model answer
              </div>
              <p className="whitespace-pre-wrap rounded-md bg-black/30 p-2.5 leading-relaxed">
                <RichText text={ev.ideal_answer} />
              </p>
            </div>
          )}
          {t.improved_answer ? (
            <div>
              <div className="mb-1 text-[0.65rem] uppercase tracking-[0.14em] text-violet">
                Your answer, upgraded
              </div>
              <p className="whitespace-pre-wrap rounded-md border border-violet/25 bg-violet/[0.06] p-2.5 leading-relaxed">
                <RichText text={t.improved_answer} />
              </p>
            </div>
          ) : (
            <Btn onClick={improve} disabled={busy} className="print:hidden">
              <Sparkles className="h-4 w-4 text-violet" />{" "}
              {busy ? "Rewriting…" : "Improve my answer"}
            </Btn>
          )}
          {!!ev?.references?.length && (
            <div className="text-[0.75rem] text-muted-foreground">
              Grounded in: {ev.references.map((r) => `${r.book} — ${r.chapter}`).join("; ")}
            </div>
          )}
          <ErrorNote error={error} />
        </div>
      )}
    </div>
  );
}
