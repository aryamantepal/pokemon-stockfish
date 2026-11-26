"""Stops the tiebreak run when its pinned budget file reaches the cap (a hard stop, so the battles after it
aren't silently the heuristic's). usage: watchdog.py <pid> <usd cap>; reads the budget file the run writes."""
import json, os, signal, sys, time
from pathlib import Path

pid, cap = int(sys.argv[1]), float(sys.argv[2])
BUDGET = Path("results/pokechamp-tiebreak-opus-2026-11-25/llm-tiebreak/total-budget-tiebreak-run.json")
MARGIN = 0.02  # one decision's calls can finish after the check; DailyBudget refuses the next one

def alive():
    try: os.kill(pid, 0); return True
    except OSError: return False

def spent():
    try: return json.loads(BUDGET.read_text())["usd"]
    except Exception: return 0.0

while alive():
    s = spent()
    print(time.strftime("%H:%M:%S"), f"spent ${s:.4f} of ${cap:.2f}", flush=True)
    if s >= cap - MARGIN:
        print("stopping the run", flush=True)
        os.kill(pid, signal.SIGTERM)
        break
    time.sleep(15)
print("done, spent", round(spent(), 4), flush=True)
