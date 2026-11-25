"""Time ``pokechamp_nollm``'s ``choose_action`` on recorded positions, without playing a battle.

The positions are the ones in ``results/pokechamp-leaf-diagnostic-2026-11-20/positions.pkl`` (one per decision,
spread evenly through the file). The search settings come from the environment, as for the agent:

    POKECHAMP_DEPTH=3 POKECHAMP_TOPK=2 POKECHAMP_TOPK_REPLIES=2 POKECHAMP_SAMPLES=8 POKECHAMP_SAMPLES2=2 \\
        python results/pokechamp-depth-k-2026-11-25/time_decisions.py --n 10

A first call on the first position starts the Node simulator and is not timed (``--no-warmup`` to include it).
Prints one line per position, then the mean and max milliseconds per decision. Run it alone: anything else
using the CPU inflates the times.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "results" / "pokechamp-leaf-diagnostic-2026-11-20"))

os.environ["LANGFUSE_HOST"] = ""
os.environ["LANGFUSE_BASE_URL"] = ""

from common import load_positions  # noqa: E402

from agents.pokechamp_nollm.agent import PokeChampNoLLM  # noqa: E402

SETTINGS = ("POKECHAMP_DEPTH", "POKECHAMP_TOPK", "POKECHAMP_TOPK_REPLIES", "POKECHAMP_SAMPLES",
            "POKECHAMP_SAMPLES2", "POKECHAMP_LAMBDA", "POKECHAMP_BUDGET_MS")


def pick_positions(n: int) -> list[dict]:
    """``n`` positions with more than one legal action, from distinct decisions, spread through the file."""
    seen, usable = set(), []
    for record in load_positions():
        state = record["state"]
        if record["decision"] in seen or state.opponent_active is None or len(state.get_legal_actions()) <= 1:
            continue
        seen.add(record["decision"])
        usable.append(record)
    step = max(1, len(usable) // n)
    return usable[::step][:n]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=10, help="positions to time")
    parser.add_argument("--no-warmup", action="store_true", help="time the first call too (it includes starting the simulator)")
    args = parser.parse_args()

    print("settings:", {k: os.environ[k] for k in SETTINGS if os.environ.get(k)} or "defaults")
    agent = PokeChampNoLLM()
    print(f"depth={agent.depth} top_k={agent.top_k} top_k_replies={agent.top_k_replies} samples={agent.samples} "
          f"samples2={agent.samples2} budget_ms={agent.budget_ms}")
    records = pick_positions(args.n)
    if not records:
        sys.exit("no usable positions")
    if not args.no_warmup:
        agent.choose_action(records[0]["state"])
    times = []
    for record in records:
        started = time.monotonic()
        action = agent.choose_action(record["state"])
        ms = (time.monotonic() - started) * 1000
        times.append(ms)
        print(f"{record['battle']} turn {record['turn']:>2}: {ms:8.1f} ms  {action.type.value}:{action.choice}")
    print(f"{len(times)} decisions: mean {sum(times) / len(times):.1f} ms, max {max(times):.1f} ms")


if __name__ == "__main__":
    main()
