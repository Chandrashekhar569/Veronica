"""Run only the Gemini thumbnail step for one problem: python scratch/test_thumbnail.py [slug]"""
import json, logging, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
from veronica.content import shorts_service as s

slug = sys.argv[1] if len(sys.argv) > 1 else "py-if-else"
d = s._problem_dir(slug)
problem = json.loads((d / "problem.json").read_text(encoding="utf-8"))
lesson = json.loads((d / "lesson.json").read_text(encoding="utf-8"))
try:
    print("RESULT:", s.make_thumbnail(problem, lesson, d))
finally:
    s._close_browser()
