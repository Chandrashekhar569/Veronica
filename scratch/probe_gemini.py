"""Look at gemini.google.com in the Shorts Edge profile (signed-in state, prompt box, buttons)."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
sess = s._get_browser()
try:
    s._goto(sess, "https://gemini.google.com/app")
    time.sleep(8)
    out = Path(__file__).with_name("gemini_probe.png")
    def _p():
        p = sess._page
        p.screenshot(path=str(out))
        return {"url": p.url, "title": p.title(),
                "editors": p.evaluate("() => [...document.querySelectorAll('[contenteditable=true], textarea')].map(e => e.tagName + '.' + e.className + ' aria=' + e.getAttribute('aria-label'))"),
                "buttons": p.evaluate("() => [...document.querySelectorAll('button, a')].map(b => (b.getAttribute('aria-label') || b.innerText || '').trim().slice(0,40) + ' | ' + (b.getAttribute('data-test-id') || '')).filter(x => x.length > 3).slice(0, 60)")}
    print(json.dumps(sess.submit(_p), indent=1), out)
finally:
    s._close_browser()
