"""Replays recorded ArceusCPU positions offline: full depth 2 (no budget), timing each decision.

    python replay.py STATES.pkl [--limit N] [--dump-requests FILE] [--workers 2] [--out times.jsonl]
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time

ROOT = os.environ.get("REPO", os.getcwd())
sys.path.insert(0, ROOT)
os.environ.setdefault("LANGFUSE_HOST", "")

import pkmn_engine.showdown_sim as sim_mod  # noqa: E402
from agents.arceus.agent import Arceus  # noqa: E402


def load(path, limit):
    out = []
    with open(path, "rb") as f:
        while True:
            try:
                out.append(pickle.load(f))
            except EOFError:
                break
    usable = [s for s in out if len(s.get_legal_actions()) > 1 and s.opponent_active is not None]
    return usable[:limit] if limit else usable


def main():
    p = argparse.ArgumentParser()
    p.add_argument("states")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--dump-requests", default="")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--out", default="")
    p.add_argument("--repeat", type=int, default=1)
    a = p.parse_args()
    states = load(a.states, a.limit)
    if a.dump_requests:
        orig = sim_mod.ShowdownSimEngine._send
        fh = open(a.dump_requests, "w")

        def _send(self, request, k=0):
            if "pairs" in request:
                fh.write(json.dumps(request) + "\n")
            return orig(self, request, k)
        sim_mod.ShowdownSimEngine._send = _send
    os.environ["ARCEUS_SIM_WORKERS"] = str(a.workers)
    agent = Arceus()
    agent.engine  # start Node
    agent._search(states[0], agent.engine, None)  # warm
    out = open(a.out, "w") if a.out else None
    times = []
    for rep in range(a.repeat):
        for i, s in enumerate(states):
            t = time.perf_counter()
            action = agent._search(s, agent.engine, None)
            ms = (time.perf_counter() - t) * 1000
            times.append(ms)
            if out:
                out.write(json.dumps({"i": i, "ms": round(ms, 1), "action": str(action)}) + "\n")
    times.sort()
    n = len(times)
    print(f"n={n} mean={sum(times)/n:.1f} p50={times[n//2]:.1f} p90={times[int(.9*n)]:.1f} max={times[-1]:.1f} "
          f"<=400: {100*sum(t <= 400 for t in times)/n:.1f}%  load={os.getloadavg()[0]:.1f}")
    agent.engine.close()


if __name__ == "__main__":
    main()
