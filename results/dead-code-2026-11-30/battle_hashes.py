"""Seeded battle hashes for every kept reference agent, to show a deletion changed no behaviour.

    python results/dead-code-2026-11-30/battle_hashes.py > hashes.json

Each agent plays seeded battles against HeuristicBot, on Showdown's own simulator in-process (``arena.local``,
both seats) and on the fast sim. Search agents get a budget that cannot expire and fixed sample counts, so the
clock cannot change a decision (the same setup as ``scripts/perf_golden.py``). The output is each battle's
outcome, turn count and a digest of the whole protocol, plus one digest of everything. Run it before and after
a change: the two outputs must be identical. ``ArceusCPU`` and ``MCTSNoLLM`` decide against a clock, so they are
left out of the hash and only smoke-played (see the README).
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["LANGFUSE_HOST"] = ""

import agents.v1_search.agent as v1  # noqa: E402
from agents.arceus.agent import Arceus  # noqa: E402
from agents.max_power.agent import MaxPowerBot  # noqa: E402
from agents.pokechamp_nollm.agent import PokeChampNoLLM  # noqa: E402
from agents.random.agent import RandomBot  # noqa: E402
from agents.v0_heuristic.agent import HeuristicBot  # noqa: E402
from agents.v1_search.agent import SearchBot  # noqa: E402
from arena.local import BattleHost, play_battle  # noqa: E402
from arena.runner import TimedAgentWrapper  # noqa: E402
from arena.sim import BattleSimulator  # noqa: E402
from pkmn_engine.deterministic import DeterministicEngine  # noqa: E402

AGENTS = {
    "random": RandomBot,
    "max-power": MaxPowerBot,
    "v0-heuristic": HeuristicBot,
    "v1-search": lambda: SearchBot(budget_ms=1e7, max_samples=4),
    "v2-pokechamp": Arceus,
    "pokechamp_nollm": PokeChampNoLLM,
}
FAST_AGENTS = {
    "random": RandomBot,
    "max-power": MaxPowerBot,
    "v0-heuristic": HeuristicBot,
    "v1-search": lambda: SearchBot(engine=DeterministicEngine(seed=42), budget_ms=1e7, max_samples=4),
}


v1.ROUND_CAP_S = float("inf")  # a loaded machine must not make SearchBot drop to the fast sim mid-battle


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=repr).encode()).hexdigest()[:16]


def close(agent) -> None:
    engine = getattr(agent, "_engine", None)
    if engine is not None and hasattr(engine, "close"):
        engine.close()


def local_battles(host, pool) -> dict:
    out = {}
    for name, make in AGENTS.items():
        rows = []
        for index, seed in ((0, 21), (1, 22)):
            random.seed(seed)
            agent = make()
            ours = TimedAgentWrapper(agent, 600.0, reset_timeout_seconds=600.0, seed=seed)
            theirs = TimedAgentWrapper(HeuristicBot(), 600.0, seed=seed + 1)
            r = play_battle(host, ours, theirs, index=index, seed=seed, pool=pool, keep_protocol=True)
            close(agent)
            rows.append({"outcome": r.record["outcome"], "turns": r.record["turns"], "protocol": digest(r.protocol)})
        out[name] = rows
    return out


def fast_battles() -> dict:
    out = {}
    for name, make in FAST_AGENTS.items():
        rows = []
        for seed in (31, 32):
            random.seed(seed)
            agent = make()
            r = BattleSimulator(seed=seed).run_battle(agent, HeuristicBot())
            close(agent)
            rows.append({"winner": r.winner, "turns": r.turns, "protocol": digest(r.protocol)})
        out[name] = rows
    return out


def main() -> None:
    with BattleHost() as host, ThreadPoolExecutor(max_workers=2) as pool:
        result = {"local": local_battles(host, pool), "fast": fast_battles()}
    result["all"] = digest(result)
    json.dump(result, sys.stdout, indent=1, sort_keys=True)
    print()


if __name__ == "__main__":
    main()
