"""Smoke-test Facebook Page posting through the Graph API.

Usage:
  uv run python scripts/fb_test_post.py            # read-only token check
  uv run python scripts/fb_test_post.py --post     # also publish a test image
  uv run python scripts/fb_test_post.py --post --image path/to/pic.jpg
  uv run python scripts/fb_test_post.py --page storyvault   # check another Page (FB_STORYVAULT_PAGE_*)

Reads FB_PAGE_ID, FB_PAGE_TOKEN, FB_GRAPH_VERSION from .env (never hard-code
tokens). Tokens are never printed.
"""

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os

import requests

from veronica.integrations.hf_service import _ensure_env

_ensure_env()


def _make_test_image() -> Path:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1080, 1080), (24, 32, 56))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arialbd.ttf", 72)
        small = ImageFont.truetype("arial.ttf", 40)
    except OSError:
        font = small = ImageFont.load_default()
    draw.text((540, 470), "Veronica", font=font, fill=(255, 255, 255), anchor="mm")
    draw.text((540, 570), "Graph API test post", font=small, fill=(150, 190, 255), anchor="mm")
    path = Path(tempfile.gettempdir()) / "veronica_fb_test.png"
    img.save(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--post", action="store_true", help="publish a test image")
    parser.add_argument("--image", type=Path, help="image to post (default: generated)")
    parser.add_argument("--page", default="", help="other Page name in .env, e.g. storyvault (default: main Page)")
    args = parser.parse_args()

    prefix = f"FB_{args.page.upper()}_PAGE" if args.page else "FB_PAGE"
    page_id = os.getenv(f"{prefix}_ID", "").strip()
    token = os.getenv(f"{prefix}_TOKEN", "").strip()
    version = os.getenv("FB_GRAPH_VERSION", "v26.0").strip()
    if not page_id or not token:
        print(f"{prefix}_ID / {prefix}_TOKEN not set in .env")
        return 1
    base = f"https://graph.facebook.com/{version}"

    r = requests.get(f"{base}/{page_id}", params={"fields": "id,name", "access_token": token}, timeout=30)
    if not r.ok:
        print(f"Token check failed ({r.status_code}): {r.json().get('error', {}).get('message')}")
        return 1
    page = r.json()
    print(f"Token OK -> Page: {page['name']} ({page['id']})")

    if not args.post:
        return 0

    image = args.image or _make_test_image()
    caption = f"Test post from Veronica via Graph API - {datetime.now():%d %b %Y, %H:%M}"
    with open(image, "rb") as f:
        r = requests.post(
            f"{base}/{page_id}/photos",
            data={"caption": caption, "access_token": token},
            files={"source": f},
            timeout=120,
        )
    if not r.ok:
        print(f"Post failed ({r.status_code}): {r.json().get('error', {}).get('message')}")
        return 1
    post_id = r.json().get("post_id") or r.json().get("id")
    print(f"Posted: https://www.facebook.com/{post_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
