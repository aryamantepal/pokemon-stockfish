#!/usr/bin/env python3
"""How often do the fitted leaf weights change Arceus's move? Replays logged decisions three ways (#140).

Takes the decisions in a leaf log (``ARCEUS_FITTED_LOG``) from the held-out battles of a ``fit_leaf_weights.py``
report, and plays each one with

    A    the hand-tuned score, on a simulator seeded ``--seed``
    A2   the hand-tuned score again, on a simulator seeded ``--seed + 1``
    B    the fitted weights, on the simulator seeded ``--seed``

The search samples its rolls, so A and A2 differ on some decisions by chance alone. That is the floor for B's changes.
A decision counts as changed when the action (move, switch and Tera flag) differs.

    python scripts/replay_leaf_weights.py --log DIR --report report.json --weights weights.json --n 400 --out replay.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.arceus_fitted.agent import ArceusFitted, load_weights  # noqa: E402
from arena.decision_log import action_to_json, state_from_dict  # noqa: E402
from pkmn_engine.showdown_sim import ShowdownSimEngine  # noqa: E402


def decisions(log_dir: Path, battles: set) -> List[dict]:
    rows = []
    for path in sorted(glob.glob(os.path.join(log_dir, "*.jsonl"))):
        with open(path) as f:
            for line in f:
                r = json.loads(line)
                if r["battle_id"] in battles:
                    rows.append(r)
    return rows


def play(rows: List[dict], weights: Optional[dict], seed: int) -> List[list]:
    agent = ArceusFitted()
    agent.leaf_log = ""
    agent.weights = weights
    agent._engine = ShowdownSimEngine(seed=seed, workers=2)
    out = []
    for r in rows:
        out.append(action_to_json(agent.choose_action(state_from_dict(r["state"]))))
    agent._engine.close()
    return out


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--log", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True, help="the fit_leaf_weights.py report (for the held-out battles)")
    p.add_argument("--weights", type=str, required=True, help="the fitted weights file")
    p.add_argument("--n", type=int, default=400)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    held_out = set(json.loads(args.report.read_text())["held_out_battles"])
    rows = decisions(args.log, held_out)  # only searched decisions are logged
    random.Random(0).shuffle(rows)
    rows = rows[: args.n]
    fitted = load_weights(args.weights)
    a, a2, b = play(rows, None, args.seed), play(rows, None, args.seed + 1), play(rows, fitted, args.seed)
    n = len(rows)
    result = {"decisions": n, "changed_B_vs_A": sum(x != y for x, y in zip(a, b)),
              "changed_A2_vs_A": sum(x != y for x, y in zip(a, a2)),
              "changed_B_vs_A2": sum(x != y for x, y in zip(a2, b)),
              "played_vs_A": sum(r["chosen"] != x for r, x in zip(rows, a))}
    result.update({k.replace("changed", "rate"): result[k] / n for k in list(result) if k.startswith("changed")})
    print(json.dumps(result, indent=2))
    if args.out:
        args.out.write_text(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
