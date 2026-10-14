import type { AgentEvent, ExecutionSource } from "./types";

/**
 * DEMO SOURCE — simulated execution for visual development only.
 * It never claims to talk to a backend. Swap it for `LiveSource`
 * (see live-source.ts) once the Veronica runtime exposes an event stream.
 */

const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("aborted", "AbortError"));
    });
  });

interface Plan {
  agents: { id: string; task: string; actions: string[]; output: string; fail?: boolean }[];
  summary: string;
}

function planFor(command: string): Plan {
  const c = command.toLowerCase();
  const pick: Plan["agents"] = [];
  const has = (...keys: string[]) => keys.some((k) => c.includes(k));

  if (has("mail", "email", "inbox", "gmail")) {
    pick.push({
      id: "mail",
      task: "Scanning inbox and drafting reply",
      actions: ["Authenticating", "Reading threads", "Drafting"],
      output: "Reviewed 14 threads, 1 draft prepared.",
    });
  }
  if (has("code", "bug", "refactor", "script", "build")) {
    pick.push({
      id: "coder",
      task: "Generating and validating code",
      actions: ["Parsing repo", "Writing patch", "Running checks"],
      output: "Patch generated and validated.",
    });
  }
  if (has("doc", "report", "sheet", "slide", "excel", "resume")) {
    pick.push({
      id: "office",
      task: "Composing document artifact",
      actions: ["Building outline", "Rendering document"],
      output: "Document assembled.",
    });
  }
  if (has("youtube", "short", "video")) {
    pick.push({
      id: "youtube",
      task: "Making today's HackerRank Short",
      actions: ["Solving & running tests", "NotebookLM video", "Vertical Short", "Uploading"],
      output: "Short posted to the channel.",
    });
  }
  if (has("open", "system", "file", "shutdown", "volume", "screenshot")) {
    pick.push({
      id: "system",
      task: "Executing local machine operation",
      actions: ["Locating target", "Dispatching command"],
      output: "Local operation dispatched.",
    });
  }

  if (has("interview", "mock", "hr round", "hiring")) {
    pick.push({
      id: "interview",
      task: "Running mock interview round",
      actions: ["question_bank", "evaluating answer", "scoring"],
      output: "Interview round scored with feedback.",
    });
  }
  if (has("english", "teach", "grammar", "speak", "pronounce", "lesson")) {
    pick.push({
      id: "teacher",
      task: "Coaching spoken English",
      actions: ["pronunciation", "grammar_fix", "feedback"],
      output: "Lesson delivered with corrections.",
    });
  }
  if (has("pronounce", "pronunciation", "read aloud", "accent")) {
    pick.push({
      id: "pronunciation",
      task: "Running a V vs W sound drill",
      actions: ["get_pronunciation_drill", "check_read_aloud"],
      output: "Accuracy 86% — 'very' heard as 'wery'.",
    });
  }
  if (has("fluency", "jam", "extempore", "filler")) {
    pick.push({
      id: "fluency",
      task: "Analysing a one-minute JAM answer",
      actions: ["get_speaking_topic", "analyze_fluency"],
      output: "Fluency 78/100 — 6 fillers, 152 wpm.",
    });
  }
  if (has("roleplay", "role play", "scenario", "standup")) {
    pick.push({
      id: "roleplay",
      task: "Playing a client call about a delay",
      actions: ["start_roleplay", "end_roleplay"],
      output: "Roleplay 81/100 — politeness strong, clarity next.",
    });
  }
  if (has("vocab", "words", "revise")) {
    pick.push({
      id: "vocab",
      task: "Reviewing words due today",
      actions: ["review_vocabulary", "grade_vocabulary"],
      output: "5 reviewed, 1 mastered.",
    });
  }
  if (has("polish", "rewrite", "improve my")) {
    pick.push({
      id: "writing",
      task: "Polishing a work email",
      actions: ["improve_writing"],
      output: "4 changes — 'do the needful' made specific.",
    });
  }
  if (has("plan", "progress", "report", "level", "mistakes")) {
    pick.push({
      id: "coach",
      task: "Building today's 15-minute plan",
      actions: ["get_daily_plan", "review_my_mistakes"],
      output: "Plan: drill, vocab, mistakes, roleplay.",
    });
  }
  if (has("weather", "forecast", "rain", "temperature")) {
    pick.push({
      id: "weather",
      task: "Fetching live weather",
      actions: ["geolocate", "weather_service"],
      output: "Forecast retrieved.",
    });
  }
  if (has("job", "naukri", "apply", "vacancy")) {
    pick.push({
      id: "naukri",
      task: "Searching and applying to jobs",
      actions: ["job_search", "auto_apply"],
      output: "12 matching roles found.",
    });
  }

  if (pick.length === 0) {
    pick.push(
      {
        id: "research",
        task: "Retrieving grounded knowledge",
        actions: ["Querying memory", "Ranking sources", "Summarising"],
        output: "6 relevant sources consolidated.",
      },
      {
        id: "browser",
        task: "Verifying against live web",
        actions: ["Opening sources", "Extracting content"],
        output: "3 pages parsed, findings cross-checked.",
      },
    );
  }
  if (pick.length === 1) {
    pick.unshift({
      id: "research",
      task: "Gathering supporting context",
      actions: ["Querying memory", "Ranking sources"],
      output: "Context assembled for execution.",
    });
  }

  const failing = has("simulate failure", "force error", "test error");
  if (failing) pick[pick.length - 1]!.fail = true;

  return {
    agents: pick,
    summary: failing
      ? "Execution interrupted before synthesis."
      : `I analysed the request and completed the operation using ${pick.length} agents.`,
  };
}

