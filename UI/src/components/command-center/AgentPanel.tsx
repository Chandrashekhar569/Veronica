import { X } from "lucide-react";
import { useEffect } from "react";
import type { AgentState } from "@/lib/agents/types";
import { STATUS_META, isBusy } from "./status";
import { getAgentIcon } from "./agent-icons";

export function AgentPanel({ agent, onClose }: { agent: AgentState | null; onClose: () => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!agent) return null;
  const meta = STATUS_META[agent.status];
  const Icon = getAgentIcon(agent.id);

  return (
    <div
      className="absolute inset-0 z-30 flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-label={`${agent.name} agent details`}
    >
      <button
        type="button"
        aria-label="Close agent details"
        onClick={onClose}
        className="absolute inset-0 bg-void/60 backdrop-blur-[2px]"
      />
      <aside className="vc-in scanlines relative flex h-full w-full max-w-[22rem] flex-col panel border-l border-border">
        <header className="flex items-start justify-between border-b border-border px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="relative flex h-10 w-10 shrink-0 items-center justify-center">
              <Icon className="h-7 w-7" />
              <span
                className={`absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full ring-1 ring-void ${isBusy(agent.status) ? "vc-breathe" : ""}`}
                style={{ background: meta.color }}
              />
            </span>
            <div>
              <div className="label-tech">Agent Detail</div>
              <h2 className="mt-1 text-lg font-medium tracking-tight">{agent.name} Agent</h2>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-sm border border-border p-1 text-muted-foreground transition-colors hover:text-foreground"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
          <Section title="Status">
            <div className="flex items-center gap-2">
              <span
                className={`h-2 w-2 rounded-full ${isBusy(agent.status) ? "vc-breathe" : ""}`}
                style={{ background: meta.color }}
              />
              <span
                className="font-tech text-[0.7rem] tracking-[0.16em]"
                style={{ color: meta.color }}
              >
                {meta.label}
              </span>
              {agent.durationMs != null && (
                <span className="ml-auto font-tech text-[0.625rem] text-muted-foreground">
                  {(agent.durationMs / 1000).toFixed(2)}s
                </span>
              )}
            </div>
          </Section>

          {agent.tokens && (
            <Section title="Token Usage">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-tech text-[0.625rem] text-foreground/80">Total</span>
                  <span className="font-tech text-[0.7rem] font-medium text-foreground">
                    {(agent.tokens.input + agent.tokens.output).toLocaleString()}
                  </span>
                </div>
                <div className="flex h-2 gap-px overflow-hidden rounded-sm bg-void/60">
                  <div
                    className="rounded-l-sm"
                    style={{
                      width: `${(agent.tokens.input / (agent.tokens.input + agent.tokens.output)) * 100}%`,
                      background: "var(--violet)",
                    }}
                  />
                  <div
                    className="rounded-r-sm"
                    style={{
                      width: `${(agent.tokens.output / (agent.tokens.input + agent.tokens.output)) * 100}%`,
                      background: "var(--cyan)",
                    }}
                  />
                </div>
                <div className="flex justify-between">
                  <span className="flex items-center gap-1 font-tech text-[0.5rem] text-muted-foreground">
                    <span
                      className="inline-block h-1.5 w-3 rounded-sm"
                      style={{ background: "var(--violet)" }}
                    />
                    Input: {agent.tokens.input.toLocaleString()}
                  </span>
                  <span className="flex items-center gap-1 font-tech text-[0.5rem] text-muted-foreground">
                    <span
                      className="inline-block h-1.5 w-3 rounded-sm"
                      style={{ background: "var(--cyan)" }}
                    />
                    Output: {agent.tokens.output.toLocaleString()}
                  </span>
                </div>
              </div>
            </Section>
          )}

          <Section title="Role">
            <p className="text-[0.8rem] leading-relaxed text-muted-foreground">{agent.role}</p>
          </Section>

          <Section title="Current Task">
            <p className="text-[0.8rem] leading-relaxed text-foreground/90">
              {agent.task ?? "No task assigned."}
            </p>
          </Section>

          <Section title="Tools">
            <div className="flex flex-wrap gap-1.5">
              {agent.tools.map((t) => (
                <span
                  key={t}
                  className="rounded-sm border border-border px-1.5 py-0.5 font-tech text-[0.5625rem] tracking-[0.1em] text-muted-foreground"
                >
                  {t}
                </span>
              ))}
            </div>
          </Section>

          <Section title="Recent Actions">
            {agent.actions.length === 0 ? (
              <p className="font-tech text-[0.625rem] text-muted-foreground/70">
                No actions recorded.
              </p>
            ) : (
              <ul className="space-y-1">
                {agent.actions.map((a, i) => (
                  <li
                    key={`${a}-${i}`}
                    className="vc-in font-tech text-[0.625rem] text-foreground/80"
                  >
                    <span className="text-cyan/70">›</span> {a}
                  </li>
                ))}
              </ul>
            )}
          </Section>

          {agent.output && (
            <Section title="Output">
              <p className="rounded-sm border border-border bg-void/50 p-2 text-[0.75rem] leading-relaxed text-foreground/85">
                {agent.output}
              </p>
            </Section>
          )}

          {agent.error && (
            <Section title="Error">
              <p className="rounded-sm border border-destructive/40 bg-destructive/10 p-2 font-tech text-[0.625rem] text-destructive">
                {agent.error}
              </p>
            </Section>
          )}
        </div>
      </aside>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="pb-1.5 label-tech">{title}</h3>
      {children}
    </section>
  );
}
