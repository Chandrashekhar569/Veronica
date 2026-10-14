"""Headless checks for send_chat_message, JSON repair and task exclusivity."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from veronica.integrations import browser_service as bs
from playwright.sync_api import sync_playwright
from test_browser_upgrade import LINKEDIN_LIKE

# LinkedIn-like page whose Send button appends Boss's message to the thread.
LINKEDIN_SEND = LINKEDIN_LIKE.replace(
    "<button>Send</button>",
    """<button id="send" onclick="
      const box = document.getElementById('li-box');
      const d = document.createElement('div');
      d.innerHTML = '<div>Chandrashekhar Chaudhari · 5:20 PM</div><p></p>';
      d.querySelector('p').innerText = box.innerText;
      document.getElementById('thread').appendChild(d);
      box.innerText = '';">Send</button>""",
)

WA_SEND = """
<html><body style="margin:0">
<div style="display:flex;height:100vh">
  <div style="width:400px">Komal<br>Rahul</div>
  <div id="main" style="flex:1;display:flex;flex-direction:column">
    <header>Komal</header>
    <div id="msgs" style="flex:1;overflow-y:auto">
      <div class="message-in"><div class="copyable-text" data-pre-plain-text="[10:01, 28/09/2026] Komal: "><span class="selectable-text">kaha ho?</span></div></div>
    </div>
    <footer><div contenteditable="true" role="textbox" aria-label="Type a message" id="box" style="height:40px"></div></footer>
  </div>
</div>
<script>
document.getElementById('box').addEventListener('keydown', e => {
  if (e.key !== 'Enter') return;
  e.preventDefault();
  const b = e.target, d = document.createElement('div');
  d.className = 'message-out';
  d.innerHTML = '<div class="copyable-text"><span class="selectable-text"></span></div>';
  d.querySelector('span').innerText = b.innerText;
  document.getElementById('msgs').appendChild(d);
  b.innerText = '';
});
</script>
</body></html>
"""


class Sess:
    is_running = True

    def __init__(self, page):
        self._page = page

    def submit(self, fn):
        return fn()

    _chat = bs.BrowserSession._chat
    _settle = bs.BrowserSession._settle


def main():
    ok = True

    def check(label, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + label)
        ok &= bool(cond)

    check("repair cut-off JSON", bs._repair_json('{"status": "NEEDS_USER", "observation": "box is emp')["status"] == "NEEDS_USER")
    check("parse cut-off reply", bs._parse_agent_reply('{"status":"DONE","actions":[{"do":"wait"}')["status"] == "DONE")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        sess = Sess(page)
        bs._get_session = lambda: sess
        bs._agent_loop = lambda *a, **k: {"status": "incomplete", "summary": "(agent not called in tests)"}

        page.set_content(LINKEDIN_SEND)
        reply = "Hi Shalini, thanks for reaching out! Yes, I'm interested. Happy to talk tomorrow at 11."
        r = bs.send_chat_message.invoke({"text": reply, "contact": "Shalini Y", "confirm": False})
        print("   ", r.get("status"), "|", r.get("summary"))
        check("LinkedIn: confirm=false types but does not send",
              r["status"] == "needs_confirmation" and "Happy to talk tomorrow" in page.inner_text("#li-box")
              and "Happy to talk tomorrow" not in page.inner_text("#thread"))
        t = time.time()
        r = bs.send_chat_message.invoke({"text": reply, "contact": "Shalini Y", "confirm": True})
        print("   ", r.get("status"), r.get("via"), "| %.1fs" % (time.time() - t))
        check("LinkedIn: sent via Send button and verified as ME", r["status"] == "sent" and r["via"] == "Send button")
        last = page.evaluate(bs._JS_CHAT, {"limit": 5, "me": ["Chandrashekhar Chaudhari", "Chandrashekhar"]})["messages"][-1]
        check("LinkedIn: last message is ME with the exact text", last["who"] == "ME" and "tomorrow at 11" in last["text"])

        r = bs.send_chat_message.invoke({"text": "hello", "contact": "Ajay Shenoy", "confirm": True})
        print("   ", r.get("status"), "|", r.get("summary"))
        check("wrong chat open -> refuses instead of sending to the wrong person", r["status"] == "needs_user")

        page.set_content(WA_SEND)
        t = time.time()
        r = bs.send_chat_message.invoke({"text": "Main 10 minute me aa raha hoon", "contact": "Komal", "confirm": True})
        print("   ", r.get("status"), r.get("via"), "| %.1fs" % (time.time() - t))
        check("WhatsApp: sent via Enter and verified", r["status"] == "sent" and r["via"] == "Enter")

        browser.close()

    # Exclusivity: a second task replaces the first, and manual tools wait.
    events = []

    def long_task():
        with bs._exclusive_browser():
            events.append(("busy_seen_by_other", None))
            while not bs._agent_cancel.is_set():
                time.sleep(0.05)
            events.append(("first_cancelled", None))

    th = threading.Thread(target=long_task)
    th.start()
    time.sleep(0.2)
    check("manual tool refused while a task runs", "error" in (bs._busy() or {}))
    with bs._exclusive_browser():
        events.append(("second_running", None))
    th.join(2)
    check("new task replaced the running one", [e[0] for e in events] == ["busy_seen_by_other", "first_cancelled", "second_running"])
    check("lock released afterwards", bs._busy() is None and not bs._agent_lock.locked())

    print("ALL OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
