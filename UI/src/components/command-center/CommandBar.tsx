import { useEffect, useRef, useState } from "react";
import { ArrowUp, Mic, Square } from "lucide-react";

interface Props {
  busy: boolean;
  listening: boolean;
  onSubmit: (text: string) => void;
  onAbort: () => void;
  onVoice: () => void;
  voiceSupported: boolean;
}

export function CommandBar({ busy, listening, onSubmit, onAbort, onVoice, voiceSupported }: Props) {
  const [value, setValue] = useState("");
  const [focused, setFocused] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement !== inputRef.current) {
        e.preventDefault();
        inputRef.current?.focus();
      }
      if (e.key === "Escape" && busy) onAbort();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onAbort]);

  const submit = () => {
    const text = value.trim();
    // A new directive supersedes whatever is running, so being busy is not a
    // reason to refuse input — only an empty box is.
    if (!text) return;
    onSubmit(text);
    setValue("");
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className="corner-marks relative w-full"
    >
      <div
        className="relative flex items-center gap-3 overflow-hidden panel px-4 py-3 transition-all duration-300"
        style={{
          borderColor: focused ? "oklch(0.82 0.14 202 / 0.55)" : undefined,
          boxShadow: focused
            ? "0 0 0 1px oklch(0.82 0.14 202 / 0.2), 0 10px 40px oklch(0.1 0.02 260 / 0.6)"
            : undefined,
        }}
      >
        {busy && (
          <span
            className="pointer-events-none absolute inset-x-0 top-0 h-px w-1/3"
            style={{
              background: "linear-gradient(90deg, transparent, var(--cyan), transparent)",
              animation: "vc-sweep 1.6s linear infinite",
            }}
            aria-hidden
          />
        )}
        <span className="font-tech text-[0.625rem] tracking-[0.2em] text-cyan/70" aria-hidden>
          &gt;
        </span>
        <input
          ref={inputRef}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          aria-label="Command input"
          placeholder={
            busy
              ? "Running — type to issue a new directive, or Esc to abort"
              : "Issue a directive to Veronica…   (press / to focus)"
          }
          className="min-w-0 flex-1 bg-transparent text-[0.9rem] text-foreground placeholder:text-muted-foreground/60 focus:outline-none"
        />

        {voiceSupported && (
          <button
            type="button"
            onClick={onVoice}
            aria-label={listening ? "Stop voice capture" : "Start voice capture"}
            title={listening ? "Stop voice capture" : "Voice command"}
            className="rounded-sm border border-border p-1.5 text-muted-foreground transition-colors hover:border-cyan/60 hover:text-cyan"
            style={listening ? { color: "var(--cyan)", borderColor: "var(--cyan)" } : undefined}
          >
            <Mic className={`h-3.5 w-3.5 ${listening ? "vc-breathe" : ""}`} />
          </button>
        )}

        {busy && (
          <button
            type="button"
            onClick={onAbort}
            aria-label="Abort execution"
            title="Abort (Esc)"
            className="rounded-sm border border-destructive/50 p-1.5 text-destructive transition-colors hover:bg-destructive/10"
          >
            <Square className="h-3.5 w-3.5" />
          </button>
        )}

        <button
          type="submit"
          aria-label="Execute command"
          title="Execute (Enter)"
          disabled={!value.trim()}
          className="rounded-sm border border-cyan/50 p-1.5 text-cyan transition-all hover:bg-cyan/10 disabled:opacity-30"
        >
          <ArrowUp className="h-3.5 w-3.5" />
        </button>
      </div>
    </form>
  );
}
