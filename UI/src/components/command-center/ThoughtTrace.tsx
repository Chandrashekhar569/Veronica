import type { AgentState } from "@/lib/agents/types";
import { isBusy } from "./status";
import { getAgentIcon } from "./agent-icons";

/**
 * What the assistant is doing right now, as a short readable stack.
 *
 * Built entirely from the existing `agent` events — status, task, actions and
 * durationMs — so it needs nothing new from the runtime.
 */
export function ThoughtTrace({
  agents,
  onSelect,
}: {
  agents: AgentState[];
  onSelect: (id: string) => void;
}) {
  // Only agents that have actually been engaged this run.
  const engaged = agents.filter((a) => a.status !== "idle");
  if (engaged.length === 0) return null;

  return (
    <ul className="mx-auto flex w-full max-w-[30rem] flex-col gap-1.5" aria-label="Activity">
      {engaged.map((agent, i) => {
        const live = isBusy(agent.status);
        const done = agent.status === "complete";
        const failed = agent.status === "error";
        const Icon = getAgentIcon(agent.id);
        const detail = agent.actions.at(-1) ?? agent.task ?? agent.role;

        const tone = failed
          ? "var(--destructive)"
          : done
            ? "var(--signal)"
            : live
              ? "var(--accent)"
              : "var(--muted-foreground)";

        return (
          <li key={agent.id}>
            <button
              type="button"
              onClick={() => onSelect(agent.id)}
              className="vc-rise trace-row flex w-full items-center gap-3 rounded-[10px] px-3 py-2.5 text-left"
              style={{ animationDelay: `${i * 45}ms` }}
            >
              <Icon className="h-4 w-4 shrink-0" style={{ color: tone }} aria-hidden />

              <span className="min-w-0 flex-1">
                <span className="block truncate text-[0.82rem] text-foreground/90">
                  {agent.name}
                </span>
                <span className="block truncate text-[0.7rem] text-muted-foreground">{detail}</span>
              </span>

              <span className="shrink-0 font-tech text-[0.62rem] tabular-nums text-muted-foreground">
                {failed
                  ? "failed"
                  : agent.durationMs != null
                    ? `${(agent.durationMs / 1000).toFixed(1)}s`
                    : live
                      ? "···"
                      : "queued"}
              </span>

              {live && (
                <i
                  className="vc-breathe h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ background: tone }}
                  aria-hidden
                />
              )}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
