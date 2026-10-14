"""
Shared pytest fixtures for the Veronica test suite.

These tests exercise pure logic only. Nothing here touches the network, a
browser, an LLM provider, or the user's real progress/data files.
"""

import json
import sys
from pathlib import Path

import pytest

# Make the project root importable regardless of where pytest is invoked from.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


@pytest.fixture
def isolated_progress(tmp_path, monkeypatch):
    """
    Point english_teacher at a throwaway progress file.

    english_teacher caches progress in a module-level singleton and writes it
    to data/english_progress.json. Without this fixture the tests would read
    and overwrite the user's real learning progress.
    """
    from veronica.learning import english_teacher as et

    progress_path = tmp_path / "english_progress.json"
    monkeypatch.setattr(et, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(et, "_PROGRESS_PATH", progress_path)
    monkeypatch.setattr(et, "_progress", None)

    yield progress_path

    # Drop the cached singleton so the next test starts clean.
    monkeypatch.setattr(et, "_progress", None)


@pytest.fixture
def frozen_today(monkeypatch):
    """
    Control the date english_teacher sees, for streak testing.

    Returns a setter; call it with a `datetime.date` to set "today".
    """
    import datetime as _dt

    from veronica.learning import english_teacher as et

    state = {"today": _dt.date(2026, 1, 15)}

    class _FrozenDate(_dt.date):
        @classmethod
        def today(cls):
            return state["today"]

    monkeypatch.setattr(et, "date", _FrozenDate)

    def _set(new_today):
        state["today"] = new_today

    return _set


@pytest.fixture
def write_progress(isolated_progress):
    """Seed the isolated progress file with a given dict."""

    def _write(data):
        from veronica.learning import english_teacher as et

        isolated_progress.write_text(json.dumps(data), encoding="utf-8")
        et._progress = None

    return _write
