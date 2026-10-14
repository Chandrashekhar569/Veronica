import { createFileRoute, Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownRight,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  Bot,
  Brain,
  CheckCircle2,
  ChevronDown,
  ClipboardCopy,
  Code2,
  ExternalLink,
  Facebook,
  FlaskConical,
  Languages,
  Lightbulb,
  Loader2,
  Play,
  Power,
  Rocket,
  Sparkles,
  TrendingUp,
  User,
  Youtube,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Btn, Chip, Empty, HudPanel, ScoreRing } from "@/components/interview/shared";
import {
  ago,
  autopilot,
  PLATFORM_LABEL,
  statusMeta,
  type Dashboard,
  type Kpi,
  type Step,
} from "@/lib/autopilot/api";

const TABS = [
  { id: "growth", label: "Growth insights", icon: TrendingUp },
  { id: "stories", label: "Story Vault", icon: BookOpen },
  { id: "shorts", label: "HackerRank Shorts", icon: Code2 },
  { id: "how", label: "How it works", icon: Lightbulb },
] as const;
type Tab = (typeof TABS)[number]["id"];

export const Route = createFileRoute("/autopilot")({
  validateSearch: (raw: Record<string, unknown>): { tab?: Tab | undefined } => ({
    tab: TABS.some((t) => t.id === raw["tab"]) ? (raw["tab"] as Tab) : undefined,
  }),
  head: () => ({
    meta: [
      { title: "Content Autopilot · Veronica" },
      {
        name: "description",
        content: "Daily Hindi videos for YouTube and Facebook, posted and improved automatically.",
      },
    ],
  }),
  component: AutopilotPage,
});

const STEP_ICON: Record<string, ReactNode> = {
  hackerrank_post: <Youtube className="h-4 w-4" />,
  story_post: <Facebook className="h-4 w-4" />,
  hackerrank_queue: <Code2 className="h-4 w-4" />,
  story_queue: <BookOpen className="h-4 w-4" />,
  growth: <Brain className="h-4 w-4" />,
};

const tooltipStyle = {
  background: "oklch(0.14 0.04 262 / 95%)",
  border: "1px solid oklch(0.55 0.16 255 / 40%)",
  borderRadius: 8,
  fontSize: 12,
};
const axis = { fill: "oklch(0.66 0.025 250)", fontSize: 11 };

