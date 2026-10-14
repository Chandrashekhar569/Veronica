"""Headless checks for the chat reader, smart scroll, fast fill, Enter-to-send rail and DOM settle."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from veronica.integrations import browser_service as bs
from playwright.sync_api import sync_playwright

ME = ["Chandrashekhar Chaudhari", "Chandrashekhar"]

GENERIC_CHAT = """
<html><body style="margin:0;font:14px sans-serif">
<div id="pane" style="width:700px;height:500px;overflow-y:auto;border:1px solid #ccc">
  <div id="list">
    <div style="display:flex;justify-content:flex-start"><div style="background:#eee;padding:6px">Hi, are you coming today?</div></div>
    <div style="display:flex;justify-content:flex-end"><div style="background:#dcf8c6;padding:6px">Yes, 10 min</div></div>
    <div style="display:flex;justify-content:flex-start"><div style="background:#eee;padding:6px">Ok bring the charger</div></div>
    <div style="display:flex;justify-content:flex-end"><div style="background:#dcf8c6;padding:6px">Sure</div></div>
    <div style="text-align:right"><span style="background:#dcf8c6">Leaving now</span></div>
    <div style="height:600px"></div>
  </div>
</div>
<div id="composer"><div contenteditable="true" aria-label="Type a message" id="box"></div>
  <button aria-label="Send">&gt;</button></div>
<form><input id="name" aria-label="Full name"><button>Submit application</button></form>
</body></html>
"""

WA_CHAT = """
<html><body><div>
  <div class="message-in"><div class="copyable-text" data-pre-plain-text="[10:01, 28/09/2026] Komal: "><span class="selectable-text">kaha ho?</span></div></div>
  <div class="message-out"><div class="copyable-text" data-pre-plain-text="[10:02, 28/09/2026] Boss: "><span class="selectable-text">office me</span></div></div>
  <div class="message-in"><div class="copyable-text"><span class="selectable-text">ok</span></div></div>
</div></body></html>
"""

LONG = "<br>".join(f"Paragraph {i} of the recruiter message about the AI Engineer role." for i in range(1, 46))

# Mirrors the LinkedIn screenshot: page does not scroll, a conversation list on
# the left, a scrolling conversation pane on the right, everything left-aligned
# under "Name · time" headers, and no LinkedIn class names (worst case).
LINKEDIN_LIKE = f"""
<html><body style="margin:0;height:100vh;overflow:hidden;font:14px sans-serif">
<div style="display:flex;height:100vh">
  <div id="convlist" style="width:380px;overflow-y:auto">
    <div style="padding:10px">Shalini Y.<br>4:39 PM<br>InMail · Interested in a new AI opportunity?</div>
    <div style="padding:10px">Ajay Shenoy<br>10:18 AM<br>Ajay: I am giving a talk on Agentic AI</div>
    <div style="padding:10px">NMIMS CDOE<br>Sep 26<br>Sponsored · Advance Your Career</div>
    <div style="padding:10px">Soumyadeep Sarkar<br>Sep 23<br>You: Great bro</div>
    <div style="padding:10px">Shrey Varma<br>Aug 22<br>You: https://events.ringcentral.com</div>
    <div style="padding:10px">Nancy Soundari<br>Jul 20<br>InMail · Capgemini Invent opportunities</div>
    <div style="height:900px"></div>
  </div>
  <div style="flex:1;min-height:0;display:flex;flex-direction:column;height:100vh">
    <div>Shalini Y.<br>Senior Tech Consultant | Bridging Talent &amp; Technology</div>
    <div id="thread" style="flex:1;min-height:0;overflow-y:auto">
      <div style="padding:10px">Shalini Y.<br>(She/Her) · 2nd<br>Senior Tech Consultant | Avid Reader</div>
      <div>TODAY</div>
      <div><div>Shalini Y. <span>(She/Her) · 4:39 PM</span></div>
        <p><b>Interested in a new AI opportunity?</b></p>
        <p>Hi Chandrashekhar,<br><br>I hope you're doing well! I came across your impressive experience.<br>{LONG}<br>Best, Shalini</p></div>
      <div><div>Chandrashekhar Chaudhari · 5:02 PM</div><p>Thanks Shalini, happy to talk.</p></div>
      <div><div>Shalini Y. · 5:10 PM</div><p>Great, are you free tomorrow at 11?</p></div>
    </div>
    <div contenteditable="true" role="textbox" aria-label="Write a message..." id="li-box" style="height:60px"></div>
    <button>Send</button>
  </div>
