"""Smoke-test every NVIDIA NIM model the app routes to.

Usage:  uv run python scripts/check_nim_models.py
Reads NVIDIA_API_KEY from .env (never hard-code the key).
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os

from veronica.integrations.hf_service import _ensure_env

_ensure_env()

from langchain_openai import ChatOpenAI
from langchain_nvidia_ai_endpoints import NVIDIAEmbeddings

BASE_URL = "https://integrate.api.nvidia.com/v1"
CHAT_MODELS = [
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3-ultra-550b-a55b",
    "z-ai/glm-5.3-flash",
    "meta/muse-glimmer-30b",
]
EMBED_MODEL = "nvidia/nemotron-3-embed-1b"
PROMPT = "What is the capital of India? Answer in one word."


def main() -> int:
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        print("NVIDIA_API_KEY not set in .env")
        return 1

    failures = 0
    for model in CHAT_MODELS:
        llm = ChatOpenAI(base_url=BASE_URL, api_key=api_key, model=model,
                         temperature=0, timeout=120)
        start = time.perf_counter()
        try:
            answer = llm.invoke(PROMPT).content.strip().replace("\n", " ")
            print(f"OK    {model:42s} {time.perf_counter() - start:5.1f}s  {answer[:60]}")
        except Exception as exc:
            failures += 1
            print(f"FAIL  {model:42s} {time.perf_counter() - start:5.1f}s  {str(exc)[:120]}")

    start = time.perf_counter()
    try:
        vec = NVIDIAEmbeddings(model=EMBED_MODEL, api_key=api_key, truncate="END").embed_query(PROMPT)
        print(f"OK    {EMBED_MODEL:42s} {time.perf_counter() - start:5.1f}s  dim={len(vec)}")
    except Exception as exc:
        failures += 1
        print(f"FAIL  {EMBED_MODEL:42s} {time.perf_counter() - start:5.1f}s  {str(exc)[:120]}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
