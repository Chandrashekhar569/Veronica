import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, Layers, Mic, MicOff, Trash2 } from "lucide-react";
import { useCallback, useState } from "react";
import { api, scoreColor } from "@/lib/interview/api";
import { Btn, Chip, Empty, ErrorNote, HudPanel, RichText, Spinner, useDictation } from "./shared";

const GRADES = [
  { q: 1, label: "Forgot", color: "var(--destructive)" },
  { q: 3, label: "Hard", color: "var(--warn)" },
  { q: 4, label: "Good", color: "var(--cyan)" },
  { q: 5, label: "Easy", color: "var(--signal)" },
];

export function ReviewDeck() {
  const qc = useQueryClient();
  const [showAll, setShowAll] = useState(false);
  const { data, error, isLoading } = useQuery({
    queryKey: ["iv-review", showAll],
    queryFn: () => api.review(!showAll),
  });
  const [revealed, setRevealed] = useState(false);
  const [attempt, setAttempt] = useState("");
  const dictation = useDictation(
    useCallback((t: string) => setAttempt((a) => `${a} ${t}`.trim()), []),
  );

  const refresh = () => {
    setRevealed(false);
    setAttempt("");
    dictation.stop();
    qc.invalidateQueries({ queryKey: ["iv-review"] });
    qc.invalidateQueries({ queryKey: ["iv-dashboard"] });
  };

  if (isLoading) return <Spinner label="Loading deck…" />;
  if (error || !data) return <ErrorNote error={error} />;
  const card = data.cards[0];

  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <HudPanel
        title={showAll ? "All cards" : "Due today"}
        icon={<Layers className="h-3.5 w-3.5" />}
        right={
          <button
            type="button"
            className="text-[0.7rem] text-cyan hover:underline"
            onClick={() => setShowAll((v) => !v)}
          >
            {showAll ? "Due only" : "Show all"}
          </button>
        }
        bodyClass="space-y-3"
      >
        {!card ? (
          <Empty>Nothing due. Weak answers from your interviews land here automatically.</Empty>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Chip color="var(--cyan)">{card.round}</Chip>
              {card.company && <Chip>{card.company}</Chip>}
              <span className="text-[0.7rem] text-muted-foreground">
                last score{" "}
                <b className="hud-mono" style={{ color: scoreColor(card.last_score) }}>
                  {card.last_score}
                </b>{" "}
                · {data.cards.length} in queue
              </span>
            </div>
            <p className="text-lg leading-relaxed">{card.question}</p>
            <textarea
              value={attempt}
              onChange={(e) => setAttempt(e.target.value)}
              aria-label="Your attempt"
              placeholder="Answer from memory first (optional), then reveal."
              className="min-h-24 w-full rounded-lg border border-white/12 bg-black/30 p-3 text-sm focus:border-cyan/60 focus:outline-none"
            />
            <div className="flex flex-wrap gap-2">
              {dictation.supported && (
                <Btn onClick={dictation.toggle}>
                  {dictation.listening ? (
                    <MicOff className="h-4 w-4" />
                  ) : (
                    <Mic className="h-4 w-4" />
                  )}{" "}
                  {dictation.listening ? "Stop" : "Speak"}
                </Btn>
              )}
              {!revealed && (
                <Btn variant="primary" onClick={() => setRevealed(true)}>
                  <Eye className="h-4 w-4" /> Reveal model answer
                </Btn>
              )}
              <Btn
                variant="danger"
                className="ml-auto"
                aria-label="Remove card"
                onClick={async () => {
                  await api.deleteCard(card.id);
                  refresh();
                }}
              >
                <Trash2 className="h-4 w-4" />
              </Btn>
            </div>
            {revealed && (
              <div className="space-y-3">
                <p className="whitespace-pre-wrap rounded-md bg-black/30 p-3 text-[0.88rem] leading-relaxed">
                  {card.ideal_answer ? (
                    <RichText text={card.ideal_answer} />
                  ) : (
                    "No model answer saved."
                  )}
                </p>
                {card.gaps.length > 0 && (
                  <div className="text-[0.8rem]">
                    <span className="text-muted-foreground">Last time you missed: </span>
                    {card.gaps.join("; ")}
                  </div>
                )}
                <div>
                  <div className="mb-1.5 text-[0.65rem] uppercase tracking-[0.14em] text-muted-foreground">
                    How well did you know it?
                  </div>
                  <div className="grid grid-cols-4 gap-2">
                    {GRADES.map((g) => (
                      <button
                        key={g.q}
                        type="button"
                        onClick={async () => {
                          await api.grade(card.id, g.q);
                          refresh();
                        }}
                        className="rounded-md border py-2 text-sm font-medium hover:brightness-125"
                        style={{
                          color: g.color,
                          borderColor: `color-mix(in oklch, ${g.color} 45%, transparent)`,
                        }}
                      >
                        {g.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </HudPanel>

      <HudPanel title="Queue" bodyClass="max-h-[70vh] overflow-auto">
        {data.cards.length === 0 ? (
          <Empty>Empty.</Empty>
        ) : (
          <ul className="divide-y divide-white/[0.06]">
            {data.cards.map((c) => (
              <li key={c.id} className="flex items-center gap-3 py-2 text-[0.8rem]">
                <span
                  className="hud-mono w-7 text-right"
                  style={{ color: scoreColor(c.last_score) }}
                >
                  {c.last_score}
                </span>
                <span className="min-w-0 flex-1 truncate">{c.question}</span>
                <span className="hud-mono shrink-0 text-[0.68rem] text-muted-foreground">
                  {c.due}
                </span>
              </li>
            ))}
          </ul>
        )}
      </HudPanel>
    </div>
  );
}
