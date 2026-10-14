/** Content Autopilot API (veronica/content/content_autopilot.py, proxied as /ap-api by the Vite dev server). */

export type StepStatus =
  | "running"
  | "done"
  | "skipped"
  | "waiting"
  | "failed"
  | "needs_user"
  | "busy"
  | "interrupted"
  | string;

export type Step = {
  id: string;
  title: string;
  what: string;
  enabled: boolean;
  status?: StepStatus;
  summary?: string;
  started_at?: string;
  finished_at?: string;
  seconds?: number;
  youtube_url?: string;
  facebook_url?: string;
};

export type Kpi = { value: number; change: number | null };
export type Insight = { platform: string; title: string; detail: string; impact: string };
export type Action = {
  platform: string;
  title: string;
  why: string;
  how: string;
  owner: string;
  effort?: string;
};
export type Strategy = {
  generated_at?: string;
  engine?: string;
  summary?: string;
  health?: Record<string, number>;
  insights?: Insight[];
  actions?: Action[];
  content_rules?: Record<string, string[]>;
  story_theme_priority?: string[];
  title_formula?: Record<string, string>;
  best_post_hours_ist?: number[];
  experiments?: { hypothesis: string; change: string; metric: string; check_after_days?: number }[];
  data_errors?: Record<string, string>;
};

export type Story = {
  slug: string;
  title: string;
  title_hi?: string;
  theme?: string;
  status: string;
  step?: string;
  created?: string;
  posted_at?: string;
  facebook_url?: string;
};

export type Dashboard = {
  now: string;
  config: { enabled: boolean; interval_min: number; steps: Record<string, boolean> };
  steps: Step[];
  cycle: { running: boolean; started_at?: string; finished_at?: string; next_at?: string };
  browser_step: string;
  language: string;
  voice: string;
  hackerrank: {
    posted: number;
    runs: {
      date: string;
      name: string;
      status: string;
      step?: string;
      youtube_url?: string;
      facebook_url?: string;
      error?: string;
    }[];
    queued: { slug: string; notebook_url?: string; ready_after?: string | null } | null;
  };
  stories: Story[];
  growth: {
    status: { state: string; error?: string; since?: string; at?: string };
    kpis: Record<string, Record<string, Kpi>>;
    strategy: Strategy;
    youtube_daily: { day: string; views: number; subs: number; minutes: number }[];
    storyvault_daily: { day: string; reach: number }[];
    main_daily: { day: string; reach: number }[];
    snapshots: number;
  };
  connections: { youtube_api: boolean };
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/ap-api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!r.ok) throw new Error(`Autopilot API ${r.status}`);
  return r.json() as Promise<T>;
}

export const autopilot = {
  state: () => call<Dashboard>("/api/state"),
  memory: () => call<{ memory: string }>("/api/memory"),
  run: (step?: string) =>
    call<{ status: string; summary?: string }>("/api/run", {
      method: "POST",
      body: JSON.stringify(step ? { step } : {}),
    }),
  config: (body: { enabled?: boolean; steps?: Record<string, boolean> }) =>
    call<Dashboard["config"]>("/api/config", { method: "POST", body: JSON.stringify(body) }),
};

export const STATUS_META: Record<string, { label: string; color: string; hint: string }> = {
  running: { label: "Running", color: "var(--cyan)", hint: "Working on it right now" },
  done: { label: "Done", color: "var(--signal)", hint: "Finished for today" },
  skipped: { label: "Nothing to do", color: "var(--muted-foreground)", hint: "Nothing was waiting" },
  waiting: { label: "Waiting", color: "var(--warn)", hint: "NotebookLM is still making the video" },
  waiting_video: { label: "Waiting", color: "var(--warn)", hint: "NotebookLM is still making the video" },
  failed: { label: "Failed", color: "var(--destructive)", hint: "Retries on the next hourly check" },
  needs_user: { label: "Needs you", color: "var(--violet)", hint: "Something only you can fix" },
  busy: { label: "Busy", color: "var(--warn)", hint: "Browser busy with another video; retries soon" },
  interrupted: { label: "Paused", color: "var(--warn)", hint: "Veronica closed; resumes next start" },
  queued: { label: "With NotebookLM", color: "var(--cyan)", hint: "Video being generated" },
  researched: { label: "Script ready", color: "var(--warn)", hint: "Waiting to be assigned" },
  ready_to_post: { label: "Ready to post", color: "var(--signal)", hint: "Posts on the next run" },
  posted: { label: "Posted", color: "var(--signal)", hint: "Live on the Page" },
  uploaded: { label: "Posted", color: "var(--signal)", hint: "Live on YouTube" },
};

export const statusMeta = (s?: string) =>
  STATUS_META[s ?? ""] ?? {
    label: s ? s.replace(/_/g, " ") : "Not run yet",
    color: "var(--muted-foreground)",
    hint: "Runs on the next cycle",
  };

export const PLATFORM_LABEL: Record<string, string> = {
  youtube: "YouTube",
  facebook_main: "A CS Tech (FB)",
  facebook_storyvault: "The Story Vault (FB)",
  all: "All platforms",
};

export function ago(iso?: string | null): string {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  const d = (Date.now() - t) / 1000;
  const fut = d < 0;
  const a = Math.abs(d);
  const txt =
    a < 60
      ? `${Math.round(a)}s`
      : a < 3600
        ? `${Math.round(a / 60)} min`
        : a < 86400
          ? `${Math.round(a / 3600)} h`
          : `${Math.round(a / 86400)} d`;
  return fut ? `in ${txt}` : `${txt} ago`;
}
