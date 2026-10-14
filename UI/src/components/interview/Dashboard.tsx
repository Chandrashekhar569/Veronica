import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Award,
  BarChart3,
  Brain,
  Flame,
  History,
  Layers,
  Target,
  Trash2,
  TrendingUp,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, DIMENSIONS, HIRE_META, scoreColor } from "@/lib/interview/api";
import { Btn, Chip, Empty, ErrorNote, HudPanel, Kpi, Spinner, fmtDate } from "./shared";

const tooltipStyle = {
  background: "oklch(0.14 0.04 262 / 95%)",
  border: "1px solid oklch(0.55 0.16 255 / 40%)",
  borderRadius: 8,
  fontSize: 12,
};
const axis = { fill: "oklch(0.66 0.025 250)", fontSize: 11 };

export function Dashboard({
  onOpen,
  onNew,
  onReview,
}: {
  onOpen: (id: string) => void;
  onNew: () => void;
  onReview: () => void;
}) {
  const qc = useQueryClient();
  const { data, error, isLoading } = useQuery({
    queryKey: ["iv-dashboard"],
    queryFn: api.dashboard,
  });

  if (isLoading) return <Spinner label="Loading dashboard…" />;
  if (error || !data) return <ErrorNote error={error} />;
  const k = data.kpis;

  const radar = DIMENSIONS.map((d) => ({
    dim: d.charAt(0).toUpperCase() + d.slice(1),
    value: data.dimensions[d] ?? 0,
  }));
  const rounds = Object.entries(data.rounds).map(([r, v]) => ({
    round: data.round_labels[r as keyof typeof data.round_labels]?.split(" ")[0] ?? r,
    score: v,
  }));

  const remove = async (id: string) => {
    if (!confirm("Delete this interview and its report?")) return;
    await api.deleteSession(id);
    qc.invalidateQueries({ queryKey: ["iv-dashboard"] });
  };

  return (
    <div className="space-y-3">
      {k.interviews === 0 && (
        <div className="hud flex flex-col items-start gap-3 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="font-display text-lg tracking-wider">Your first mock interview</h2>
            <p className="mt-1 max-w-xl text-sm text-muted-foreground">
              Pick a company and role. The research agent pulls real questions past candidates
              reported online, then an AI interviewer runs the loop and a coach scores every answer.
            </p>
          </div>
          <Btn variant="primary" onClick={onNew}>
            Start interview
          </Btn>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi
          label="Interviews"
          value={k.interviews}
          icon={<History className="h-3.5 w-3.5" />}
          hint={`${k.questions_answered} questions answered`}
        />
        <Kpi
          label="Average"
          value={k.average_score ?? "—"}
          color={scoreColor(k.average_score)}
          icon={<BarChart3 className="h-3.5 w-3.5" />}
          hint="out of 100"
        />
        <Kpi
          label="Best"
          value={k.best_score ?? "—"}
          color={scoreColor(k.best_score)}
          icon={<Award className="h-3.5 w-3.5" />}
        />
        <Kpi
          label="Momentum"
          value={k.improvement == null ? "—" : `${k.improvement > 0 ? "+" : ""}${k.improvement}`}
          color={
            k.improvement == null
              ? undefined
              : k.improvement >= 0
                ? "var(--signal)"
                : "var(--destructive)"
          }
          icon={<TrendingUp className="h-3.5 w-3.5" />}
          hint="last 3 vs previous 3"
        />
        <Kpi
          label="Streak"
          value={`${k.streak_days}d`}
          icon={<Flame className="h-3.5 w-3.5" />}
          hint="days in a row"
        />
        <button type="button" onClick={onReview} className="text-left">
          <Kpi
            label="Review due"
            value={k.review_due}
            color={k.review_due ? "var(--warn)" : undefined}
            icon={<Layers className="h-3.5 w-3.5" />}
            hint={`${k.review_total} cards in deck →`}
          />
        </button>
      </div>

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <HudPanel title="Score trend" icon={<TrendingUp className="h-3.5 w-3.5" />}>
          {data.trend.length < 2 ? (
            <Empty>Complete two interviews to see your trend.</Empty>
          ) : (
            <div className="h-56">
              <ResponsiveContainer>
                <LineChart data={data.trend} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                  <CartesianGrid stroke="oklch(1 0 0 / 6%)" vertical={false} />
                  <XAxis dataKey="date" tick={axis} tickLine={false} axisLine={false} />
                  <YAxis domain={[0, 100]} tick={axis} tickLine={false} axisLine={false} />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    formatter={(v: number, _n, p) => [`${v}/100`, p.payload.company]}
                  />
                  <Line
                    type="monotone"
                    dataKey="score"
                    stroke="var(--cyan)"
                    strokeWidth={2.5}
                    dot={{ r: 3, fill: "var(--cyan)" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </HudPanel>

        <HudPanel title="Skill profile" icon={<Brain className="h-3.5 w-3.5" />}>
          {k.interviews === 0 ? (
            <Empty>Your rubric profile appears after the first report.</Empty>
          ) : (
            <div className="h-56">
              <ResponsiveContainer>
                <RadarChart data={radar} outerRadius="72%">
                  <PolarGrid stroke="oklch(1 0 0 / 10%)" />
                  <PolarAngleAxis dataKey="dim" tick={axis} />
                  <PolarRadiusAxis domain={[0, 10]} tick={false} axisLine={false} />
                  <Radar
                    dataKey="value"
                    stroke="var(--violet)"
                    fill="var(--violet)"
                    fillOpacity={0.3}
                  />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: number) => `${v}/10`} />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          )}
        </HudPanel>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <HudPanel title="By round" icon={<BarChart3 className="h-3.5 w-3.5" />}>
          {rounds.length === 0 ? (
            <Empty>No rounds yet.</Empty>
          ) : (
            <div className="h-48">
              <ResponsiveContainer>
                <BarChart data={rounds} margin={{ top: 8, right: 8, left: -22, bottom: 0 }}>
                  <CartesianGrid stroke="oklch(1 0 0 / 6%)" vertical={false} />
                  <XAxis dataKey="round" tick={axis} tickLine={false} axisLine={false} />
                  <YAxis domain={[0, 100]} tick={axis} tickLine={false} axisLine={false} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "oklch(1 0 0 / 4%)" }} />
                  <Bar dataKey="score" fill="var(--cyan)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </HudPanel>

        <HudPanel title="Weakest topics" icon={<Target className="h-3.5 w-3.5" />}>
          {data.weak_topics.length === 0 ? (
            <Empty>Nothing flagged yet.</Empty>
          ) : (
            <ul className="space-y-2">
              {data.weak_topics.slice(0, 6).map((t) => (
                <li key={t.topic}>
                  <div className="flex justify-between text-[0.8rem]">
                    <span className="truncate capitalize">{t.topic}</span>
                    <span className="hud-mono" style={{ color: scoreColor(t.score) }}>
                      {t.score}
                    </span>
                  </div>
                  <div className="mt-1 h-1.5 rounded-full bg-white/[0.06]">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${t.score}%`, background: scoreColor(t.score) }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </HudPanel>

        <HudPanel
          title="Recent interviews"
          icon={<History className="h-3.5 w-3.5" />}
          bodyClass="overflow-auto max-h-72"
        >
          {data.recent_sessions.length === 0 ? (
            <Empty>No interviews yet.</Empty>
          ) : (
            <ul className="divide-y divide-white/[0.06]">
              {data.recent_sessions.map((s) => (
                <li key={s.id} className="group flex items-center gap-2 py-2">
                  <button
                    type="button"
                    onClick={() => onOpen(s.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <div className="truncate text-[0.82rem] font-medium">
                      {s.company || "General"} · {s.role}
                    </div>
                    <div className="flex items-center gap-2 text-[0.68rem] text-muted-foreground">
                      {fmtDate(s.created_at)}
                      {s.hire_signal ? (
                        <span style={{ color: HIRE_META[s.hire_signal].color }}>
                          {HIRE_META[s.hire_signal].label}
                        </span>
                      ) : (
                        <Chip>{s.status}</Chip>
                      )}
                    </div>
                  </button>
                  <span className="hud-mono text-sm" style={{ color: scoreColor(s.score) }}>
                    {s.score ?? "—"}
                  </span>
                  <button
                    type="button"
                    aria-label="Delete interview"
                    onClick={() => remove(s.id)}
                    className="rounded p-1 text-muted-foreground opacity-0 transition hover:text-destructive group-hover:opacity-100 focus:opacity-100"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </HudPanel>
      </div>
    </div>
  );
}