function AutopilotPage() {
  const { tab = "growth" } = Route.useSearch();
  const navigate = Route.useNavigate();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["ap-state"],
    queryFn: autopilot.state,
    retry: false,
    refetchInterval: (s) => (s.state.status === "success" ? 4000 : 8000),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["ap-state"] });
  const run = useMutation({ mutationFn: autopilot.run, onSettled: refresh });
  const cfg = useMutation({ mutationFn: autopilot.config, onSettled: refresh });
  const d = q.data;

  return (
    <div className="relative min-h-screen w-full bg-void text-foreground">
      <div className="vc-stage-bg pointer-events-none fixed inset-0" aria-hidden />
      <header className="relative z-10 flex flex-wrap items-center gap-4 px-5 py-3">
        <Link
          to="/"
          className="flex items-center gap-2 text-muted-foreground hover:text-foreground"
          aria-label="Back to Veronica"
        >
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <span className="hex-clip flex h-9 w-8 items-center justify-center bg-gradient-to-br from-[#4aa3ff] to-[#2f5bff] text-void">
          <Rocket className="h-4 w-4" strokeWidth={2.4} />
        </span>
        <div className="leading-tight">
          <div className="font-display text-[1.05rem] font-semibold tracking-[0.18em]">
            CONTENT AUTOPILOT
          </div>
          <div className="text-[0.56rem] uppercase tracking-[0.2em] text-muted-foreground">
            Post · Queue · Research · Analyze · Improve
          </div>
        </div>
        {d && (
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <button
              type="button"
              role="switch"
              aria-checked={d.config.enabled}
              onClick={() => cfg.mutate({ enabled: !d.config.enabled })}
              className={`hud-mono flex items-center gap-2 rounded-full border px-3 py-1.5 text-[0.66rem] tracking-[0.14em] transition ${
                d.config.enabled
                  ? "border-signal/50 bg-signal/10 text-signal"
                  : "border-white/15 text-muted-foreground"
              }`}
              title="When ON, Veronica runs the whole chain on every start and checks again every hour"
            >
              <Power className="h-3.5 w-3.5" />
              AUTOPILOT {d.config.enabled ? "ON" : "OFF"}
            </button>
            <Btn
              variant="primary"
              disabled={d.cycle.running || run.isPending}
              onClick={() => run.mutate(undefined)}
            >
              {d.cycle.running ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              {d.cycle.running ? "Running…" : "Run everything now"}
            </Btn>
          </div>
        )}
      </header>

      <main className="relative z-10 mx-auto max-w-[1400px] space-y-4 px-4 pb-10 pt-2">
        {q.isError && <Offline onRetry={() => q.refetch()} />}
        {q.isLoading && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin text-cyan" /> Connecting to Veronica…
          </p>
        )}
        {d && (
          <>
            <Pipeline d={d} onRun={(id) => run.mutate(id)} onToggle={(id, on) => cfg.mutate({ steps: { [id]: on } })} busy={d.cycle.running || run.isPending} />
            <nav className="flex flex-wrap gap-6 px-1 pt-2" aria-label="Autopilot sections">
              {TABS.map((t) => (
                <button
                  type="button"
                  key={t.id}
                  className="mode-tab"
                  aria-current={tab === t.id ? "true" : undefined}
                  onClick={() => navigate({ search: { tab: t.id } })}
                >
                  <t.icon className="h-3.5 w-3.5" />
                  {t.label}
                </button>
              ))}
            </nav>
            {tab === "growth" && <Growth d={d} onAnalyze={() => run.mutate("growth")} busy={d.cycle.running} />}
            {tab === "stories" && <Stories d={d} />}
            {tab === "shorts" && <Shorts d={d} />}
            {tab === "how" && <HowItWorks d={d} />}
          </>
        )}
      </main>
    </div>
  );
}

function Offline({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="hud flex flex-wrap items-center gap-3 px-4 py-3 text-sm" role="alert">
      <Power className="h-4 w-4 text-warn" />
      <span>
        Veronica isn't running, so the autopilot can't be reached. Start Veronica (<code className="hud-mono">dev.bat</code>)
        — or just the dashboard with <code className="hud-mono">uv run python -m veronica.content.content_autopilot</code>.
      </span>
      <Btn className="ml-auto" onClick={onRetry}>
        Retry
      </Btn>
    </div>
  );
}

/* ── Today's pipeline ─────────────────────────────────────────────────── */

function Pipeline({
  d,
  onRun,
  onToggle,
  busy,
}: {
  d: Dashboard;
  onRun: (id: string) => void;
  onToggle: (id: string, on: boolean) => void;
  busy: boolean;
}) {
  const doneCount = d.steps.filter(
    (s) => ["done", "skipped"].includes(s.status ?? "") && (s.finished_at ?? "").startsWith(d.now.slice(0, 10)),
  ).length;
  return (
    <HudPanel
      title="Today's pipeline"
      icon={<Sparkles className="h-3.5 w-3.5" />}
      right={
        <span className="text-[0.7rem] text-muted-foreground">
          {doneCount}/{d.steps.length} done today
          {d.cycle.next_at && !d.cycle.running && <> · next check {ago(d.cycle.next_at)}</>}
          {d.browser_step && <> · browser: {d.browser_step}</>}
        </span>
      }
    >
      <div
        className="mb-3 h-1.5 overflow-hidden rounded-full bg-white/[0.06]"
        role="progressbar"
        aria-valuenow={doneCount}
        aria-valuemax={d.steps.length}
        aria-label="Steps done today"
      >
        <div
          className="h-full rounded-full bg-gradient-to-r from-[#4aa3ff] to-[oklch(0.8_0.18_155)] transition-all duration-700"
          style={{ width: `${(100 * doneCount) / d.steps.length}%` }}
        />
      </div>
      <ol className="grid gap-3 md:grid-cols-5">
        {d.steps.map((s, i) => (
          <StepCard key={s.id} s={s} n={i + 1} onRun={() => onRun(s.id)} onToggle={(on) => onToggle(s.id, on)} busy={busy} />
        ))}
      </ol>
    </HudPanel>
  );
}

