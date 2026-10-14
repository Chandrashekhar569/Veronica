import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { scoreColor, type Activity } from "@/lib/interview/api";

export { HudPanel } from "@/components/command-center/Panels";

export function ScoreRing({
  score,
  size = 88,
  label,
}: {
  score: number | null | undefined;
  size?: number;
  label?: string;
}) {
  const r = size / 2 - 7;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(100, score ?? 0)) / 100;
  const color = scoreColor(score);
  return (
    <div className="relative inline-flex shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90" aria-hidden>
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="oklch(1 0 0 / 8%)"
          strokeWidth={6}
        />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={color}
          strokeWidth={6}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          style={{
            transition: "stroke-dashoffset 600ms ease",
            filter: `drop-shadow(0 0 6px ${color})`,
          }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="hud-mono font-semibold" style={{ color, fontSize: size * 0.28 }}>
          {score ?? "—"}
        </span>
        {label && (
          <span className="text-[0.55rem] uppercase tracking-[0.16em] text-muted-foreground">
            {label}
          </span>
        )}
      </div>
    </div>
  );
}

export function Kpi({
  label,
  value,
  hint,
  icon,
  color,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  color?: string | undefined;
}) {
  return (
    <div className="hud px-4 py-3">
      <div className="flex items-center justify-between text-[0.6rem] uppercase tracking-[0.16em] text-muted-foreground">
        {label}
        {icon && <span className="text-cyan">{icon}</span>}
      </div>
      <div className="hud-mono mt-1 text-2xl font-semibold" style={{ color }}>
        {value}
      </div>
      {hint && <div className="mt-0.5 text-[0.7rem] text-muted-foreground">{hint}</div>}
    </div>
  );
}

export function Chip({ children, color }: { children: ReactNode; color?: string | undefined }) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[0.62rem] uppercase tracking-[0.12em]"
      style={{
        color: color ?? "var(--muted-foreground)",
        borderColor: color
          ? `color-mix(in oklch, ${color} 40%, transparent)`
          : "oklch(1 0 0 / 12%)",
      }}
    >
      {children}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-muted-foreground">{children}</p>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin text-cyan" /> {label}
    </span>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p
      role="alert"
      className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
    >
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

const AGENT_COLOR: Record<string, string> = {
  researcher: "var(--cyan)",
  resume: "var(--violet)",
  planner: "var(--accent)",
  interviewer: "var(--signal)",
  evaluator: "var(--warn)",
  coach: "var(--signal)",
  system: "var(--destructive)",
};

export function ActivityFeed({ items, max = 12 }: { items: Activity[]; max?: number }) {
  const shown = items.slice(-max).reverse();
  if (!shown.length) return <Empty>No agent activity yet.</Empty>;
  return (
    <ol className="space-y-1.5" aria-live="polite">
      {shown.map((a, i) => (
        <li key={`${a.at}-${i}`} className="flex gap-2 text-[0.75rem] leading-snug">
          <span className="hud-mono shrink-0 text-muted-foreground">{a.at.slice(11, 19)}</span>
          <span
            className="shrink-0 font-medium uppercase tracking-wider"
            style={{ color: AGENT_COLOR[a.agent] ?? "var(--cyan)" }}
          >
            {a.agent}
          </span>
          <span
            className={`min-w-0 [overflow-wrap:anywhere] ${a.tone === "error" ? "text-destructive" : "text-foreground/85"}`}
          >
            {a.message}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function Btn({
  children,
  variant = "ghost",
  className = "",
  ...rest
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" }) {
  const styles = {
    primary:
      "bg-gradient-to-r from-[#4aa3ff] to-[#2f5bff] text-white shadow-[0_0_18px_oklch(0.7_0.18_250/40%)] hover:brightness-110",
    ghost: "border border-white/12 bg-white/[0.03] text-foreground hover:bg-white/[0.07]",
    danger: "border border-destructive/40 text-destructive hover:bg-destructive/10",
  }[variant];
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${styles} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}

/* ── Voice ───────────────────────────────────────────────────────────────── */

type Rec = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start(): void;
  stop(): void;
  onresult:
    | ((e: {
        resultIndex: number;
        results: ArrayLike<{ isFinal: boolean } & ArrayLike<{ transcript: string }>>;
      }) => void)
    | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
};

/** Continuous dictation for long answers. `onFinal` receives each finished phrase. */
export function useDictation(onFinal: (text: string) => void) {
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const recRef = useRef<Rec | null>(null);
  const wantRef = useRef(false);
  const cbRef = useRef(onFinal);
  useEffect(() => {
    cbRef.current = onFinal;
  }, [onFinal]);

  useEffect(() => {
    const w = window as unknown as {
      SpeechRecognition?: new () => Rec;
      webkitSpeechRecognition?: new () => Rec;
    };
    const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
    if (!Ctor) return;
    setSupported(true);
    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.continuous = true;
    rec.interimResults = true;
    rec.onresult = (e) => {
      let live = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        if (!res) continue;
        const text = res[0]?.transcript ?? "";
        if (res.isFinal) cbRef.current(text.trim());
        else live += text;
      }
      setInterim(live);
    };
    // Chrome ends sessions after silence; restart while the user still wants to talk.
    rec.onend = () => {
      setInterim("");
      if (wantRef.current) {
        try {
          rec.start();
          return;
        } catch {
          /* fall through */
        }
      }
      setListening(false);
    };
    rec.onerror = () => undefined;
    recRef.current = rec;
    return () => {
      wantRef.current = false;
      try {
        rec.stop();
      } catch {
        /* noop */
      }
    };
  }, []);

  const start = useCallback(() => {
    if (!recRef.current) return;
    wantRef.current = true;
    try {
      recRef.current.start();
      setListening(true);
    } catch {
      setListening(true);
    }
  }, []);
  const stop = useCallback(() => {
    wantRef.current = false;
    recRef.current?.stop();
    setListening(false);
  }, []);

  return { supported, listening, interim, start, stop, toggle: listening ? stop : start };
}

export function speak(text: string, enabled: boolean) {
  if (!enabled || typeof window === "undefined" || !("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.rate = 1;
  u.pitch = 1;
  const voice = window.speechSynthesis
    .getVoices()
    .find((v) => /en-(IN|GB|US)/.test(v.lang) && /female|zira|heera|google/i.test(v.name));
  if (voice) u.voice = voice;
  window.speechSynthesis.speak(u);
}

export function stopSpeaking() {
  if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
}

export function fmtTime(s: number) {
  const m = Math.floor(Math.abs(s) / 60);
  const sec = Math.floor(Math.abs(s) % 60);
  return `${s < 0 ? "-" : ""}${m}:${sec.toString().padStart(2, "0")}`;
}

export function fmtDate(iso: string) {
  const d = new Date(iso);
  return (
    d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }) +
    " · " +
    d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
  );
}

/** Renders LLM text with **bold** spans; keep the parent `whitespace-pre-wrap`. */
export function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
        part.startsWith("**") && part.endsWith("**") ? (
          <strong key={i} className="font-semibold text-foreground">
            {part.slice(2, -2)}
          </strong>
        ) : (
          part
        ),
      )}
    </>
  );
}
