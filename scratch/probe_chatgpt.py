import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from veronica.content import shorts_service as s
sess = s._get_browser()
try:
    s._goto(sess, s._CHATGPT_URL)
    time.sleep(8)
    out = Path(__file__).with_name("chatgpt_probe.png")
    def _p():
        p = sess._page
        p.screenshot(path=str(out))
        return {"url": p.url, "title": p.title(),
                "textarea": p.locator("#prompt-textarea").count(),
                "login": p.locator("[data-testid='login-button']").count(),
                "editable": p.locator("[contenteditable='true']").count()}
    print(sess.submit(_p), out)
finally:
    s._close_browser()
