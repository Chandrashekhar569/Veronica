"""Read-only probe: open a saved notebook in the Shorts Edge profile and dump the Studio panel's video items."""
import json, sys, time
sys.path.insert(0, r"D:\Veronica")
from veronica.content import shorts_service as ss

slug = sys.argv[1]
url = ss._progress(slug)["notebook_url"]
lock = ss._ProcessLock(ss._SHORTS_DIR / ".pipeline.lock")
if not lock.acquire():
    sys.exit("Shorts browser busy")
try:
    sess = ss._get_browser()
    print("missing?", ss._notebook_missing(sess, url), sess.submit(lambda: sess._page.url))
    time.sleep(8)
    def dump():
        p = sess._page
        p.screenshot(path=r"D:\Veronica\scratch\nb_probe.png")
        return p.evaluate("""() => {
          const out = [];
          for (const el of document.querySelectorAll('button, [role=button], a, [role=menuitem], artifact-library-item, .artifact-item, mat-icon')) {
            const t = (el.innerText||'').trim().slice(0,80); const a = el.getAttribute('aria-label')||'';
            const r = el.getBoundingClientRect();
            if ((t||a) && r.width && r.x > window.innerWidth*0.55) out.push({tag: el.tagName.toLowerCase(), t, a, cls: (el.className||'').toString().slice(0,60)});
          }
          return {pending: document.body.innerText.split(String.fromCharCode(10)).filter(l => /scheduled for|generating/i.test(l)), items: out.slice(0,120)};
        }""")
    print(json.dumps(sess.submit(dump), indent=1, ensure_ascii=False)[:9000])
finally:
    ss._browser and ss._browser.stop()
    lock.release()
