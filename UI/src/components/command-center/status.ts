import type { AgentStatus } from "@/lib/agents/types";

export const STATUS_META: Record<
  AgentStatus,
  { label: string; color: string; dim: string; glyph: string }
> = {
  idle: {
    label: "IDLE",
    color: "var(--muted-foreground)",
    dim: "oklch(0.66 0.025 250 / 0.35)",
    glyph: "○",
  },
  queued: { label: "QUEUED", color: "var(--blue)", dim: "oklch(0.66 0.16 250 / 0.35)", glyph: "◦" },
  thinking: {
    label: "THINKING",
    color: "var(--violet)",
    dim: "oklch(0.64 0.17 295 / 0.4)",
    glyph: "◍",
  },
  active: { label: "ACTIVE", color: "var(--cyan)", dim: "oklch(0.82 0.14 202 / 0.45)", glyph: "●" },
  waiting: { label: "WAITING", color: "var(--warn)", dim: "oklch(0.76 0.16 62 / 0.4)", glyph: "◐" },
  complete: {
    label: "COMPLETE",
    color: "var(--signal)",
    dim: "oklch(0.84 0.16 165 / 0.4)",
    glyph: "✓",
  },
  error: {
    label: "ERROR",
    color: "var(--destructive)",
    dim: "oklch(0.66 0.19 32 / 0.45)",
    glyph: "!",
  },
};

export const isBusy = (s: AgentStatus) => s === "active" || s === "thinking" || s === "waiting";

export const clock = (t: number) => new Date(t).toLocaleTimeString("en-GB", { hour12: false });
