"""Read-only walk of 'Edit draft': open it, Next to Visibility, report state. Never clicks Publish/Save."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
cfg = s._config()
sess = s._get_browser()
out = Path(__file__).with_name("edit_draft_probe.png")
try:
    s._goto(sess, f"https://studio.youtube.com/channel/{cfg['channel_id']}/videos/short")
    time.sleep(6)
    def _walk():
        p = sess._page
        row = p.locator("ytcp-video-row").filter(has_text="Python: Division").first
        row.hover()
        row.get_by_role("button", name="Edit draft").first.click()
        p.wait_for_timeout(5000)
        info = {"dialog": p.locator("ytcp-uploads-dialog").count(),
                "title_box": p.locator("#title-textarea #textbox").count()}
        steps = []
        radio = p.locator("tp-yt-paper-radio-button[name='PUBLIC']")
        for _ in range(6):
            steps.append(p.evaluate("() => [...document.querySelectorAll('ytcp-uploads-dialog [role=tab], #step-badge-0, #step-badge-1, #step-badge-2, #step-badge-3')].map(e => (e.innerText||'').trim().slice(0,30) + (e.getAttribute('aria-selected')==='true'||e.hasAttribute('active')?'*':''))"))
            if radio.first.is_visible():
                break
            p.locator("#next-button").click()
            p.wait_for_timeout(1500)
        done = p.locator("#done-button").first
        info.update(steps=steps, public_visible=radio.first.is_visible(),
                    done_text=done.inner_text(), done_disabled=done.get_attribute("aria-disabled") or done.get_attribute("disabled"),
                    progress=p.locator("ytcp-video-upload-progress").first.inner_text(timeout=3000) if p.locator("ytcp-video-upload-progress").count() else "",
                    errors=[t.strip() for t in p.locator("ytcp-uploads-dialog #error-message, ytcp-uploads-dialog .error-short, ytcp-uploads-dialog [class*=error]").all_inner_texts() if t.strip()][:8],
                    checks=p.locator("ytcp-uploads-dialog ytcp-uploads-review, ytcp-uploads-dialog #checks-badge").all_inner_texts()[:3],
                    link=p.evaluate("() => { const a=[...document.querySelectorAll('ytcp-uploads-dialog a')].find(a=>/youtu\.be\/|shorts\//.test(a.href)); return a?a.href:''; }"))
        p.screenshot(path=str(out))
        return info
    print(json.dumps(sess.submit(_walk), indent=1), out)
finally:
    s._close_browser()
