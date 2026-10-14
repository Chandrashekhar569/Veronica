import { useQuery } from "@tanstack/react-query";
import { BookOpen, FileText, Globe, Rocket, Settings2 } from "lucide-react";
import { useState } from "react";
import {
  api,
  type InterviewConfig,
  type Level,
  type Persona,
  type RoundId,
} from "@/lib/interview/api";
import { Btn, ErrorNote, HudPanel } from "./shared";

const ROUND_ORDER: RoundId[] = [
  "intro",
  "resume",
  "technical",
  "system_design",
  "coding",
  "behavioral",
];
const LEVELS: Level[] = ["intern", "junior", "mid", "senior", "lead"];
const PERSONA_LABEL: Record<Persona, string> = {
  friendly: "Friendly",
  neutral: "Neutral",
  tough: "Bar-raiser",
};

const PRESETS: { label: string; cfg: Partial<InterviewConfig> }[] = [
  {
    label: "Quick 15-min screen",
    cfg: {
      rounds: ["intro", "technical"],
      num_questions: 4,
      persona: "friendly",
      mode: "practice",
    },
  },
  {
    label: "Full onsite loop",
    cfg: {
      rounds: ["intro", "resume", "technical", "system_design", "coding", "behavioral"],
      num_questions: 12,
      persona: "neutral",
      mode: "real",
    },
  },
  { label: "Behavioral only", cfg: { rounds: ["behavioral"], num_questions: 5, mode: "practice" } },
  {
    label: "Bar-raiser technical",
    cfg: {
      rounds: ["technical", "system_design"],
      num_questions: 6,
      persona: "tough",
      mode: "real",
    },
  },
];

const field =
  "w-full rounded-lg border border-white/12 bg-black/30 px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground/70 focus:border-cyan/60 focus:outline-none focus:ring-2 focus:ring-ring/40";

function Toggle({
  checked,
  onChange,
  label,
  hint,
  icon,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hint: string;
  icon: React.ReactNode;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-white/10 bg-white/[0.02] p-3 hover:bg-white/[0.04]">
      <input
        type="checkbox"
        className="mt-1 accent-[var(--cyan)]"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="flex items-center gap-1.5 text-sm font-medium">
          <span className="text-cyan">{icon}</span>
          {label}
        </span>
        <span className="block text-[0.72rem] text-muted-foreground">{hint}</span>
      </span>
    </label>
  );
}

const ROUND_LABEL: Record<RoundId, string> = {
  intro: "Introduction & motivation",
  resume: "Resume / project deep-dive",
  technical: "Technical fundamentals",
  system_design: "System / ML design",
  coding: "Coding & problem solving",
  behavioral: "Behavioral (STAR)",
};

