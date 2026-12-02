"""Plays short in-process battles with every kept agent, so ``coverage run`` sees the live agent paths.

    coverage run -a results/dead-code-2026-11-30/coverage_battles.py

``arena.run --engine local`` plays in spawned worker processes, which coverage does not follow, so this drives
``arena.local.play_battle`` on a thread pool instead. Covers the agents ``battle_hashes.py`` leaves out because they
decide against a clock (``ArceusCPU``, ``MCTSNoLLM``). Not a result: only the executed lines matter.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["LANGFUSE_HOST"] = ""

from agents.arceus_cpu.agent import ArceusCPU  # noqa: E402
from agents.mcts_nollm.agent import MCTSNoLLM  # noqa: E402
from agents.v0_heuristic.agent import HeuristicBot  # noqa: E402
from arena.local import BattleHost, play_battle  # noqa: E402
from arena.runner import TimedAgentWrapper  # noqa: E402

with BattleHost() as host, ThreadPoolExecutor(max_workers=2) as pool:
    for make in (ArceusCPU, MCTSNoLLM):
        for index in (0, 1):
            agent = make()
            ours = TimedAgentWrapper(agent, 10.0, reset_timeout_seconds=30.0, seed=5 + index)
            theirs = TimedAgentWrapper(HeuristicBot(), 10.0, seed=9 + index)
            r = play_battle(host, ours, theirs, index=index, seed=5 + index, pool=pool)
            print(make.__name__, index, r.record["outcome"], r.record["turns"], flush=True)
            engine = getattr(agent, "_engine", None)
            if engine is not None and hasattr(engine, "close"):
                engine.close()
