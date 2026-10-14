"""Refresh the Facebook Page tokens in .env with non-expiring ones.

1. Open https://developers.facebook.com/tools/explorer/ , pick this app (FB_APP_ID),
   "Get User Access Token" with: pages_show_list, pages_read_engagement,
   pages_manage_posts, publish_video, read_insights  (tick both Pages in the dialog;
   read_insights lets the growth agent read Page and Reel analytics).
2. Run:  uv run python scripts/fb_refresh_tokens.py   and paste the token when asked.

The short-lived user token is exchanged for a long-lived one; Page tokens fetched
with it do not expire. FB_PAGE_TOKEN and FB_STORYVAULT_PAGE_TOKEN are rewritten.
"""
from __future__ import annotations

import getpass
import os
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"
sys.path.insert(0, str(ROOT))


def _err(r: requests.Response) -> str:
    try:
        return r.json().get("error", {}).get("message") or r.text[:300]
    except ValueError:
        return r.text[:300]


def main() -> int:
    from veronica.integrations.hf_service import _ensure_env

    _ensure_env()
    version = os.getenv("FB_GRAPH_VERSION", "v26.0").strip()
    app_id, secret = os.getenv("FB_APP_ID", "").strip(), os.getenv("FB_APP_SECRET", "").strip()
    if not app_id or not secret:
        print("FB_APP_ID / FB_APP_SECRET are not set in .env.")
        return 1
    short = getpass.getpass("Paste the user token from Graph API Explorer (hidden): ").strip()
    if not short:
        return 1

    graph = f"https://graph.facebook.com/{version}"
    r = requests.get(f"{graph}/oauth/access_token", timeout=30, params={
        "grant_type": "fb_exchange_token", "client_id": app_id,
        "client_secret": secret, "fb_exchange_token": short})
    if not r.ok:
        print(f"Token exchange failed: {_err(r)}")
        return 1
    user_token = r.json()["access_token"]

    r = requests.get(f"{graph}/me/accounts", timeout=30,
                     params={"fields": "id,name,access_token", "limit": 100, "access_token": user_token})
    if not r.ok:
        print(f"Could not list your Pages: {_err(r)}")
        return 1
    pages = {p["id"]: p for p in r.json().get("data", [])}

    text = ENV.read_text(encoding="utf-8")
    updated = 0
    for prefix in ("FB_PAGE", "FB_STORYVAULT_PAGE"):
        page_id = os.getenv(f"{prefix}_ID", "").strip()
        if not page_id:
            continue
        page = pages.get(page_id)
        if not page:
            print(f"{prefix}_ID={page_id} is not among the Pages this token can manage "
                  f"({', '.join(f'{p['name']} = {i}' for i, p in pages.items()) or 'none'}).")
            continue
        line = f"{prefix}_TOKEN={page['access_token']}"
        key = re.compile(rf"^{prefix}_TOKEN=.*$", re.M)
        text = key.sub(lambda _: line, text) if key.search(text) else text.rstrip("\n") + f"\n{line}\n"
        print(f"{prefix}_TOKEN refreshed for {page['name']}.")
        updated += 1
    if updated:
        ENV.write_text(text, encoding="utf-8")
    return 0 if updated else 1


if __name__ == "__main__":
    raise SystemExit(main())
