"""Offline check of the rollout leaf value: how well does it predict who wins the battle?

Reads the decisions Arceus made against Mewtwo (``arena.run --engine local --log-decisions DIR --log-sides challenger``),
takes a random sample of them, scores each position as a leaf (static, and playouts of H turns with N playouts), and
reports the AUC of each score against the battle's outcome, with a bootstrap interval over battles.

    PYTHONPATH=. python results/leaf-rollout/offline.py DIR --sample 400 --seed 5 --out values.json
"""

from __future__ import annotations

import argparse
import json
import random
import time
from collections import defaultdict
from pathlib import Path

from agents.arceus_rollout.agent import Playouts
from agents.pokechamp.search import opponent_view
from agents.v1_search.agent import SearchBot
from arena.decision_log import read_decisions, state_from_dict
from pkmn_engine.showdown_sim import ShowdownSimEngine


def auc(scores, labels):
    order = sorted(range(len(scores)), key=lambda k: scores[k])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if not n_pos or not n_neg:
        return float("nan")
    return (sum(r for r, y in zip(ranks, labels) if y == 1) - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--sample", type=int, default=400)
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--hs", default="2,3,4")
    ap.add_argument("--n", type=int, default=4)
    ap.add_argument("--min-turn", type=int, default=2)
    ap.add_argument("--out", default="values.json")
    args = ap.parse_args()
    rows = [r for r in read_decisions([args.dir]) if r["outcome"] in ("win", "loss") and r["turn"] >= args.min_turn]
    random.Random(args.seed).shuffle(rows)
    rows = rows[:args.sample]
    engine = ShowdownSimEngine(seed=args.seed, workers=2)
    bot = SearchBot(engine=engine)
    playouts = Playouts(engine, bot)
    hs = [int(h) for h in args.hs.split(",")]
    positions = []
    for r in rows:
        s = state_from_dict(r["state"])
        positions.append((s, opponent_view(s, engine)))
    out = {"battle": [r["battle_id"] for r in rows], "label": [int(r["outcome"] == "win") for r in rows],
           "turn": [r["turn"] for r in rows], "static": [bot.evaluate_state(a, b) for a, b in positions]}
    for h in hs:
        t = time.time()
        out[f"h{h}"] = []
        for i in range(0, len(positions), 50):
            out[f"h{h}"] += playouts.values(positions[i:i + 50], h, args.n)
        print(f"h={h} n={args.n}: {(time.time() - t) / len(positions) * 1000:.1f} ms per position", flush=True)
    json.dump(out, open(args.out, "w"))
    engine.close()
    report(out, hs)


def report(out, hs, boot: int = 400) -> None:
    labels, battles = out["label"], out["battle"]
    by_battle = defaultdict(list)
    for k, b in enumerate(battles):
        by_battle[b].append(k)
    keys = list(by_battle)
    rng = random.Random(1)
    variants = {"static": out["static"]}
    for h in hs:
        for w in (0.25, 0.5, 0.75, 1.0):
            variants[f"w={w} h={h}"] = [(1 - w) * a + w * b for a, b in zip(out["static"], out[f"h{h}"])]
    print(f"{len(labels)} positions from {len(keys)} battles, {sum(labels)} from wins")
    draws = [[k for b in rng.choices(keys, k=len(keys)) for k in by_battle[b]] for _ in range(boot)]
    base = [auc([out["static"][k] for k in idx], [labels[k] for k in idx]) for idx in draws]
    for name, scores in variants.items():
        point = auc(scores, labels)
        boots = [auc([scores[k] for k in idx], [labels[k] for k in idx]) for idx in draws]
        diffs = sorted(b - a for a, b in zip(base, boots))
        lo, hi = diffs[int(0.025 * len(diffs))], diffs[int(0.975 * len(diffs))]
        print(f"{name:14s} AUC {point:.3f}   minus static {point - auc(out['static'], labels):+.3f} (95% {lo:+.3f} to {hi:+.3f})")


if __name__ == "__main__":
    main()