</div></body></html>
"""


class FakeSess:
    def __init__(self, page):
        self._page = page


def main():
    ok = True

    def check(label, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + label)
        ok &= bool(cond)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        sess = FakeSess(page)

        page.set_content(GENERIC_CHAT)
        chat = page.evaluate(bs._JS_CHAT, {"limit": 30, "me": ME})
        check("two-sided layout ME/THEM", [m["who"] for m in chat["messages"]][:5] == ["THEM", "ME", "THEM", "ME", "ME"])

        page.set_content(WA_CHAT)
        chat = page.evaluate(bs._JS_CHAT, {"limit": 30, "me": ME})
        check("whatsapp markers", [m["who"] for m in chat["messages"]] == ["THEM", "ME", "THEM"])

        page.set_content(LINKEDIN_LIKE)
        chat = page.evaluate(bs._JS_CHAT, {"limit": 30, "me": ME})
        for m in chat["messages"]:
            print("   ", m["who"], m["from"], "|", m["text"][:70].replace("\n", " / "), f"({len(m['text'])} chars)")
        msgs = chat["messages"]
        check("linkedin-like: source=headers", chat["source"] == "headers")
        check("linkedin-like: 3 messages THEM/ME/THEM",
              [(m["who"], m["from"]) for m in msgs] == [("THEM", "Shalini Y."), ("ME", "Chandrashekhar Chaudhari"), ("THEM", "Shalini Y.")])
        check("linkedin-like: full long message read", msgs and "Paragraph 45" in msgs[0]["text"] and "Best, Shalini" in msgs[0]["text"])

        # Page does not scroll; the thread pane must.
        r = bs._smart_scroll(sess, "down", None)
        print("    no-point scroll:", r)
        check("scroll without x/y moves a panel", r.get("moved", 0) > 0 and r.get("target") == "largest panel")
        bs._smart_scroll(sess, "top", (900, 400))
        r = bs._smart_scroll(sess, "down", (900, 400))
        print("    point scroll:", r)
        thread_top = page.evaluate("document.querySelector('#thread').scrollTop")
        check("scroll at x/y moves the thread pane", r.get("moved", 0) > 0 and thread_top > 0)
        r = bs._smart_scroll(sess, "bottom", (900, 400))
        r2 = bs._smart_scroll(sess, "down", (900, 400))
        check("reports atEnd / no movement at bottom", r.get("atEnd") and r2.get("moved") == 0)

        t = time.time()
        bs._fast_fill(sess, page.locator("#li-box"), "Yes, 11 works for me. Thanks!")
        check("fill LinkedIn-style role=textbox", "11 works for me" in page.inner_text("#li-box"))
        page.focus("#li-box")
        focus = page.evaluate(bs._JS_FOCUS_INFO)
        check("Enter in LinkedIn box counts as Send", focus["nearSend"] == "Send")
        print("    fill+focus %.2fs" % (time.time() - t))

        page.set_content(GENERIC_CHAT)
        bs._fast_fill(sess, page.locator("#box"), "Main 10 minute me pahunch raha hoon, charger le aunga")
        bs._fast_fill(sess, page.locator("#name"), "Chandrashekhar Chaudhari")
        check("fast fill contenteditable + input",
              "charger le aunga" in page.inner_text("#box") and page.input_value("#name") == "Chandrashekhar Chaudhari")

        t = time.time()
        page.evaluate(bs._JS_DOM_QUIET, [300, 2500])
        print("    dom quiet on static page: %.2fs" % (time.time() - t))

        browser.close()
    print("ALL OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
