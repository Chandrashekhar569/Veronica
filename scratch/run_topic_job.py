"""Resume one topic-video job with the current code (download + vertical Short + thumbnail; never posts)."""
import json, logging, sys
sys.path.insert(0, r"D:\Veronica")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
for noisy in ("httpx", "httpx2", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
from veronica.content import topic_video_service as tv
tv._run_job(sys.argv[1])
job = next(j for j in tv._load()["jobs"] if j["id"] == sys.argv[1])
print(json.dumps({k: job.get(k) for k in ("status", "step", "error", "video", "thumbnail", "title")}, ensure_ascii=False, indent=1))
