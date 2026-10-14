"""Debug _det_download_artifact on a real notebook (read-only; saves the file into scratch)."""
import logging, sys, time
from pathlib import Path
sys.path.insert(0, r"D:\Veronica")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
from veronica.content import shorts_service as ss

url = ss._progress(sys.argv[1])["notebook_url"]
lock = ss._ProcessLock(ss._SHORTS_DIR / ".pipeline.lock")
assert lock.acquire()
try:
    sess = ss._get_browser()
    print("missing:", ss._notebook_missing(sess, url))
    def look():
        p = sess._page
        out = []
        for sec in range(0, 60, 3):
            info = p.evaluate("""() => {
              const studio = [...document.querySelectorAll('*')].filter(e => /skeleton|shimmer|placeholder|loading|ghost/i.test((e.className||'').toString()) && e.getBoundingClientRect().x > innerWidth*0.6 && e.getBoundingClientRect().width > 50);
              return {load: [...new Set(studio.map(e => e.tagName.toLowerCase() + '.' + (e.className||'').toString().split(' ').slice(0,3).join('.')))].slice(0,6),
                      items: [...document.querySelectorAll('artifact-library-item')].map(e => e.innerText.split(String.fromCharCode(10)).join(' | ').slice(0,70))};
            }""")
            out.append((sec, info))
            if info["items"] and not info["load"]:
                break
            p.wait_for_timeout(3000)
        return out
    print(sess.submit(look))
    t = time.time()
    print("result:", ss._det_download_artifact(sess, Path(r"D:\Veronica\scratch\det_video.mp4")), round(time.time() - t), "s")
except Exception as exc:
    print("ERROR", type(exc).__name__, exc)
    try:
        sess.submit(lambda: sess._page.screenshot(path=r"D:\Veronica\scratch\det_after.png"))
    except Exception:
        pass
finally:
    ss._browser and ss._browser.stop()
    lock.release()