export function Setup({ onStarted, online }: { onStarted: (id: string) => void; online: boolean }) {
  const profile = useQuery({
    queryKey: ["iv-profile"],
    queryFn: api.profile,
    retry: false,
    enabled: online,
  });
  const known = Boolean(profile.data);
  const [cfg, setCfg] = useState<InterviewConfig>({
    company: "",
    role: "AI Engineer",
    level: "mid",
    job_description: "",
    rounds: ["intro", "resume", "technical", "system_design", "behavioral"],
    persona: "neutral",
    mode: "real",
    num_questions: 8,
    focus_skills: [],
    use_web: true,
    use_books: true,
    use_resume: true,
    time_per_question: 180,
  });
  const [skills, setSkills] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const set = <K extends keyof InterviewConfig>(k: K, v: InterviewConfig[K]) =>
    setCfg((c) => ({ ...c, [k]: v }));

  const toggleRound = (r: RoundId) =>
    set(
      "rounds",
      cfg.rounds.includes(r)
        ? cfg.rounds.filter((x) => x !== r)
        : ROUND_ORDER.filter((x) => x === r || cfg.rounds.includes(x)),
    );

  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const s = await api.createSession({
        ...cfg,
        focus_skills: skills
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      onStarted(s.id);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  const rounds = profile.data?.rounds;

  return (
    <form onSubmit={start} className="grid gap-3 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
      <HudPanel title="Target role" icon={<Rocket className="h-3.5 w-3.5" />} bodyClass="space-y-3">
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => setCfg((c) => ({ ...c, ...p.cfg }))}
              className="rounded-full border border-white/12 px-3 py-1 text-[0.72rem] text-muted-foreground hover:border-cyan/50 hover:text-foreground"
            >
              {p.label}
            </button>
          ))}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1">
            <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Company
            </span>
            <input
              className={field}
              value={cfg.company}
              onChange={(e) => set("company", e.target.value)}
              placeholder="e.g. Google, Infosys, a startup"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Role
            </span>
            <input
              className={field}
              required
              value={cfg.role}
              onChange={(e) => set("role", e.target.value)}
              list="iv-roles"
            />
            <datalist id="iv-roles">
              {(profile.data?.target_roles ?? []).map((r) => (
                <option key={r} value={r} />
              ))}
            </datalist>
          </label>
        </div>
        <div>
          <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
            Seniority
          </span>
          <div className="mt-1 flex flex-wrap gap-1.5" role="radiogroup">
            {LEVELS.map((l) => (
              <button
                key={l}
                type="button"
                role="radio"
                aria-checked={cfg.level === l}
                onClick={() => set("level", l)}
                className={`rounded-md border px-3 py-1.5 text-sm capitalize ${cfg.level === l ? "border-cyan/70 bg-cyan/10 text-cyan" : "border-white/10 text-muted-foreground hover:text-foreground"}`}
              >
                {l}
              </button>
            ))}
          </div>
        </div>
        <label className="block space-y-1">
          <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
            Focus skills (comma separated)
          </span>
          <input
            className={field}
            value={skills}
            onChange={(e) => setSkills(e.target.value)}
            placeholder="LLMs, RAG, Python, SQL"
          />
        </label>
        <label className="block space-y-1">
          <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
            Job description (optional, recommended)
          </span>
          <textarea
            className={`${field} min-h-32`}
            value={cfg.job_description}
            onChange={(e) => set("job_description", e.target.value)}
            placeholder="Paste the JD — questions get tailored to it."
          />
        </label>
        <div>
          <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
            Rounds
          </span>
          <div className="mt-1 grid gap-1.5 sm:grid-cols-2">
            {ROUND_ORDER.map((r) => (
              <label
                key={r}
                className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-2 text-sm ${cfg.rounds.includes(r) ? "border-cyan/50 bg-cyan/[0.06]" : "border-white/10"}`}
              >
                <input
                  type="checkbox"
                  className="accent-[var(--cyan)]"
                  checked={cfg.rounds.includes(r)}
                  onChange={() => toggleRound(r)}
                />
                {rounds?.[r] ?? ROUND_LABEL[r]}
              </label>
            ))}
          </div>
        </div>
      </HudPanel>

      <div className="space-y-3">
        <HudPanel
          title="Interview style"
          icon={<Settings2 className="h-3.5 w-3.5" />}
          bodyClass="space-y-3"
        >
          <div>
            <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Interviewer
            </span>
            <div className="mt-1 grid grid-cols-3 gap-1.5">
              {(Object.keys(PERSONA_LABEL) as Persona[]).map((p) => (
                <button
                  key={p}
                  type="button"
                  aria-pressed={cfg.persona === p}
                  title={profile.data?.personas[p]}
                  onClick={() => set("persona", p)}
                  className={`rounded-md border px-2 py-1.5 text-sm ${cfg.persona === p ? "border-violet/70 bg-violet/10 text-violet" : "border-white/10 text-muted-foreground"}`}
                >
                  {PERSONA_LABEL[p]}
                </button>
              ))}
            </div>
          </div>
          <div>
            <span className="text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Mode
            </span>
            <div className="mt-1 grid grid-cols-2 gap-1.5">
              {(
                [
                  ["real", "Real interview", "Feedback only at the end"],
                  ["practice", "Practice", "Feedback after each answer"],
                ] as const
              ).map(([m, label, hint]) => (
                <button
                  key={m}
                  type="button"
                  aria-pressed={cfg.mode === m}
                  onClick={() => set("mode", m)}
                  className={`rounded-md border px-3 py-2 text-left ${cfg.mode === m ? "border-cyan/70 bg-cyan/10" : "border-white/10"}`}
                >
                  <div className="text-sm">{label}</div>
                  <div className="text-[0.68rem] text-muted-foreground">{hint}</div>
                </button>
              ))}
            </div>
          </div>
          <label className="block">
            <span className="flex justify-between text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Questions <span className="hud-mono text-foreground">{cfg.num_questions}</span>
            </span>
            <input
              type="range"
              min={3}
              max={20}
              value={cfg.num_questions}
              onChange={(e) => set("num_questions", +e.target.value)}
              className="w-full accent-[var(--cyan)]"
            />
          </label>
          <label className="block">
            <span className="flex justify-between text-[0.7rem] uppercase tracking-[0.14em] text-muted-foreground">
              Time per answer{" "}
              <span className="hud-mono text-foreground">
                {Math.round(cfg.time_per_question / 60)} min
              </span>
            </span>
            <input
              type="range"
              min={60}
              max={600}
              step={30}
              value={cfg.time_per_question}
              onChange={(e) => set("time_per_question", +e.target.value)}
              className="w-full accent-[var(--cyan)]"
            />
          </label>
        </HudPanel>

        <HudPanel title="Sources" icon={<Globe className="h-3.5 w-3.5" />} bodyClass="space-y-2">
          <Toggle
            checked={cfg.use_web}
            onChange={(v) => set("use_web", v)}
            icon={<Globe className="h-3.5 w-3.5" />}
            label="Internet research"
            hint="Real questions from Glassdoor, LeetCode, GfG & interview blogs"
          />
          <Toggle
            checked={cfg.use_resume}
            onChange={(v) => set("use_resume", v)}
            icon={<FileText className="h-3.5 w-3.5" />}
            label="My CV & profile"
            hint={
              !known
                ? "Deep-dive into the projects on your CV"
                : profile.data?.has_cv
                  ? "Deep-dive into your own projects"
                  : "No CV found in CV/ — add a PDF"
            }
          />
          <Toggle
            checked={cfg.use_books}
            onChange={(v) => set("use_books", v)}
            icon={<BookOpen className="h-3.5 w-3.5" />}
            label="My books"
            hint={
              !known
                ? "Grounds technical scoring in your loaded books"
                : profile.data?.books.length
                  ? `Grounds scoring in: ${profile.data.books.join(", ")}`
                  : "No books loaded — scoring uses model knowledge"
            }
          />
        </HudPanel>

        <ErrorNote error={error} />
        <Btn
          type="submit"
          variant="primary"
          className="w-full py-3"
          disabled={!online || busy || cfg.rounds.length === 0 || !cfg.role.trim()}
        >
          <Rocket className="h-4 w-4" />
          {!online ? "Waiting for backend…" : busy ? "Starting…" : "Start interview"}
        </Btn>
      </div>
    </form>
  );
}
