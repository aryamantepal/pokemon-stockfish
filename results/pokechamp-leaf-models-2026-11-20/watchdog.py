"""Stops a leaf-model run before it would cross CAP: after each finished battle, if spent + the mean cost of a
battle so far > CAP, the next battle would cross it, so the run stops. Spent is the run's pinned budget file
(every call, including a battle still in progress). With "offpeak", also stops 5 minutes before DeepSeek's peak
hours (01:00-04:00 and 06:00-10:00 UTC, Monday to Friday), since the run is priced at off-peak rates.
usage: watchdog.py <tag> <pid> [offpeak]"""
import json, os, signal, sys, time
from datetime import datetime, timezone
from pathlib import Path
D = Path("results/pokechamp-leaf-models-2026-11-20")
CAP = float(os.environ.get("RUN_CAP", 5.0))
tag, pid = sys.argv[1], int(sys.argv[2])
offpeak = len(sys.argv) > 3 and sys.argv[3] == "offpeak"


def near_peak(now):
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute + 5
    return 60 <= minutes < 240 or 360 <= minutes < 600
def alive():
    try: os.kill(pid, 0); return True
    except OSError: return False
def spent():
    try: return json.loads((D / f"llm-{tag}" / f"total-budget-leaf-{tag}.json").read_text())["usd"]
    except Exception: return 0.0
def battles():
    try: return [json.loads(l) for l in open(D / f"{tag}.jsonl") if l.strip()]
    except FileNotFoundError: return []
def stop(why):
    print(time.strftime("%H:%M:%S"), "stopping", tag, why, flush=True)
    try: os.kill(pid, signal.SIGTERM)
    except OSError: pass
while alive():
    rows, s = battles(), spent()
    paid = [r["llm_cost_usd"] for r in rows if r.get("llm_cost_usd")]
    per = sum(paid) / len(paid) if paid else 0.0
    print(time.strftime("%H:%M:%S"), f"battles {len(rows)} spent ${s:.3f} per battle ${per:.3f} projected next ${s + per:.3f}", flush=True)
    if s >= CAP - 0.02:
        stop(f"spent ${s:.3f}")
    elif paid and s + per > CAP:
        stop(f"next battle would cross ${CAP}: ${s:.3f} + ${per:.3f}")
    elif offpeak and near_peak(datetime.now(timezone.utc)):
        stop("DeepSeek peak pricing starts within 5 minutes")
    time.sleep(15)
print("ended", tag, f"${spent():.3f}", flush=True)
