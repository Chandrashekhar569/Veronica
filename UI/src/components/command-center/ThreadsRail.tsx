import { Briefcase, Flame, Mail } from "lucide-react";
import type { Threads } from "@/lib/agents/types";

function Card({
  icon,
  label,
  accent,
  children,
}: {
  icon: React.ReactNode;
  label: string;
  accent: string;
  children: React.ReactNode;
}) {
  return (
    <div className="glass-card rounded-xl p-3">
      <div className="mb-2 flex items-center gap-2">
        <span style={{ color: accent }}>{icon}</span>
        <span className="text-[0.72rem] text-muted-foreground">{label}</span>
      </div>
      {children}
    </div>
  );
}

function Big({ value, unit, accent }: { value: number; unit: string; accent?: string }) {
  return (
    <div className="flex items-baseline gap-1.5">
      <span
        className="text-xl font-semibold tracking-tight"
        style={accent ? { color: accent } : undefined}
      >
        {value}
      </span>
      <span className="text-[0.7rem] text-muted-foreground">{unit}</span>
    </div>
  );
}

/**
 * The things worth coming back for: learning streak, job pipeline, inbox.
 *
 * These live in the Python side (english_progress.json, naukri_results.json,
 * Gmail) and arrive via `threads` events. Anything the runtime has not sent is
 * shown as "not reporting" — deliberately not zero, and never a placeholder
 * number, so the rail can't imply progress the user hasn't made.
 */
export function ThreadsRail({ threads }: { threads: Threads }) {
  const { english, jobs, inbox } = threads;
  const empty = !english && !jobs && !inbox;

  return (
    <div className="flex flex-col gap-2.5">
      <div className="label-tech px-0.5">Threads</div>

      {empty && (
        <p className="rounded-xl border border-dashed border-border px-3 py-4 text-center text-[0.7rem] leading-relaxed text-muted-foreground">
          Not reporting yet.
          <br />
          Start the Veronica runtime to see your streak, jobs and inbox.
        </p>
      )}

      {english && (
        <Card icon={<Flame className="h-3.5 w-3.5" />} label="English" accent="var(--warn)">
          <Big value={english.streakDays} unit="day streak" accent="var(--warn)" />
          <div className="mt-2 h-[3px] overflow-hidden rounded-full bg-void/70">
            <div
              className="h-full rounded-full transition-all duration-700"
              style={{
                width: `${Math.min(100, Math.round((english.xp / Math.max(1, english.xp + english.xpToNext)) * 100))}%`,
                background: "var(--warn)",
              }}
            />
          </div>
          <div className="mt-1.5 font-tech text-[0.6rem] text-muted-foreground">
            {english.xp} / {english.xp + english.xpToNext} XP · {english.level}
          </div>
        </Card>
      )}

      {jobs && (
        <Card icon={<Briefcase className="h-3.5 w-3.5" />} label="Jobs" accent="var(--violet)">
          <Big value={jobs.applied} unit="applied" />
          {jobs.newMatches > 0 && (
            <div className="mt-1 text-[0.68rem]" style={{ color: "var(--signal)" }}>
              {jobs.newMatches} new {jobs.newMatches === 1 ? "match" : "matches"}
            </div>
          )}
        </Card>
      )}

      {inbox && (
        <Card icon={<Mail className="h-3.5 w-3.5" />} label="Inbox" accent="var(--cyan)">
          <Big value={inbox.needsReply} unit={inbox.needsReply === 1 ? "needs you" : "need you"} />
        </Card>
      )}
    </div>
  );
}
