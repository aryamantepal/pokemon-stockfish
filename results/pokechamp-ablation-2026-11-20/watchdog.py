"""Kills ablation runs at their spend share; total stays under TOTAL. Reads each run's pinned budget file.
Propose and opponent get CHEAP each; leaf gets what's left, keeping the cheap runs' full share reserved
while they still run."""
import json, os, signal, sys, time
from pathlib import Path
D = Path("results/pokechamp-ablation-2026-11-20")
TOTAL, CHEAP, MARGIN = float(os.environ.get("ABLATION_TOTAL", 5.0)), 1.0, 0.05
pids = dict(arg.split("=") for arg in sys.argv[1:])  # role=pid
def spent(role):
    try: return json.loads((D / f"llm-{role}" / f"total-budget-{role}.json").read_text())["usd"]
    except Exception: return 0.0
def alive(pid):
    try: os.kill(int(pid), 0); return True
    except OSError: return False
def kill(role, why):
    print(time.strftime("%H:%M:%S"), "stopping", role, why, flush=True)
    try: os.kill(int(pids[role]), signal.SIGTERM)
    except OSError: pass
while any(alive(p) for p in pids.values()):
    s = {r: spent(r) for r in pids}
    for r in ("propose", "opponent"):
        if r in pids and alive(pids[r]) and s[r] >= CHEAP - MARGIN: kill(r, f"share ${s[r]:.3f}")
    reserved = sum(CHEAP if alive(pids[r]) else s[r] for r in ("propose", "opponent") if r in pids)
    if "leaf" in pids and alive(pids["leaf"]) and s["leaf"] >= TOTAL - MARGIN - reserved:
        kill("leaf", f"share ${s['leaf']:.3f} (reserved ${reserved:.3f})")
    if sum(s.values()) >= TOTAL - MARGIN:
        for r in pids: kill(r, f"total ${sum(s.values()):.3f}")
    print(time.strftime("%H:%M:%S"), {r: round(v, 3) for r, v in s.items()}, "total", round(sum(s.values()), 3), flush=True)
    time.sleep(20)
print("all runs ended", {r: round(spent(r), 3) for r in pids}, flush=True)
