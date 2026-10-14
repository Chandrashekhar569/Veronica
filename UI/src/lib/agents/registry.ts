import type { AgentDefinition } from "./types";

/**
 * Agents mirror the capability services present in the Veronica backend
 * (gmail_service, web_tools, pc_tools, knowledge_service, code_agent_graph,
 * office_service, interview_service, english_teacher, teacher_agents,
 * weather_service, naukri_service, shorts_service).
 */
export const AGENTS: AgentDefinition[] = [
  {
    id: "research",
    name: "Knowledge",
    role: "Knowledge retrieval & document grounding",
    tools: ["knowledge_service", "vector_search", "doc_analyzer"],
    // Only the interviewer grounds answers in documents, so it lives on that tab.
    mode: "interviewer",
    x: 0,
    y: -1,
  },
  {
    id: "browser",
    name: "Web Search",
    role: "Live web navigation and extraction",
    tools: ["web_tools", "search", "fetch_page"],
    mode: "veronica",
    x: 0.95,
    y: -0.35,
  },
  {
    id: "mail",
    name: "Mail",
    role: "Gmail read, compose and dispatch",
    tools: ["gmail_service", "oauth", "threads"],
    mode: "veronica",
    x: 0.62,
    y: 0.82,
  },
  {
    id: "system",
    name: "System Control",
    role: "Creates files & folders, runs commands, controls the PC",
    tools: ["pc_tools", "shell", "file_manager", "window_manager"],
    mode: "veronica",
    x: -0.62,
    y: 0.82,
  },
  {
    id: "coder",
    name: "Coder",
    role: "Code generation, review and repair graph",
    tools: ["code_agent_graph", "editor", "runner"],
    mode: "veronica",
    x: -0.95,
    y: -0.35,
  },
  {
    id: "office",
    name: "Office",
    role: "Documents, sheets and slide generation",
    tools: ["office_service", "docx", "xlsx", "pptx"],
    mode: "veronica",
    x: 1.35,
    y: 0.6,
  },
  {
    id: "weather",
    name: "Weather",
    role: "Live weather and forecast lookup",
    tools: ["weather_service", "geolocate"],
    mode: "veronica",
    x: 1.35,
    y: -0.8,
  },
  {
    id: "teacher",
    name: "Teacher",
    role: "Lead tutor: lessons, grammar checks, XP and streaks",
    tools: ["english_teacher", "lessons", "grammar_fix"],
    mode: "teacher",
    x: -1.35,
    y: -0.8,
  },
  // ── Teacher squad (teacher_agents.py) — shown in the Teacher view ──
  {
    id: "pronunciation",
    name: "Pronunciation",
    role: "Sound drills, minimal pairs and read-aloud checking",
    tools: ["get_pronunciation_drill", "check_read_aloud"],
    mode: "teacher",
    squad: "teacher",
    x: -0.9,
    y: -0.9,
  },
  {
    id: "fluency",
    name: "Fluency",
    role: "Fillers, pace, Indian-English habits, JAM and extempore",
    tools: ["analyze_fluency", "get_speaking_topic"],
    mode: "teacher",
    squad: "teacher",
    x: -0.9,
    y: 0,
  },
  {
    id: "roleplay",
    name: "Roleplay",
    role: "Real-life scenes: interviews, client calls, stand-ups",
    tools: ["start_roleplay", "end_roleplay"],
    mode: "teacher",
    squad: "teacher",
    x: -0.9,
    y: 0.9,
  },
  {
    id: "vocab",
    name: "Vocabulary",
    role: "Spaced-repetition word reviews",
    tools: ["review_vocabulary", "grade_vocabulary"],
    mode: "teacher",
    squad: "teacher",
    x: 0.9,
    y: -0.9,
  },
  {
    id: "writing",
    name: "Writing",
    role: "Emails and messages rewritten with reasons",
    tools: ["improve_writing"],
    mode: "teacher",
    squad: "teacher",
    x: 0.9,
    y: 0,
  },
  {
    id: "coach",
    name: "Progress Coach",
    role: "Level check, mistake journal, daily plan, weekly report",
    tools: ["assess_speaking_level", "review_my_mistakes", "get_daily_plan", "get_weekly_report"],
    mode: "teacher",
    squad: "teacher",
    x: 0.9,
    y: 0.9,
  },
  {
    id: "interview",
    name: "Interviewer",
    role: "Mock interview questions, scoring and feedback",
    tools: ["interview_service", "question_bank", "scoring"],
    mode: "interviewer",
    x: 0.46,
    y: 1.2,
  },
  {
    id: "naukri",
    name: "Jobs",
    role: "Naukri job search and application automation",
    tools: ["naukri_service", "job_search", "auto_apply"],
    mode: "veronica",
    x: -0.46,
    y: 1.2,
  },
  {
    id: "youtube",
    name: "YouTube Shorts",
    role: "Daily HackerRank lesson → NotebookLM video → Short upload",
    tools: ["shorts_service", "notebooklm", "youtube_studio"],
    mode: "veronica",
    x: -1.35,
    y: 0.6,
  },
];

export const TOOL_COUNT = AGENTS.reduce((n, a) => n + a.tools.length, 0);

export const AGENT_MAP = Object.fromEntries(AGENTS.map((a) => [a.id, a]));

export type ModeId = "veronica" | "teacher" | "interviewer";

export const MODES: { id: ModeId; label: string; description: string }[] = [
  { id: "veronica", label: "Veronica", description: "General assistant & tool control" },
  { id: "teacher", label: "Teacher", description: "English communication coaching team" },
  { id: "interviewer", label: "Interviewer", description: "Mock interview practice" },
];
