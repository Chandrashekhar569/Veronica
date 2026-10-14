# Veronica

Voice-first personal AI assistant (`main.py`) with a React HUD in `UI/`.

## Interview Studio

AI mock interviews built from real questions past candidates reported online,
scored against a rubric, with a report, an improvement plan and spaced review.

```
cd UI && npm run dev         # or dev.bat — the Interview Studio API starts automatically
```

Open `http://localhost:8080/interview` (or use the **Interview Studio** link in the HUD header).

The UI dev server (`UI/interview-backend.ts`) launches `interview_api.py` with the project
`.venv`, restarts it if it crashes, and proxies `/iv-api/*` to it, so the browser never
connects to port 8770 directly. Set `INTERVIEW_API_AUTOSTART=0` to run the API yourself
(`python interview_api.py`); only one instance can hold the port.

### Agents (`interview_studio.py`)

| Agent | Job |
| --- | --- |
| Researcher | Searches the web for the company + role, reads interview-guide pages, extracts **only questions that cite a source** plus the interview process and a company brief. Cached 7 days. |
| Resume analyst | Reads `CV/*.pdf` and `data/profile/ABOUT_ME.md` for project deep-dive questions. |
| Planner | Builds the loop (intro, resume, technical, system/ML design, coding, behavioral) from real questions, your CV, the job description and focus skills. |
| Interviewer | Runs the session in a persona (friendly / neutral / bar-raiser) and asks one adaptive follow-up when an answer is good but incomplete. |
| Evaluator | Scores accuracy, depth, structure, communication and relevance (0-10 each, 0-100 overall), grounded in your loaded books (FAISS). |
| Coach | Final report: hire signal, strengths, improvements, 7-day plan, study links; weak answers go to the review deck. |

### Features

- **Real vs practice mode**: hidden scores until the end, or feedback after every answer.
- **Voice**: questions read aloud; answer by dictation (Chrome/Edge Web Speech API).
- **Hints, skip, timer**, "Improve my answer" (rewrites your answer keeping your facts).
- **Dashboard**: score trend, rubric radar, per-round scores, weakest topics, streak.
- **Review deck**: SM-2 spaced repetition of answers that scored under 70.
- **Question bank**: every real question found, searchable, with source links.
- Report export to Markdown or print/PDF.

### Models

LLM calls go to Groq `openai/gpt-oss-120b` first (override with `INTERVIEW_GROQ_MODEL`),
then fall back to `llm_router.fast_chat` (NVIDIA → Groq → Gemini).
If no model is reachable the session still runs with a built-in question bank and a
length-based score marked as offline.

Data lives in `data/interview_studio/` (sessions, research cache, review deck).
The API binds to 127.0.0.1 and only accepts browser requests from localhost origins.

## Content Autopilot

Every time Veronica starts (and then hourly) `content_autopilot.py` runs, in order:

1. **Post HackerRank Short** → YouTube + "A CS Tech" Facebook Page (`shorts_service`)
2. **Post Story Vault Reel** → "The Story Vault" Page (`story_vault_service`)
3. **Queue next HackerRank problem** in NotebookLM (`shorts_service.queue_next_problem`)
4. **Research next story** (web + LLM, Hindi script) and queue it in NotebookLM
5. **Analyze & improve**: `growth_agent.py` (LangChain Deep Agent, memory in `data/growth/memories/`)
   reads YouTube Analytics + Facebook Insights and writes `data/growth/strategy.json`, whose
   rules are injected into every new video prompt.

All videos are narrated in Hindi (happy, warm female narrator). On YouTube the audio is marked
Hindi with English + Hindi titles (`youtube_api.localize_video`), so captions auto-translate to English.

Dashboard: `http://localhost:8080/autopilot` (API `127.0.0.1:8771`, proxied as `/ap-api`;
`uv run content_autopilot.py` serves it without the voice assistant).

One-time setup:

```
uv run python scripts/youtube_auth.py      # enable YouTube Data API v3 + YouTube Analytics API first
uv run python scripts/fb_refresh_tokens.py # include read_insights
```
