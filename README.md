# Veronica

Voice-first personal AI assistant (Python, `veronica/`) with a React HUD (`UI/`).

## Quick start

```bash
uv sync                          # install Python deps into .venv
cp .env.example .env             # then fill in your API keys
uv run python -m veronica        # voice assistant
cd UI && npm install && npm run dev   # HUD on http://localhost:8080
```

`dev.bat` starts the assistant and the HUD in two terminals.

## Project layout

```
Veronica/
├── veronica/                  Python backend package
│   ├── __main__.py            `python -m veronica` → voice assistant (main.py)
│   ├── main.py                Live voice session, tool dispatch, HUD bridge
│   ├── core/                  Shared plumbing
│   │   ├── paths.py           Every filesystem location, in one place
│   │   ├── llm_router.py      NVIDIA → Groq → Gemini fallback chat/transcribe
│   │   ├── langchain_bridge.py, veronica_ui_bridge.py
│   │   ├── prompt_loader.py + system_prompt.yaml
│   │   └── user_profile.py
│   ├── integrations/          External services
│   │   ├── browser_service.py (+ browser_extensions/), gmail_service.py,
│   │   ├── youtube_api.py, hf_service.py, office_service.py, web_tools.py
│   ├── tools/                 PC + code-editing tools (pc_tools, code_agent_graph)
│   ├── learning/              English teacher, teacher agents, knowledge base, voice interview
│   ├── interview/             Interview Studio (interview_studio + HTTP API)
│   ├── jobs/                  Job apply, Naukri, deep agent, form filler
│   └── content/               Content Autopilot: shorts, story vault, topic videos,
│                              growth agent, social posting
├── UI/                        React HUD (TanStack Start + Vite)
├── tests/                     pytest suite (`uv run pytest`)
├── scripts/                   One-off CLIs: Gmail/YouTube auth, FB tokens, model checks
├── scratch/                   Throwaway probes (not part of the app)
├── docs/                      Feature docs
├── data/                      Runtime data (mostly gitignored)
│   └── profile/               ABOUT_ME.md and cv/*.pdf
├── secrets/                   credentials.json, token.json (gitignored)
├── .env / .env.example        API keys
└── pyproject.toml, uv.lock
```

Conventions:

- Import project modules by package path: `from veronica.core.llm_router import fast_chat`.
- Never build paths from `__file__`; import them from `veronica.core.paths`.
- Run modules with `-m` from the project root, e.g. `python -m veronica.interview.interview_api`.

## Setup notes

- **Gmail**: put the Google OAuth client in `secrets/credentials.json`, then run
  `scripts/auth_gmail.bat` (or `uv run python scripts/authenticate_gmail.py`).
- **YouTube / Facebook**: see [docs/content-autopilot.md](docs/content-autopilot.md).

## Features

- [Interview Studio](docs/interview-studio.md) — AI mock interviews from real reported questions.
- [Content Autopilot](docs/content-autopilot.md) — daily Shorts/Reels, posting and growth analysis.