export const demoSource: ExecutionSource = {
  kind: "demo",
  async run(command, emit: (e: AgentEvent) => void, signal) {
    const started = Date.now();
    const plan = planFor(command);
    let actionCount = 0;

    // Replay the utterance word by word so the transcript state is exercised.
    const words = command.split(" ");
    emit({ type: "core", state: "listening", phase: "Listening" });
    for (let i = 0; i < words.length; i++) {
      emit({ type: "transcript", text: words.slice(0, i + 1).join(" ") });
      emit({ type: "level", value: 0.35 + Math.random() * 0.55 });
      await wait(85, signal);
    }
    emit({ type: "transcript", text: command, final: true });
    emit({ type: "level", value: 0 });
    await wait(260, signal);

    emit({ type: "core", state: "thinking", phase: "Understanding request" });
    await wait(650, signal);

    emit({ type: "phase", phase: "Creating execution plan" });
    emit({ type: "log", label: "Planning task" });
    await wait(600, signal);

    for (const a of plan.agents) emit({ type: "agent", id: a.id, status: "queued", task: a.task });
    emit({ type: "log", label: `${plan.agents.length} agents activated`, tone: "agent" });
    emit({ type: "core", state: "executing", phase: "Agents executing" });
    await wait(400, signal);

    for (const a of plan.agents) {
      emit({ type: "agent", id: a.id, status: "thinking", task: a.task });
      await wait(450, signal);
      emit({ type: "agent", id: a.id, status: "active" });
      emit({ type: "log", label: `${a.id} agent activated`, tone: "agent" });

      for (const action of a.actions) {
        await wait(420 + Math.random() * 320, signal);
        actionCount += 1;
        emit({ type: "agent", id: a.id, status: "active", action });
      }

      if (a.fail) {
        emit({
          type: "agent",
          id: a.id,
          status: "error",
          error: "Connection timeout after 30s",
        });
        emit({
          type: "error",
          error: {
            agent: `${a.id} agent`,
            message: "Failed to complete operation",
            reason: "Connection timeout",
            detail: `simulated_fault: ${a.id}.execute() exceeded 30000ms deadline`,
          },
        });
        return;
      }

      await wait(300, signal);
      const inputTokens = 800 + Math.floor(Math.random() * 2400);
      const outputTokens = 200 + Math.floor(Math.random() * 1200);
      emit({
        type: "agent",
        id: a.id,
        status: "complete",
        output: a.output,
        tokens: { input: inputTokens, output: outputTokens },
      });
      emit({ type: "log", label: `${a.id} completed`, tone: "success" });
    }

    emit({ type: "core", state: "executing", phase: "Synthesising response" });
    emit({ type: "log", label: "Synthesising response" });
    await wait(700, signal);

    // A representative typed artifact for whichever capability led the run, so
    // the result cards are exercised. The live runtime emits its own.
    const lead = plan.agents.at(-1)!.id;
    if (lead === "mail") {
      emit({
        type: "artifact",
        artifact: {
          kind: "email",
          from: "Priya Sharma",
          subject: "Re: Q3 handover notes",
          body: "Hi Priya — thanks for the notes. I've reviewed the handover and the timeline works. I'll confirm the migration window by Friday.",
        },
      });
    } else if (lead === "coder") {
      emit({
        type: "artifact",
        artifact: {
          kind: "code",
          file: "src/api/handler.py",
          added: 12,
          removed: 4,
          preview: "+ if not token_path.exists():\n+     return None\n-  creds = load(token_path)",
        },
      });
    } else if (lead === "office") {
      emit({
        type: "artifact",
        artifact: { kind: "document", name: "Q3 Report.docx", format: "docx", pages: 8 },
      });
    } else if (lead === "browser" || lead === "research") {
      emit({
        type: "artifact",
        artifact: {
          kind: "sources",
          items: [
            { title: "Official documentation", site: "docs.python.org" },
            { title: "Migration guide 2026", site: "peps.python.org" },
            { title: "Community discussion", site: "discuss.python.org" },
          ],
        },
      });
    }

    emit({
      type: "result",
      result: {
        summary: plan.summary,
        agentsUsed: plan.agents.length,
        actions: actionCount,
        durationMs: Date.now() - started,
      },
    });

    // Persistent threads. The live runtime should send real values from
    // english_progress.json / naukri_results.json / Gmail.
    emit({
      type: "threads",
      threads: {
        english: { streakDays: 12, xp: 320, xpToNext: 180, level: "intermediate" },
        jobs: { applied: 7, newMatches: 3 },
        inbox: { needsReply: 2 },
        shorts: {
          status: "uploaded",
          problem: "Loops",
          url: "https://www.youtube.com/",
          posted: 5,
        },
      },
    });
  },
};
