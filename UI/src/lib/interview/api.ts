/**
 * Client for the Interview Studio API (veronica/interview/interview_api.py).
 *
 * Requests go to the same-origin `/iv-api` path, which the Vite dev server
 * proxies to the Python API and keeps running (see UI/interview-backend.ts).
 * Set VITE_INTERVIEW_API to call an API somewhere else directly.
 */
export const API_BASE = (
  (import.meta.env["VITE_INTERVIEW_API"] as string | undefined) ?? "/iv-api"
).replace(/\/$/, "");

export const OFFLINE_MESSAGE = "Interview Studio backend is not reachable.";

export type RoundId = "intro" | "resume" | "technical" | "system_design" | "coding" | "behavioral";
export type Persona = "friendly" | "neutral" | "tough";
export type Level = "intern" | "junior" | "mid" | "senior" | "lead";
export type Dimension = "accuracy" | "depth" | "structure" | "communication" | "relevance";
export const DIMENSIONS: Dimension[] = [
  "accuracy",
  "depth",
  "structure",
  "communication",
  "relevance",
];

export type InterviewConfig = {
  company: string;
  role: string;
  level: Level;
  job_description: string;
  rounds: RoundId[];
  persona: Persona;
  mode: "practice" | "real";
  num_questions: number;
  focus_skills: string[];
  use_web: boolean;
  use_books: boolean;
  use_resume: boolean;
  time_per_question: number;
};

export type Evaluation = {
  hidden?: boolean;
  acknowledgement?: string;
  scores?: Record<Dimension, number>;
  overall?: number;
  verdict?: "strong" | "good" | "fair" | "weak";
  strengths?: string[];
  gaps?: string[];
  ideal_answer?: string;
  tip?: string;
  follow_up?: string | null;
  references?: { book: string; chapter: string; text: string }[];
  offline?: boolean;
};

export type Turn = {
  plan_id: string;
  question: string;
  round: RoundId;
  topic: string;
  is_followup: boolean;
  answer: string;
  answered_at: string;
  duration_s: number | null;
  skipped?: boolean;
  evaluation: Evaluation | null;
  improved_answer?: string;
};

export type CurrentQuestion = {
  plan_id: string;
  question: string;
  round: RoundId;
  topic: string;
  difficulty: "easy" | "medium" | "hard";
  origin: "real" | "resume" | "generated" | "follow-up";
  source_url: string;
  source_title: string;
  is_followup: boolean;
  number: number;
  total: number;
};

export type Activity = {
  at: string;
  agent: string;
  message: string;
  tone: "info" | "agent" | "success" | "error";
};

export type HireSignal =
  "strong_hire" | "hire" | "lean_hire" | "lean_no_hire" | "no_hire" | "no_data";

export type Report = {
  overall_score: number;
  hire_signal: HireSignal;
  summary: string;
  dimension_scores: Record<Dimension, number>;
  round_scores: Partial<Record<RoundId, number>>;
  strengths: string[];
  improvements: { area: string; why: string; how: string }[];
  action_plan: { day: number; focus: string; tasks: string[] }[];
  communication_notes?: string;
  resources: { topic: string; title: string; url: string; book?: boolean }[];
  avg_answer_seconds?: number;
  question_breakdown: {
    question: string;
    round: RoundId;
    score: number;
    verdict: string;
    is_followup: boolean;
  }[];
  generated_at: string;
  /** The coach's write-up failed; scores are valid, the text can be regenerated. */
  partial?: boolean;
};

export type Research = {
  at: string;
  company_brief: string;
  process: string[];
  focus_areas: string[];
  questions: {
    question: string;
    type: RoundId;
    topic: string;
    source_title: string;
    source_url: string;
  }[];
  sources: { title: string; url: string; snippet: string }[];
};

export type Session = {
  id: string;
  created_at: string;
  status: "preparing" | "active" | "completed" | "error";
  busy: null | "preparing" | "evaluating" | "reporting";
  config: InterviewConfig;
  research: Research | null;
  plan: { id: string; round: RoundId; question?: string; origin?: string; source_url?: string }[];
  turns: Turn[];
  cursor: number;
  current: CurrentQuestion | null;
  activity: Activity[];
  report: Report | null;
  error: string | null;
  /** Answer kept after a failed evaluation, so it can be resubmitted. */
  draft?: string | null;
  intro?: string;
  hints_used?: number;
  round_labels: Record<RoundId, string>;
};

