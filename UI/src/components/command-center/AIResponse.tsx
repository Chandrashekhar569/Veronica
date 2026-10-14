import { useState } from "react";
import { ChevronDown, RotateCw } from "lucide-react";
import type { TaskError, TaskResult } from "@/lib/agents/types";

export function AIResponse({ result }: { result: TaskResult }) {
  // Suppress the generic "Executed N tool(s)" summary; show nothing
  // if that's all we have. Real tool summaries will be different text.
  const isGeneric = /^Executed \d+ tool\(s\)$/.test(result.summary || "");
  return (
    <div className="vc-pop corner-marks panel w-full max-w-xl px-5 py-4">
      {!isGeneric && (
        <p className="text-[0.9rem] leading-relaxed text-foreground/90">{result.summary}</p>
      )}
    </div>
  );
}

export function AIError({ error, onRetry }: { error: TaskError; onRetry: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div
      className="vc-pop corner-marks panel w-full max-w-xl px-5 py-4"
      style={{ borderColor: "oklch(0.66 0.19 32 / 0.45)" }}
    >
      <div className="flex items-center gap-2 pb-2">
        <span
          className="h-1.5 w-1.5 rounded-full vc-breathe"
          style={{ background: "var(--destructive)" }}
        />
        <span className="label-tech" style={{ color: "var(--destructive)" }}>
          Task Interrupted
        </span>
      </div>
      <p className="text-[0.9rem] text-foreground/90">
        <span className="capitalize">{error.agent}</span> — {error.message}
      </p>
      <p className="mt-1 font-tech text-[0.625rem] text-muted-foreground">
        REASON · {error.reason}
      </p>

      <div className="mt-4 flex items-center gap-2 border-t border-border pt-3">
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-1.5 rounded-sm border border-cyan/50 px-2.5 py-1 font-tech text-[0.625rem] tracking-[0.16em] text-cyan transition-colors hover:bg-cyan/10"
        >
          <RotateCw className="h-3 w-3" /> RETRY
        </button>
        {error.detail && (
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            className="inline-flex items-center gap-1 label-tech transition-colors hover:text-foreground"
          >
            Technical detail
            <ChevronDown className={`h-3 w-3 transition-transform ${open ? "rotate-180" : ""}`} />
          </button>
        )}
      </div>
      {open && error.detail && (
        <pre className="vc-in mt-2 max-h-24 overflow-auto rounded-sm border border-border bg-void/60 p-2 font-tech text-[0.5625rem] leading-relaxed text-muted-foreground">
          {error.detail}
        </pre>
      )}
    </div>
  );
}
