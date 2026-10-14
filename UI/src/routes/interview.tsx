import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Globe,
  LayoutDashboard,
  Layers,
  Loader2,
  Mic,
  Plus,
  RefreshCw,
} from "lucide-react";
import { useEffect, useRef } from "react";
import { Dashboard } from "@/components/interview/Dashboard";
import { QuestionBank } from "@/components/interview/QuestionBank";
import { ReviewDeck } from "@/components/interview/ReviewDeck";
import { Room } from "@/components/interview/Room";
import { Setup } from "@/components/interview/Setup";
import { Btn } from "@/components/interview/shared";
import { api } from "@/lib/interview/api";

const TABS = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "new", label: "New interview", icon: Plus },
  { id: "review", label: "Review deck", icon: Layers },
  { id: "bank", label: "Question bank", icon: Globe },
] as const;
type Tab = (typeof TABS)[number]["id"];

type Search = { tab?: Tab | undefined; s?: string | undefined };

export const Route = createFileRoute("/interview")({
  validateSearch: (raw: Record<string, unknown>): Search => ({
    tab: TABS.some((t) => t.id === raw["tab"]) ? (raw["tab"] as Tab) : undefined,
    s: typeof raw["s"] === "string" && /^[a-f0-9]{12}$/.test(raw["s"]) ? raw["s"] : undefined,
  }),
  head: () => ({
    meta: [
      { title: "Interview Studio · Veronica" },
      {
        name: "description",
        content:
          "AI mock interviews built from real reported questions, with scoring, reports and spaced review.",
      },
    ],
  }),
  component: InterviewStudio,
});

function InterviewStudio() {
  const { tab = "dashboard", s } = Route.useSearch();
  const navigate = useNavigate({ from: "/interview" });
  const qc = useQueryClient();
  const health = useQuery({
    queryKey: ["iv-health"],
    queryFn: api.health,
    retry: false,
    // Poll fast while the backend is (re)starting, slowly once it is up.
    refetchInterval: (q) => (q.state.status === "success" ? 15_000 : 2_500),
  });
  const online = health.status === "success";
  // The UI dev server boots the API alongside itself; allow ~20s before calling it down.
  const starting = !online && health.errorUpdateCount < 8;

  // Back online: refetch whatever failed while the backend was down.
  const wasOnline = useRef(online);
  useEffect(() => {
    if (online && !wasOnline.current) {
      qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "iv-health" });
    }
    wasOnline.current = online;
  }, [online, qc]);

  const go = (next: Search) => navigate({ search: next });
  const openSession = (id: string) => go({ s: id });

  let content: React.ReactNode = null;
  if (tab === "new" && !s) content = <Setup onStarted={openSession} online={online} />;
  else if (!online)
    content = null; // the banner explains; no endless spinners
  else if (s) content = <Room id={s} onExit={() => go({ tab: "dashboard" })} />;
  else if (tab === "review") content = <ReviewDeck />;
  else if (tab === "bank") content = <QuestionBank />;
  else
    content = (
      <Dashboard
        onOpen={openSession}
        onNew={() => go({ tab: "new" })}
        onReview={() => go({ tab: "review" })}
      />
    );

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
          <Mic className="h-4 w-4" strokeWidth={2.4} />
        </span>
        <div className="leading-tight">
          <div className="font-display text-[1.05rem] font-semibold tracking-[0.18em]">
            INTERVIEW STUDIO
          </div>
          <div className="text-[0.56rem] uppercase tracking-[0.2em] text-muted-foreground">
            Research · Interview · Evaluate · Coach
          </div>
        </div>
        <nav className="ml-auto flex flex-wrap gap-6" aria-label="Interview Studio">
          {TABS.map((t) => (
            <button
              type="button"
              key={t.id}
              className="mode-tab"
              aria-current={!s && tab === t.id ? "true" : undefined}
              onClick={() => go({ tab: t.id })}
            >
              <t.icon className="h-3.5 w-3.5" />
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="relative z-10 mx-auto max-w-[1400px] px-4 pb-10 pt-2">
        {!online && <ConnectionBanner starting={starting} onRetry={() => health.refetch()} />}
        {content}
      </main>
    </div>
  );
}

function ConnectionBanner({ starting, onRetry }: { starting: boolean; onRetry: () => void }) {
  if (starting) {
    return (
      <div role="status" className="hud mb-3 flex items-center gap-3 p-4 text-sm">
        <Loader2 className="h-4 w-4 animate-spin text-cyan" />
        <span>
          Connecting to the Interview Studio backend…{" "}
          <span className="text-muted-foreground">It starts automatically with the UI.</span>
        </span>
      </div>
    );
  }
  return (
    <div role="alert" className="hud mb-3 flex flex-wrap items-center gap-4 p-4 text-sm">
      <div className="min-w-0 flex-1">
        <p className="font-medium text-warn">Interview Studio backend is not running</p>
        <p className="mt-1 text-muted-foreground">
          It normally starts with <code className="hud-mono text-foreground">npm run dev</code> —
          check that terminal for <code className="hud-mono">[interview-api]</code> errors. Or start
          it yourself from the Veronica folder:{" "}
          <code className="hud-mono text-foreground">
            {".venv\\Scripts\\python interview_api.py"}
          </code>
          . This page reconnects on its own.
        </p>
      </div>
      <Btn onClick={onRetry}>
        <RefreshCw className="h-4 w-4" /> Retry now
      </Btn>
    </div>
  );
}
