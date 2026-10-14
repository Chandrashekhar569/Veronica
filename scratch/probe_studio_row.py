"""Read-only check of _studio_row against the real channel."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
cfg = s._config()
sess = s._get_browser()
try:
    for t in ("Python: Division | HackerRank Python Solution #shorts", "Arithmetic Operators | HackerRank Python Solution #shorts"):
        print(t[:30], s._studio_row(sess, cfg, t))
    print("radio attrs:", sess.submit(lambda: None) or "n/a")
finally:
    s._close_browser()