function StepCard({
  s,
  n,
  onRun,
  onToggle,
  busy,
}: {
  s: Step;
  n: number;
  onRun: () => void;
  onToggle: (on: boolean) => void;
  busy: boolean;
}) {
  const meta = statusMeta(s.status);
  const running = s.status === "running";
  return (
    <li
      className={`relative flex flex-col gap-2 rounded-xl border p-3 transition ${s.enabled ? "" : "opacity-50"}`}
      style={{
        borderColor: `color-mix(in oklch, ${meta.color} 35%, transparent)`,
        background: `color-mix(in oklch, ${meta.color} 6%, transparent)`,
        boxShadow: running ? `0 0 18px color-mix(in oklch, ${meta.color} 35%, transparent)` : undefined,
      }}
    >
      <div className="flex items-center gap-2">
        <span
          className="flex h-7 w-7 items-center justify-center rounded-full border"
          style={{ color: meta.color, borderColor: meta.color }}
        >
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : STEP_ICON[s.id]}
        </span>
        <span className="hud-mono text-[0.6rem] text-muted-foreground">STEP {n}</span>
        <label className="ml-auto flex cursor-pointer items-center gap-1 text-[0.6rem] text-muted-foreground" title="Include this step in the automatic run">
          <input type="checkbox" checked={s.enabled} onChange={(e) => onToggle(e.target.checked)} className="accent-[oklch(0.76_0.15_228)]" />
          auto
        </label>
      </div>
      <div className="text-sm font-semibold leading-tight">{s.title}</div>
      <p className="text-[0.72rem] leading-snug text-muted-foreground">{s.what}</p>
      <div className="mt-auto space-y-1.5">
        <span title={meta.hint}>
          <Chip color={meta.color}>{meta.label}</Chip>
        </span>
        {s.summary && (
          <p className="line-clamp-3 text-[0.7rem] leading-snug text-foreground/80 [overflow-wrap:anywhere]" title={s.summary}>
            {s.summary}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2 text-[0.65rem] text-muted-foreground">
          {s.finished_at && <span>{ago(s.finished_at)}</span>}
          {s.youtube_url?.startsWith("http") && <ExtLink href={s.youtube_url}>YouTube</ExtLink>}
          {s.facebook_url?.startsWith("http") && <ExtLink href={s.facebook_url}>Facebook</ExtLink>}
        </div>
        <Btn className="w-full !py-1 text-xs" disabled={busy} onClick={onRun}>
          <Play className="h-3 w-3" /> Run this step
        </Btn>
      </div>
    </li>
  );
}

function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 text-cyan hover:underline">
      {children} <ExternalLink className="h-3 w-3" />
    </a>
  );
}

/* ── Growth ───────────────────────────────────────────────────────────── */

const KPI_LABEL: Record<string, string> = {
  subscribers: "Subscribers",
  views: "Views (28d)",
  watch_hours: "Watch hours",
  avg_view_pct: "Avg % watched",
  avg_view_s: "Avg seconds watched",
  net_subs: "Net new subs",
  engagement_rate: "Engagement %",
  followers: "Followers",
  reach: "Reach (28d)",
  engagements: "Engagements",
  reel_plays: "Reel plays",
  new_follows: "New follows",
};

const KPI_HELP: Record<string, string> = {
  avg_view_pct: "How much of each Short people watch. Above 70% makes YouTube push it to more people.",
  engagement_rate: "Likes + comments + shares per 100 views (YouTube) or per 100 people reached (Facebook).",
  reach: "Unique people who saw anything from the Page.",
  net_subs: "Subscribers gained minus lost in the last 28 days.",
};

