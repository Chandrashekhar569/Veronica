# Content Autopilot

Every time Veronica starts (and then hourly) `veronica/content/content_autopilot.py` runs, in order:

1. **Post HackerRank Short** → YouTube + "A CS Tech" Facebook Page (`shorts_service`)
2. **Post Story Vault Reel** → "The Story Vault" Page (`story_vault_service`)
3. **Queue next HackerRank problem** in NotebookLM (`shorts_service.queue_next_problem`)
4. **Research next story** (web + LLM, Hindi script) and queue it in NotebookLM
5. **Analyze & improve**: `veronica/content/growth_agent.py` (LangChain Deep Agent, memory in `data/growth/memories/`)
   reads YouTube Analytics + Facebook Insights and writes `data/growth/strategy.json`, whose
   rules are injected into every new video prompt.

All videos are narrated in Hindi (happy, warm female narrator). On YouTube the audio is marked
Hindi with English + Hindi titles (`youtube_api.localize_video`), so captions auto-translate to English.

Dashboard: `http://localhost:8080/autopilot` (API `127.0.0.1:8771`, proxied as `/ap-api`;
`uv run python -m veronica.content.content_autopilot` serves it without the voice assistant).

One-time setup:

```
uv run python scripts/youtube_auth.py      # enable YouTube Data API v3 + YouTube Analytics API first
uv run python scripts/fb_refresh_tokens.py # include read_insights
```
