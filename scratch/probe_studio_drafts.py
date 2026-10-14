"""Read-only: list Shorts rows in YouTube Studio and the buttons on each row."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
cfg = s._config()
sess = s._get_browser()
try:
    s._goto(sess, f"https://studio.youtube.com/channel/{cfg['channel_id']}/videos/short")
    time.sleep(8)
    def _p():
        p = sess._page
        return p.evaluate("""() => [...document.querySelectorAll('ytcp-video-row')].map(r => ({
            tag: r.tagName, title: (r.querySelector('#video-title') || {}).innerText,
            href: (r.querySelector('a#thumbnail-anchor, a[href*="/video/"]') || {}).href,
            vis: (r.querySelector('.tablecell-visibility, #visibility-text') || {}).innerText,
            buttons: [...r.querySelectorAll('ytcp-button, button')].map(b => (b.id || '') + ':' + (b.getAttribute('aria-label') || b.innerText || '').trim().slice(0, 30))
        }))""")
    print(json.dumps(sess.submit(_p), indent=1))
finally:
    s._close_browser()
