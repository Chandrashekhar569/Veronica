import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Globe, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { api, type RoundId } from "@/lib/interview/api";
import { Chip, Empty, ErrorNote, HudPanel, Spinner } from "./shared";

const TYPES: (RoundId | "all")[] = [
  "all",
  "technical",
  "behavioral",
  "system_design",
  "coding",
  "resume",
  "intro",
];

export function QuestionBank() {
  const { data, error, isLoading } = useQuery({ queryKey: ["iv-bank"], queryFn: api.questionBank });
  const [term, setTerm] = useState("");
  const [type, setType] = useState<(typeof TYPES)[number]>("all");

  const rows = useMemo(() => {
    const t = term.trim().toLowerCase();
    return (data?.questions ?? []).filter(
      (q) =>
        (type === "all" || q.type === type) &&
        (!t ||
          q.question.toLowerCase().includes(t) ||
          q.topic.toLowerCase().includes(t) ||
          q.research.includes(t)),
    );
  }, [data, term, type]);

  if (isLoading) return <Spinner label="Loading question bank…" />;
  if (error || !data) return <ErrorNote error={error} />;

  return (
    <HudPanel
      title={`Real questions · ${rows.length}`}
      icon={<Globe className="h-3.5 w-3.5" />}
      bodyClass="space-y-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative min-w-56 flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <input
            value={term}
            onChange={(e) => setTerm(e.target.value)}
            placeholder="Search questions, topics, companies…"
            aria-label="Search questions"
            className="w-full rounded-lg border border-white/12 bg-black/30 py-2 pl-8 pr-3 text-sm focus:border-cyan/60 focus:outline-none"
          />
        </label>
        <div className="flex flex-wrap gap-1">
          {TYPES.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={type === t}
              onClick={() => setType(t)}
              className={`rounded-full border px-2.5 py-1 text-[0.7rem] capitalize ${type === t ? "border-cyan/60 text-cyan" : "border-white/10 text-muted-foreground"}`}
            >
              {t.replace("_", " ")}
            </button>
          ))}
        </div>
      </div>
      {rows.length === 0 ? (
        <Empty>
          {data.questions.length === 0
            ? "Run an interview with internet research on — every real question found is saved here."
            : "No matches."}
        </Empty>
      ) : (
        <ul className="divide-y divide-white/[0.06]">
          {rows.map((q, i) => (
            <li key={i} className="flex gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="text-[0.9rem]">{q.question}</p>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[0.68rem] text-muted-foreground">
                  <Chip color="var(--cyan)">{q.type.replace("_", " ")}</Chip>
                  {q.topic && <span>{q.topic}</span>}
                  <span>· {q.research.replace(/-/g, " ")}</span>
                </div>
              </div>
              {q.source_url && (
                <a
                  href={q.source_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  title={q.source_title}
                  className="shrink-0 self-start p-1 text-muted-foreground hover:text-cyan"
                  aria-label="Open source"
                >
                  <ExternalLink className="h-4 w-4" />
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </HudPanel>
  );
}
