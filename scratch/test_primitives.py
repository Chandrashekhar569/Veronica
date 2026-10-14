import json, sys
sys.path.insert(0, ".")
from veronica.integrations import browser_service as b
from pathlib import Path
url = Path("scratch/browser_test_page.html").resolve().as_uri()
s = b._get_session()
print("open:", b.open_browser.invoke({"url": url})["title"] if True else "")
status = lambda: s.submit(lambda: s._page.inner_text("#status", timeout=1000) if s._page.query_selector("#status") else "(" + s._page.url + ")")
els = b.read_browser_page.invoke({"include_text": False})["elements"]
refs = {e["name"]: e for e in els}
refs["Search"] = [e for e in els if e["tag"] == "input" and e["name"] == "Search"][0]
print("refs:", {k: (v["ref"], v["x"], v["y"], v["inView"]) for k, v in refs.items()})
q, name, pw = refs["Search"]["ref"], refs["Your name"]["ref"], refs["Password"]["ref"]

def batch(actions, confirm=False):
    r = b.browser_batch.invoke({"actions": actions, "confirm": confirm})
    return r.get("status") or r.get("error"), status()

print("1 search type+Enter:", batch([{"do": "type", "ref": q, "text": "hello"}, {"do": "key", "keys": "Enter"}]))
print("2 Enter in apply form (expect needs_confirmation):", batch([{"do": "type", "ref": name, "text": "Bob"}, {"do": "key", "keys": "Enter"}]))
print("3 password via ref (expect refuse):", batch([{"do": "type", "ref": pw, "text": "x"}]))
print("4 password via focus+keyboard (expect refuse):", batch([{"do": "click", "ref": pw}, {"do": "type", "text": "x"}]))
sub = [v for k, v in refs.items() if k.startswith("Submit")][0]
print("5 coordinate click on submit (expect needs_confirmation):", batch([{"do": "click", "x": sub["x"], "y": sub["y"]}]))
cv = s.submit(lambda: s._page.eval_on_selector("#c", "e=>{const r=e.getBoundingClientRect();return [r.left,r.top]}"))
print("6 canvas coordinate click:", batch([{"do": "click", "x": cv[0] + 50, "y": cv[1] + 20}]))
print("7 hover by coords:", batch([{"do": "hover", "x": 30, "y": s.submit(lambda: s._page.eval_on_selector("#hov", "e=>e.getBoundingClientRect().top+5"))}]))
link = refs["Open new tab"]["ref"]
b.read_browser_page.invoke({"include_text": False})
print("8 new tab follow:", batch([{"do": "click", "ref": link}]), s.submit(lambda: s._page.url))
print("9 tabs:", json.dumps(b.browser_tabs.invoke({"action": "list"})["tabs"]))
print("10 switch back:", b.browser_tabs.invoke({"action": "switch", "index": 0})["summary"])
print("11 close tab 1:", b.browser_tabs.invoke({"action": "close", "index": 1})["summary"])
print("12 find:", [(m["ref"], m["name"]) for m in b.find_in_browser.invoke({"query": "search box"})["matches"][:3]])
shot = s.submit(lambda: s._screenshot(marks=True))
Path("data/screenshots").mkdir(parents=True, exist_ok=True)
Path("data/screenshots/marks_test.jpg").write_bytes(shot)
print("13 marks screenshot bytes:", len(shot), "overlay removed:", s.submit(lambda: s._page.evaluate("!document.getElementById('__vro_marks')")))
s.stop()