function fmt(n: number) {
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (Math.abs(n) >= 1e4) return `${(n / 1e3).toFixed(1)}K`;
  return Number.isInteger(n) ? n.toLocaleString("en-IN") : n.toFixed(1);
}

function KpiTile({ name, k }: { name: string; k: Kpi }) {
  const up = (k.change ?? 0) > 0;
  const down = (k.change ?? 0) < 0;
  return (
    <div className="rounded-lg border border-white/10 bg-white/[0.02] px-3 py-2" title={KPI_HELP[name] ?? ""}>
      <div className="text-[0.6rem] uppercase tracking-[0.14em] text-muted-foreground">{KPI_LABEL[name] ?? name}</div>
      <div className="hud-mono text-xl font-semibold">{fmt(k.value)}</div>
      {k.change !== null && (
        <div
          className="flex items-center gap-0.5 text-[0.66rem]"
          style={{ color: up ? "var(--signal)" : down ? "var(--destructive)" : "var(--muted-foreground)" }}
        >
          {up ? <ArrowUpRight className="h-3 w-3" /> : down ? <ArrowDownRight className="h-3 w-3" /> : null}
          {k.change > 0 ? "+" : ""}
          {fmt(k.change)} since last check
        </div>
      )}
    </div>
  );
}

function Growth({ d, onAnalyze, busy }: { d: Dashboard; onAnalyze: () => void; busy: boolean }) {
  const g = d.growth;
  const s = g.strategy;
  const platforms = ["youtube", "facebook_main", "facebook_storyvault"];
  const thinking = ["collecting", "thinking"].includes(g.status.state);
  const veronica = (s.actions ?? []).filter((a) => a.owner !== "you");
  const yours = (s.actions ?? []).filter((a) => a.owner === "you");
  const errors = Object.entries(s.data_errors ?? {});

  return (
    <div className="space-y-4">
      <HudPanel
        title="What the growth agent thinks"
        icon={<Brain className="h-3.5 w-3.5" />}
        right={
          <div className="flex items-center gap-2">
            <span className="text-[0.68rem] text-muted-foreground">
              {s.generated_at ? `updated ${ago(s.generated_at)} · ${s.engine === "deep_agent" ? "deep agent" : "quick analysis"}` : "no analysis yet"}
            </span>
            <Btn className="!py-1 text-xs" disabled={busy || thinking} onClick={onAnalyze}>
              {thinking ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
              {thinking ? (g.status.state === "collecting" ? "Reading analytics…" : "Thinking…") : "Analyze now"}
            </Btn>
          </div>
        }
      >
        {s.summary ? (
          <div className="grid gap-4 md:grid-cols-[1fr_auto]">
            <p className="text-[0.95rem] leading-relaxed">{s.summary}</p>
            <div className="flex gap-3">
              {platforms.map((p) => (
                <div key={p} className="flex flex-col items-center gap-1">
                  <ScoreRing score={s.health?.[p] ?? null} size={70} label="health" />
                  <span className="text-[0.6rem] text-muted-foreground">{PLATFORM_LABEL[p]}</span>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <Empty>
            No analysis yet. Click <b>Analyze now</b>: the agent reads YouTube and both Facebook Pages, learns what works and
            writes rules that every new video follows.
          </Empty>
        )}
        {errors.length > 0 && (
          <ul className="mt-3 space-y-1 rounded-md border border-warn/30 bg-warn/[0.06] px-3 py-2 text-[0.72rem] text-warn">
            {errors.map(([k, v]) => (
              <li key={k}>
                <b>{PLATFORM_LABEL[k] ?? k}:</b> {v}
              </li>
            ))}
          </ul>
        )}
      </HudPanel>

      <div className="grid gap-4 lg:grid-cols-3">
        {platforms.map((p) => {
          const k = g.kpis[p];
          return (
            <HudPanel
              key={p}
              title={PLATFORM_LABEL[p] ?? p}
              icon={p === "youtube" ? <Youtube className="h-3.5 w-3.5" /> : <Facebook className="h-3.5 w-3.5" />}
            >
              {k ? (
                <div className="grid grid-cols-2 gap-2">
                  {Object.entries(k).map(([name, v]) => (
                    <KpiTile key={name} name={name} k={v} />
                  ))}
                </div>
              ) : (
                <Empty>No numbers yet — connect this platform (see “How it works”).</Empty>
              )}
            </HudPanel>
          );
        })}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <HudPanel title="YouTube · daily views & new subscribers" icon={<Youtube className="h-3.5 w-3.5" />}>
          {g.youtube_daily.length ? (
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={g.youtube_daily}>
                <CartesianGrid stroke="oklch(1 0 0 / 6%)" />
                <XAxis dataKey="day" tick={axis} tickFormatter={(v: string) => v.slice(5)} />
                <YAxis yAxisId="l" tick={axis} />
                <YAxis yAxisId="r" orientation="right" tick={axis} />
                <Tooltip contentStyle={tooltipStyle} />
                <Line yAxisId="l" dataKey="views" name="Views" stroke="oklch(0.76 0.15 228)" strokeWidth={2} dot={false} />
                <Line yAxisId="r" dataKey="subs" name="New subs" stroke="oklch(0.8 0.18 155)" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <Empty>Chart appears after the first analysis with YouTube connected.</Empty>
          )}
        </HudPanel>
        <HudPanel title="Facebook · daily reach" icon={<Facebook className="h-3.5 w-3.5" />}>
          {g.main_daily.length || g.storyvault_daily.length ? (
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart
                data={(g.main_daily.length >= g.storyvault_daily.length ? g.main_daily : g.storyvault_daily).map((r, i) => ({
                  day: r.day,
                  main: g.main_daily[i]?.reach ?? 0,
                  vault: g.storyvault_daily[i]?.reach ?? 0,
                }))}
              >
                <CartesianGrid stroke="oklch(1 0 0 / 6%)" />
                <XAxis dataKey="day" tick={axis} tickFormatter={(v: string) => v.slice(5)} />
                <YAxis tick={axis} />
                <Tooltip contentStyle={tooltipStyle} />
                <Area dataKey="main" name="A CS Tech" stroke="oklch(0.76 0.15 228)" fill="oklch(0.76 0.15 228 / 20%)" />
                <Area dataKey="vault" name="The Story Vault" stroke="oklch(0.78 0.13 80)" fill="oklch(0.78 0.13 80 / 20%)" />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <Empty>Chart appears after the first analysis with Facebook connected.</Empty>
          )}
        </HudPanel>
      </div>

      {(s.insights ?? []).length > 0 && (
        <HudPanel title="What the numbers say" icon={<Lightbulb className="h-3.5 w-3.5" />}>
          <ul className="grid gap-2 md:grid-cols-2">
            {(s.insights ?? []).map((ins, i) => (
              <li key={i} className="rounded-lg border border-white/10 bg-white/[0.02] p-3">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <Chip color={ins.impact === "high" ? "var(--violet)" : ins.impact === "medium" ? "var(--warn)" : undefined}>
                    {ins.impact} impact
                  </Chip>
                  <span className="text-[0.62rem] text-muted-foreground">{PLATFORM_LABEL[ins.platform] ?? ins.platform}</span>
                </div>
                <div className="text-sm font-semibold">{ins.title}</div>
                <p className="mt-0.5 text-[0.78rem] leading-snug text-foreground/80">{ins.detail}</p>
              </li>
            ))}
          </ul>
        </HudPanel>
      )}

      {(veronica.length > 0 || yours.length > 0) && (
        <div className="grid gap-4 lg:grid-cols-2">
          <ActionList title="Veronica applies these automatically" icon={<Bot className="h-3.5 w-3.5" />} items={veronica} />
          <ActionList title="Your to-do (profile & page changes)" icon={<User className="h-3.5 w-3.5" />} items={yours} copy />
        </div>
      )}

      {s.content_rules && (
        <HudPanel title="Rules every new video now follows" icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
          <div className="grid gap-3 md:grid-cols-3">
            {(["hackerrank", "story", "topic"] as const).map((kind) => (
              <div key={kind}>
                <div className="mb-1 text-[0.62rem] uppercase tracking-[0.14em] text-cyan">
                  {kind === "hackerrank" ? "HackerRank Shorts" : kind === "story" ? "Story Vault" : "Topic videos"}
                </div>
                <ul className="list-disc space-y-1 pl-4 text-[0.78rem] text-foreground/85">
                  {(s.content_rules?.[kind] ?? []).map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                  {!(s.content_rules?.[kind] ?? []).length && <li className="text-muted-foreground">none yet</li>}
                </ul>
              </div>
            ))}
          </div>
          {(s.best_post_hours_ist?.length || s.title_formula) && (
            <div className="mt-3 flex flex-wrap gap-4 text-[0.75rem] text-muted-foreground">
              {s.best_post_hours_ist?.length ? (
                <span>Best hours (IST): {s.best_post_hours_ist.map((h) => `${h}:00`).join(", ")}</span>
              ) : null}
              {s.title_formula &&
                Object.entries(s.title_formula).map(([k, v]) => (
                  <span key={k}>
                    {k} title formula: <i className="text-foreground/85">{v}</i>
                  </span>
                ))}
            </div>
          )}
        </HudPanel>
      )}

      {(s.experiments ?? []).length > 0 && (
        <HudPanel title="Experiments running" icon={<FlaskConical className="h-3.5 w-3.5" />}>
          <ul className="grid gap-2 md:grid-cols-2">
            {(s.experiments ?? []).map((e, i) => (
              <li key={i} className="rounded-lg border border-white/10 p-3 text-[0.78rem]">
                <div className="font-semibold">{e.hypothesis}</div>
                <div className="text-muted-foreground">
                  Change: {e.change} · Measure: {e.metric}
                  {e.check_after_days ? ` · judged after ${e.check_after_days} days` : ""}
                </div>
              </li>
            ))}
          </ul>
        </HudPanel>
      )}
      <MemoryViewer />
    </div>
  );
}

function ActionList({
  title,
  icon,
  items,
  copy = false,
}: {
  title: string;
  icon: ReactNode;
  items: Dashboard["growth"]["strategy"]["actions"];
  copy?: boolean;
}) {
  const [copied, setCopied] = useState<number | null>(null);
  return (
    <HudPanel title={title} icon={icon}>
      {!items?.length ? (
        <Empty>Nothing here right now.</Empty>
      ) : (
        <ol className="space-y-2">
          {items.map((a, i) => (
            <li key={i} className="rounded-lg border border-white/10 bg-white/[0.02] p-3">
              <details>
                <summary className="flex cursor-pointer list-none items-start gap-2">
                  <span className="hud-mono mt-0.5 text-[0.62rem] text-cyan">{String(i + 1).padStart(2, "0")}</span>
                  <span className="flex-1">
                    <span className="text-sm font-semibold">{a.title}</span>
                    <span className="block text-[0.72rem] text-muted-foreground">
                      {PLATFORM_LABEL[a.platform] ?? a.platform}
                      {a.effort ? ` · ${a.effort}` : ""}
                    </span>
                  </span>
                  <ChevronDown className="h-4 w-4 text-muted-foreground" />
                </summary>
                <div className="mt-2 space-y-1.5 pl-6 text-[0.78rem]">
                  <p>
                    <b className="text-muted-foreground">Why: </b>
                    {a.why}
                  </p>
                  <p className="whitespace-pre-wrap">
                    <b className="text-muted-foreground">How: </b>
                    {a.how}
                  </p>
                  {copy && (
                    <Btn
                      className="!py-1 text-xs"
                      onClick={() => {
                        void navigator.clipboard.writeText(a.how);
                        setCopied(i);
                      }}
                    >
                      <ClipboardCopy className="h-3 w-3" /> {copied === i ? "Copied" : "Copy text"}
                    </Btn>
                  )}
                </div>
              </details>
            </li>
          ))}
        </ol>
      )}
    </HudPanel>
  );
}

function MemoryViewer() {
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["ap-memory"], queryFn: autopilot.memory, enabled: open });
  return (
    <HudPanel
      title="Agent memory (what it has learned)"
      icon={<Brain className="h-3.5 w-3.5" />}
      right={
        <Btn className="!py-1 text-xs" onClick={() => setOpen(!open)}>
          {open ? "Hide" : "Show"}
        </Btn>
      }
    >
      {open ? (
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap text-[0.74rem] text-foreground/85">
          {q.data?.memory ?? "Loading…"}
        </pre>
      ) : (
        <p className="text-[0.75rem] text-muted-foreground">
          Long-term notes in <code className="hud-mono">data/growth/memories/</code> — the agent reads them every day and adds
          dated lessons, so it gets better over time. You can edit them.
        </p>
      )}
    </HudPanel>
  );
}

/* ── Story Vault ──────────────────────────────────────────────────────── */

function Stories({ d }: { d: Dashboard }) {
  return (
    <HudPanel title="The Story Vault · story queue" icon={<BookOpen className="h-3.5 w-3.5" />}>
      {!d.stories.length ? (
        <Empty>No stories yet — step 4 researches the first one.</Empty>
      ) : (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {d.stories.map((s) => {
            const m = statusMeta(s.status);
            return (
              <li
                key={s.slug}
                className="rounded-xl border p-3"
                style={{ borderColor: `color-mix(in oklch, ${m.color} 30%, transparent)` }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span title={m.hint}>
                    <Chip color={m.color}>{m.label}</Chip>
                  </span>
                  <span className="text-[0.62rem] text-muted-foreground">{ago(s.posted_at ?? s.created)}</span>
                </div>
                <div className="mt-2 font-semibold leading-tight">{s.title}</div>
                {s.title_hi && <div className="text-[0.9rem] text-[oklch(0.78_0.13_80)]">{s.title_hi}</div>}
                {s.theme && <p className="mt-1 text-[0.7rem] text-muted-foreground">Theme: {s.theme}</p>}
                {s.step && <p className="mt-1 text-[0.7rem] text-foreground/70 [overflow-wrap:anywhere]">{s.step}</p>}
                {s.facebook_url && (
                  <div className="mt-2 text-[0.72rem]">
                    <ExtLink href={s.facebook_url}>Watch on Facebook</ExtLink>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </HudPanel>
  );
}

/* ── HackerRank Shorts ────────────────────────────────────────────────── */

function Shorts({ d }: { d: Dashboard }) {
  const h = d.hackerrank;
  return (
    <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
      <HudPanel title="Next video" icon={<Code2 className="h-3.5 w-3.5" />}>
        <div className="hud-mono text-3xl font-semibold text-cyan">{h.posted}</div>
        <div className="mb-3 text-[0.7rem] text-muted-foreground">problems posted so far</div>
        {h.queued ? (
          <div className="space-y-1 text-[0.8rem]">
            <div>
              With NotebookLM: <b>{h.queued.slug}</b>
            </div>
            <div className="text-muted-foreground">
              {h.queued.ready_after ? `Ready after ${new Date(h.queued.ready_after).toLocaleString("en-IN")}` : "Generating now"}
            </div>
            {h.queued.notebook_url && <ExtLink href={h.queued.notebook_url}>Open notebook</ExtLink>}
          </div>
        ) : (
          <Empty>Nothing queued — step 3 assigns the next problem.</Empty>
        )}
      </HudPanel>
      <HudPanel title="Recent runs" icon={<Youtube className="h-3.5 w-3.5" />}>
        <ul className="divide-y divide-white/5">
          {h.runs.map((r, i) => {
            const m = statusMeta(r.status);
            return (
              <li key={i} className="flex flex-wrap items-center gap-3 py-2 text-[0.8rem]">
                <span className="hud-mono text-muted-foreground">{r.date}</span>
                <span className="font-medium">{r.name}</span>
                <Chip color={m.color}>{m.label}</Chip>
                {r.youtube_url?.startsWith("http") && <ExtLink href={r.youtube_url}>YouTube</ExtLink>}
                {r.facebook_url?.startsWith("http") && <ExtLink href={r.facebook_url}>Facebook</ExtLink>}
                {(r.error || (r.status !== "uploaded" && r.step)) && (
                  <span className="w-full text-[0.72rem] text-muted-foreground [overflow-wrap:anywhere]">{r.error || r.step}</span>
                )}
              </li>
            );
          })}
        </ul>
      </HudPanel>
    </div>
  );
}

/* ── How it works ─────────────────────────────────────────────────────── */

function HowItWorks({ d }: { d: Dashboard }) {
  const flow = [
    ["Veronica starts", "Autopilot wakes 1 minute after start, then every hour."],
    ["Post", "Yesterday's finished videos go live: YouTube + A CS Tech, and The Story Vault."],
    ["Queue", "Tomorrow's HackerRank lesson and a freshly researched story are handed to NotebookLM."],
    ["Analyze", "The growth agent reads analytics and remembers what worked."],
    ["Improve", "Its rules are written into every next video's script and prompt."],
  ];
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <HudPanel title="The daily loop" icon={<Rocket className="h-3.5 w-3.5" />}>
        <ol className="relative space-y-4 border-l border-cyan/30 pl-5">
          {flow.map(([t, x], i) => (
            <li key={t}>
              <span className="absolute -left-[9px] flex h-4 w-4 items-center justify-center rounded-full bg-cyan text-[0.55rem] font-bold text-void">
                {i + 1}
              </span>
              <div className="text-sm font-semibold">{t}</div>
              <p className="text-[0.78rem] text-muted-foreground">{x}</p>
            </li>
          ))}
        </ol>
      </HudPanel>
      <div className="space-y-4">
        <HudPanel title="Language & voice" icon={<Languages className="h-3.5 w-3.5" />}>
          <p className="text-[0.8rem]">
            Every video is narrated in <b>{d.language}</b>. On YouTube the audio is marked as Hindi and English + Hindi
            titles are added, so YouTube auto-translates the captions into English (and auto-dubs where your channel
            has it).
          </p>
          <p className="mt-2 text-[0.75rem] text-muted-foreground">{d.voice}</p>
        </HudPanel>
        <HudPanel title="Connections" icon={<CheckCircle2 className="h-3.5 w-3.5" />}>
          <ul className="space-y-2 text-[0.8rem]">
            <li className="flex items-start gap-2">
              <Chip color={d.connections.youtube_api ? "var(--signal)" : "var(--violet)"}>
                {d.connections.youtube_api ? "connected" : "needs setup"}
              </Chip>
              <span>
                YouTube API (Hindi/English languages + analytics). One time: enable “YouTube Data API v3” and “YouTube
                Analytics API” in Google Cloud, then run <code className="hud-mono">uv run python scripts/youtube_auth.py</code>
              </span>
            </li>
            <li className="flex items-start gap-2">
              <Chip color={d.growth.strategy.data_errors?.["facebook_main"] ? "var(--violet)" : "var(--signal)"}>facebook</Chip>
              <span>
                Page tokens with <i>read_insights</i>: run <code className="hud-mono">uv run python scripts/fb_refresh_tokens.py</code>
              </span>
            </li>
            <li className="flex items-start gap-2">
              <Chip>browser</Chip>
              <span>Google (NotebookLM, Gemini, YouTube Studio) stays signed in on the Shorts Edge profile.</span>
            </li>
          </ul>
        </HudPanel>
      </div>
    </div>
  );
}