export type SessionSummary = {
  id: string;
  created_at: string;
  status: Session["status"];
  company: string;
  role: string;
  level: string;
  mode: string;
  persona: string;
  questions: number;
  planned: number;
  score: number | null;
  hire_signal: HireSignal | null;
};

export type Dashboard = {
  kpis: {
    interviews: number;
    questions_answered: number;
    average_score: number | null;
    best_score: number | null;
    improvement: number | null;
    streak_days: number;
    review_due: number;
    review_total: number;
  };
  trend: { date: string; score: number; company: string; id: string }[];
  dimensions: Record<Dimension, number>;
  rounds: Partial<Record<RoundId, number>>;
  weak_topics: { topic: string; score: number; count: number }[];
  strong_topics: { topic: string; score: number; count: number }[];
  recent_sessions: SessionSummary[];
  round_labels: Record<RoundId, string>;
};

export type ReviewCard = {
  id: string;
  question: string;
  round: RoundId;
  topic: string;
  ideal_answer: string;
  gaps: string[];
  your_answer: string;
  last_score: number;
  company: string;
  due: string;
  reps: number;
  interval: number;
};

export type ProfileInfo = {
  target_roles: string[];
  has_cv: boolean;
  books: string[];
  defaults: InterviewConfig;
  rounds: Record<RoundId, string>;
  personas: Record<Persona, string>;
  levels: Level[];
};

export type BankQuestion = Research["questions"][number] & { research: string; found_at: string };

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
      body: init?.json !== undefined ? JSON.stringify(init.json) : (init?.body ?? null),
    });
  } catch {
    throw new ApiError(OFFLINE_MESSAGE, 0);
  }
  const data = await res.json().catch(() => ({}));
  // While the Python API is down the dev proxy answers 5xx with no JSON body.
  if (!res.ok && !data.error && res.status >= 500) throw new ApiError(OFFLINE_MESSAGE, 0);
  if (!res.ok) throw new ApiError(data.error ?? `HTTP ${res.status}`, res.status);
  return data as T;
}

export const api = {
  health: () => request<{ ok: boolean }>("/api/health"),
  dashboard: () => request<Dashboard>("/api/dashboard"),
  profile: () => request<ProfileInfo>("/api/profile"),
  questionBank: () => request<{ questions: BankQuestion[] }>("/api/question-bank"),
  sessions: () => request<{ sessions: SessionSummary[] }>("/api/sessions"),
  createSession: (config: Partial<InterviewConfig>) =>
    request<Session>("/api/sessions", { method: "POST", json: { config } }),
  session: (id: string) => request<Session>(`/api/sessions/${id}`),
  deleteSession: (id: string) => request(`/api/sessions/${id}`, { method: "DELETE" }),
  answer: (id: string, answer: string, duration_s: number) =>
    request<Session>(`/api/sessions/${id}/answer`, {
      method: "POST",
      json: { answer, duration_s },
    }),
  skip: (id: string) => request<Session>(`/api/sessions/${id}/skip`, { method: "POST" }),
  hint: (id: string) => request<{ hint: string }>(`/api/sessions/${id}/hint`, { method: "POST" }),
  end: (id: string) => request<Session>(`/api/sessions/${id}/end`, { method: "POST" }),
  improve: (id: string, turn_index: number) =>
    request<{ improved_answer: string }>(`/api/sessions/${id}/improve`, {
      method: "POST",
      json: { turn_index },
    }),
  review: (dueOnly: boolean) =>
    request<{ cards: ReviewCard[] }>(`/api/review${dueOnly ? "?due=1" : ""}`),
  grade: (card: string, quality: number) =>
    request<ReviewCard>(`/api/review/${card}/grade`, { method: "POST", json: { quality } }),
  deleteCard: (card: string) => request(`/api/review/${card}`, { method: "DELETE" }),
};

export const HIRE_META: Record<HireSignal, { label: string; color: string }> = {
  strong_hire: { label: "Strong hire", color: "var(--signal)" },
  hire: { label: "Hire", color: "var(--signal)" },
  lean_hire: { label: "Lean hire", color: "var(--cyan)" },
  lean_no_hire: { label: "Lean no hire", color: "var(--warn)" },
  no_hire: { label: "No hire", color: "var(--destructive)" },
  no_data: { label: "No data", color: "var(--muted-foreground)" },
};

export function scoreColor(score: number | null | undefined): string {
  if (score == null) return "var(--muted-foreground)";
  if (score >= 75) return "var(--signal)";
  if (score >= 55) return "var(--cyan)";
  if (score >= 40) return "var(--warn)";
  return "var(--destructive)";
}
