"""Probe: open the notebook, open the newest ready video's More menu, list items, click Download, save it."""
import sys, time
from pathlib import Path
sys.path.insert(0, r"D:\Veronica")
from veronica.content import shorts_service as ss

slug = sys.argv[1]
url = ss._progress(slug)["notebook_url"]
lock = ss._ProcessLock(ss._SHORTS_DIR / ".pipeline.lock")
if not lock.acquire():
    sys.exit("Shorts browser busy")
try:
    sess = ss._get_browser()
    ss._notebook_missing(sess, url)
    time.sleep(6)
    out = Path(r"D:\Veronica\scratch\probe_video.mp4")
    def dl():
        p = sess._page
        item = p.locator("artifact-library-item").filter(has=p.locator("mat-icon", has_text="videocam")).first
        item.locator("button[aria-label='More']").click()
        p.wait_for_timeout(1000)
        with p.expect_download(timeout=240_000) as info:
            p.locator("[role=menuitem]").filter(has_text="Download").first.click()
        d = info.value
        print("suggested:", d.suggested_filename)
        d.save_as(str(out))
        return out.stat().st_size
    t = time.time(); print("bytes:", sess.submit(dl), "in", round(time.time() - t), "s")
finally:
    ss._browser and ss._browser.stop()
    lock.release()
