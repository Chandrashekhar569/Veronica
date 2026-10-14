"""Read-only: open 'Edit draft' and dump the Details step's thumbnail area. Never saves."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
cfg = s._config()
sess = s._get_browser()
out = Path(__file__).with_name("draft_thumb_probe.png")
try:
    s._goto(sess, f"https://studio.youtube.com/channel/{cfg['channel_id']}/videos/short")
    time.sleep(6)
    def _walk():
        p = sess._page
        row = p.locator("ytcp-video-row").filter(has_text="Python: Division").first
        row.hover()
        row.get_by_role("button", name="Edit draft").first.click()
        p.locator("#title-textarea #textbox").wait_for(state="visible", timeout=30000)
        p.wait_for_timeout(3000)
        sec = p.locator("ytcp-uploads-dialog").get_by_text("Thumbnail", exact=True).first
        try:
            sec.scroll_into_view_if_needed(timeout=5000)
        except Exception:
            pass
        p.wait_for_timeout(1000)
        p.screenshot(path=str(out))
        return p.evaluate("""() => {
            const d = document.querySelector('ytcp-uploads-dialog');
            const tags = new Set();
            d.querySelectorAll('*').forEach(e => { if (/thumb/i.test(e.tagName) || /thumb/i.test(e.id) || /thumb/i.test(e.className && e.className.baseVal === undefined ? e.className : '')) tags.add(e.tagName + '#' + e.id + '.' + String(e.className).slice(0, 60)); });
            return {thumbTags: [...tags].slice(0, 40),
                    fileInputs: [...d.querySelectorAll('input[type=file]')].map(i => (i.id || '') + ' accept=' + i.accept + ' parent=' + i.parentElement.tagName),
                    thumbText: [...d.querySelectorAll('*')].filter(e => e.children.length === 0 && /thumbnail/i.test(e.innerText || '')).map(e => e.innerText.trim().slice(0, 120)).slice(0, 10)};
        }""")
    print(json.dumps(sess.submit(_walk), indent=1), out)
finally:
    s._close_browser()
