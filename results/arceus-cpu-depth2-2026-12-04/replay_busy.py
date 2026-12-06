"""Full depth-2 decisions on recorded positions (plain Arceus, budget off), optionally with a busy Python thread.

    REPO=CHECKOUT [BUSY=1] python replay_busy.py STATES.pkl N   (STATES.pkl: $PROF_STATES from prof_agent.py)
"""
import os, sys, threading, time, random, json
sys.path.insert(0, os.environ["REPO"])
os.environ.setdefault("LANGFUSE_HOST", "")
from replay import load
from agents.arceus.agent import Arceus
stop = False
def busy():
    r = random.Random(1)
    while not stop:
        end = time.perf_counter() + r.uniform(0.001, 0.003)
        while time.perf_counter() < end:
            pass
        time.sleep(r.uniform(0.0005, 0.002))
if os.environ.get("BUSY"):
    threading.Thread(target=busy, daemon=True).start()
states = load(sys.argv[1], int(sys.argv[2]))
agent = Arceus()
agent._search(states[0], agent.engine, None)
ts = []
for s in states:
    t = time.perf_counter(); agent._search(s, agent.engine, None); ts.append((time.perf_counter() - t) * 1000)
stop = True
ts.sort(); n = len(ts)
print(f"BUSY={os.environ.get('BUSY','')} mean={sum(ts)/n:.1f} p50={ts[n//2]:.1f} p90={ts[int(.9*n)]:.1f} <=400 {100*sum(t<=400 for t in ts)/n:.0f}% load={os.getloadavg()[0]:.1f}")
agent.engine.close()
