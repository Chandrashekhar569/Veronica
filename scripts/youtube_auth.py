"""Connect Veronica to the YouTube channel (Data + Analytics API), once.

Before running: in the Google Cloud project of credentials.json enable
"YouTube Data API v3" and "YouTube Analytics API".

    uv run python scripts/youtube_auth.py

A browser opens; sign in with the Google account that owns the channel.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from veronica.integrations.youtube_api import authorize, channel_report  # noqa: E402

if __name__ == "__main__":
    print("Saved:", authorize())
    report = channel_report(7)
    print("Connected to:", report["channel"].get("title"), "| views last 7 days:",
          report["totals"].get("views", 0))
