import json, logging, sys
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
for n in ("httpx", "google_genai.models", "google_genai"):
    logging.getLogger(n).setLevel(logging.WARNING)
from veronica.integrations import browser_service as b
task, url = sys.argv[1], sys.argv[2]
r = b.run_browser_task.invoke({"task": task, "start_url": url, "max_steps": 12})
print(json.dumps({k: r.get(k) for k in ("status", "steps_taken", "url", "answer", "element", "summary")}, indent=1, ensure_ascii=False)[:1500])
b._get_session().stop()
