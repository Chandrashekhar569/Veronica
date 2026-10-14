"""Headless check: snapshot, find, hit-test and focus work inside iframes."""
from playwright.sync_api import sync_playwright
from veronica.integrations import browser_service as bs

FORM = ("<form><label>First name <input id=fn></label>"
        "<label>Email <input id=em type=email></label>"
        "<button type=submit>Submit application</button></form>")
HOST = f"""<html><body><nav><a href='#'>Home</a> <a href='#'>Careers</a></nav>
<h1>AI Engineer</h1><iframe id=f style='width:600px;height:300px;border:0' srcdoc="{FORM}"></iframe>
</body></html>"""

with sync_playwright() as p:
    for kw in ({"channel": "msedge"}, {}):
        try:
            browser = p.chromium.launch(headless=True, **kw); break
        except Exception as exc:
            print("launch failed", kw, exc)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_content(HOST)
    page.wait_for_timeout(300)
    sess = bs.BrowserSession.__new__(bs.BrowserSession)
    sess._page = page
    els = sess._snap()
    framed = [e for e in els if e.get("frame")]
    print("main:", [e["name"] for e in els if not e.get("frame")])
    print("frame:", [(e["ref"], e["name"], e["x"], e["y"]) for e in framed])
    assert len(framed) == 3, framed
    fn = next(e for e in framed if e["name"].startswith("First"))
    sess._find(fn["ref"]).fill("Asha")
    assert page.frames[1].eval_on_selector("#fn", "e => e.value") == "Asha"
    btn = next(e for e in framed if "Submit" in e["name"])
    hit = sess._at_point((btn["x"], btn["y"]))
    print("hit at submit coords:", hit)
    assert bs._looks_risky(hit["name"])
    sess._find(fn["ref"]).focus()
    focus = sess._focus_info()
    print("focus:", focus)
    assert focus["tag"] == "input" and any("Submit" in l for l in focus["labels"])
    print("text:", sess._frames_text()[:80].replace("\n", " | "))
    shot = sess._screenshot(marks=True)
    open("scratch/iframe_marks.jpg", "wb").write(shot)
    print("ALL OK")
    browser.close()
