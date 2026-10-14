import { Check, FileText, Globe, Mail, Pencil, Send, Trash2 } from "lucide-react";
import type { Artifact, TaskResult } from "@/lib/agents/types";

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="vc-pop glass-card mx-auto w-full max-w-[30rem] rounded-xl p-4 text-left">
      {children}
    </div>
  );
}

function Action({
  icon,
  label,
  primary,
  onClick,
}: {
  icon: React.ReactNode;
  label: string;
  primary?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[0.75rem] transition-colors"
      style={
        primary
          ? { background: "var(--cyan)", color: "var(--void)" }
          : {
              border: "1px solid var(--border)",
              color: "var(--muted-foreground)",
            }
      }
    >
      {icon}
      {label}
    </button>
  );
}

/**
 * Renders a completed task as something you can act on.
 *
 * Falls back to a plain summary when the runtime has not sent a typed
 * artifact — better a modest card than a fabricated one.
 */
export function ResultCard({
  result,
  artifact,
  onAction,
}: {
  result: TaskResult;
  artifact: Artifact | null;
  onAction: (what: string) => void;
}) {
  if (artifact?.kind === "email") {
    const initials = artifact.from
      .split(" ")
      .map((p) => p[0])
      .slice(0, 2)
      .join("");
    return (
      <Frame>
        <div className="mb-3 flex items-center gap-2.5">
          <span
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[0.65rem]"
            style={{ background: "oklch(0.78 0.18 200 / 0.16)", color: "var(--cyan)" }}
          >
            {initials}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[0.82rem]">{artifact.from}</span>
            <span className="block truncate text-[0.68rem] text-muted-foreground">
              {artifact.subject}
            </span>
          </span>
          <span className="font-tech text-[0.6rem]" style={{ color: "var(--signal)" }}>
            DRAFT
          </span>
        </div>
        <p className="text-[0.82rem] leading-relaxed text-foreground/80">{artifact.body}</p>
        <div className="mt-3.5 flex gap-2">
          <Action
            icon={<Send className="h-3 w-3" />}
            label="Send"
            primary
            onClick={() => onAction("send the draft")}
          />
          <Action
            icon={<Pencil className="h-3 w-3" />}
            label="Edit"
            onClick={() => onAction("edit the draft")}
          />
          <Action
            icon={<Trash2 className="h-3 w-3" />}
            label="Discard"
            onClick={() => onAction("discard the draft")}
          />
        </div>
      </Frame>
    );
  }

  if (artifact?.kind === "sources") {
    return (
      <Frame>
        <div className="label-tech mb-2.5 flex items-center gap-2">
          <Globe className="h-3.5 w-3.5" />
          {artifact.items.length} sources
        </div>
        <ul className="flex flex-col gap-1.5">
          {artifact.items.map((s) => (
            <li key={s.title} className="flex items-baseline gap-2">
              <span className="truncate text-[0.8rem] text-foreground/85">{s.title}</span>
              <span className="shrink-0 font-tech text-[0.62rem] text-muted-foreground">
                {s.site}
              </span>
            </li>
          ))}
        </ul>
      </Frame>
    );
  }

  if (artifact?.kind === "code") {
    return (
      <Frame>
        <div className="mb-2.5 flex items-center gap-2">
          <FileText className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="truncate font-tech text-[0.72rem]">{artifact.file}</span>
          <span className="ml-auto shrink-0 font-tech text-[0.65rem]">
            <span style={{ color: "var(--signal)" }}>+{artifact.added}</span>{" "}
            <span style={{ color: "var(--destructive)" }}>−{artifact.removed}</span>
          </span>
        </div>
        <pre className="overflow-x-auto rounded-lg bg-void/60 p-2.5 font-tech text-[0.68rem] leading-relaxed text-foreground/80">
          {artifact.preview}
        </pre>
        <div className="mt-3 flex gap-2">
          <Action
            icon={<Check className="h-3 w-3" />}
            label="Apply"
            primary
            onClick={() => onAction("apply the proposed changes")}
          />
          <Action
            icon={<Trash2 className="h-3 w-3" />}
            label="Discard"
            onClick={() => onAction("discard the proposal")}
          />
        </div>
      </Frame>
    );
  }

  if (artifact?.kind === "document") {
    return (
      <Frame>
        <div className="flex items-center gap-3">
          <span
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg"
            style={{ background: "oklch(0.7 0.24 295 / 0.16)", color: "var(--violet)" }}
          >
            <FileText className="h-4 w-4" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[0.85rem]">{artifact.name}</span>
            <span className="block font-tech text-[0.65rem] text-muted-foreground">
              {artifact.format.toUpperCase()} · {artifact.pages} pages
            </span>
          </span>
          <Action
            icon={<Mail className="h-3 w-3" />}
            label="Open"
            onClick={() => onAction(`open ${artifact.name}`)}
          />
        </div>
      </Frame>
    );
  }

  return (
    <Frame>
      <p className="text-[0.85rem] leading-relaxed text-foreground/85">{result.summary}</p>
      <p className="mt-2.5 font-tech text-[0.62rem] text-muted-foreground">
        {result.agentsUsed} agents · {result.actions} actions ·{" "}
        {(result.durationMs / 1000).toFixed(1)}s
      </p>
    </Frame>
  );
}
