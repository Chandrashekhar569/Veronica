"""End-to-end smoke test of Interview Studio through the UI dev-server proxy."""
import sys
import time

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080/iv-api/api"
H = {"Origin": "http://localhost:8080"}


def wait(sid, cond, timeout=240):
    t = time.time()
    while time.time() - t < timeout:
        s = requests.get(f"{BASE}/sessions/{sid}", headers=H, timeout=10).json()
        if cond(s):
            return s
        time.sleep(2)
    raise TimeoutError(s.get("activity", [])[-3:])


cfg = {"company": "Google", "role": "AI Engineer", "level": "mid", "mode": "practice",
       "rounds": ["technical", "behavioral"], "num_questions": 3, "focus_skills": ["LLMs", "RAG"]}
t0 = time.time()
s = requests.post(f"{BASE}/sessions", json={"config": cfg}, headers=H, timeout=20).json()
sid = s["id"]
s = wait(sid, lambda s: s["status"] != "preparing")
print(f"prepared in {time.time() - t0:.0f}s, status={s['status']}, plan={len(s['plan'])}, "
      f"research questions visible during interview={len(s['research']['questions'])}")

answers = [
    "Attention computes softmax(QK^T/sqrt(d))V so each token weighs every other token; "
    "for RAG I chunk docs, embed them, retrieve top-k with hybrid BM25 plus dense search, "
    "rerank with a cross-encoder and ground the prompt with citations.",
    "We had an outage where re-indexing used a new embedding model; I rolled back, found the "
    "version mismatch, pinned the model, and added a startup check plus refusal-rate alerts.",
    "I would cache, shard the index and autoscale.",
]
i = 0
while s["status"] == "active" and s["current"] and i < 6:
    q = s["current"]
    if i == 1:
        hint = requests.post(f"{BASE}/sessions/{sid}/hint", headers=H, timeout=60).json()
        print("  hint:", hint.get("hint"))
    r = requests.post(f"{BASE}/sessions/{sid}/answer", headers=H, timeout=30,
                      json={"answer": answers[min(i, 2)], "duration_s": 40})
    assert r.status_code == 200, r.text
    # A second submit while scoring must be refused, not double-counted.
    dup = requests.post(f"{BASE}/sessions/{sid}/answer", headers=H, timeout=30,
                        json={"answer": "dup", "duration_s": 1})
    s = wait(sid, lambda s: not s["busy"])
    ev = s["turns"][-1]["evaluation"]
    print(f"  Q{i + 1} {'(follow-up) ' if q['is_followup'] else ''}{q['origin']}: "
          f"score={ev.get('overall')} verdict={ev.get('verdict')} dup_submit={dup.status_code}")
    i += 1

s = wait(sid, lambda s: s["status"] == "completed" and not s["busy"])
r = s["report"]
print(f"report: {r['overall_score']}/100 {r['hire_signal']}; strengths={len(r['strengths'])} "
      f"improvements={len(r['improvements'])} plan_days={len(r['action_plan'])} "
      f"resources={len(r['resources'])} turns={len(s['turns'])}")
print("delivery note:", r.get("communication_notes", "")[:200])
imp = requests.post(f"{BASE}/sessions/{sid}/improve", headers=H, timeout=90,
                    json={"turn_index": len(s["turns"]) - 1}).json()
print("improved answer:", imp.get("improved_answer", imp)[:160].replace("\n", " "), "...")
dash = requests.get(f"{BASE}/dashboard", headers=H, timeout=10).json()["kpis"]
print("dashboard:", dash)
print("SESSION", sid)
