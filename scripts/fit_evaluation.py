#!/usr/bin/env python3
"""Fit weights for SearchBot's evaluation terms from game outcomes.

``SearchBot.evaluate_state`` is a weighted sum of four terms (``evaluation_components``): material
(HP and status of each team), stat boosts, entry hazards and the active matchup. The weights are
fixed by hand (``EVAL_WEIGHTS``). This fits them by logistic regression of the battle outcome on the
four terms (numpy only, no intercept, a small ridge penalty) and compares, on battles held out of
the fit, the log-loss and accuracy of

    constant   always 0.5
    fixed      the current weights, with one scale factor fitted on the training battles so the
               score becomes a probability
    fitted     the four fitted weights

Positions from one battle are never split between the fit and the held-out set. Draws are dropped.

Usage:
    # a free dataset: HeuristicBot and SearchBot play on the fast sim, every decision is a position
    python scripts/fit_evaluation.py --selfplay 40

    # the decision dataset from scripts/export_decisions.py (needs its eval_components field)
    python scripts/fit_evaluation.py --dataset results/pc-decisions.jsonl

    # both, and keep the fitted weights
    python scripts/fit_evaluation.py --dataset d.jsonl --selfplay 20 --out weights.json

The fitted weights are in logit units. ``relative`` divides them by the material weight so they read
on the same scale as ``EVAL_WEIGHTS`` (material 1.0). This is infrastructure: the fast-sim self-play
data is small and uses one sample team, so do not copy the weights into the bot from it.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.v1_search.agent import EVAL_WEIGHTS  # noqa: E402

NAMES = list(EVAL_WEIGHTS)  # material, boosts, hazards, matchup


class Positions:
    """Positions as a matrix of component values, with each one's battle and win/loss label (1 or 0)."""

    def __init__(self) -> None:
        self.rows: List[List[float]] = []
        self.labels: List[float] = []
        self.battles: List[str] = []

    def add(self, components: Dict[str, float], label: float, battle: str) -> None:
        self.rows.append([float(components[n]) for n in NAMES])
        self.labels.append(label)
        self.battles.append(battle)

    def __len__(self) -> int:
        return len(self.rows)

    def subset(self, battles: set) -> Tuple[np.ndarray, np.ndarray]:
        keep = [i for i, b in enumerate(self.battles) if b in battles]
        return np.array([self.rows[i] for i in keep]).reshape(-1, len(NAMES)), np.array([self.labels[i] for i in keep])


def load_dataset(path: Path, positions: Positions) -> int:
    """Adds the rows of an exported decision dataset (JSONL or CSV) that have components and a win or loss."""
    if path.suffix == ".csv":
        with open(path, newline="", encoding="utf-8") as f:
            rows = [{k: json.loads(v) if k == "eval_components" and v else v for k, v in row.items()} for row in csv.DictReader(f)]
    else:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    added = 0
    for row in rows:
        components, outcome = row.get("eval_components"), row.get("outcome")
        if not components or outcome not in ("win", "loss"):
            continue
        positions.add(components, 1.0 if outcome == "win" else 0.0, f"{row['agent']}/{row['battle_id']}")
        added += 1
    return added


def generate_selfplay(n: int, positions: Positions, seed: int = 0) -> int:
    """Plays ``n`` fast-sim battles (HeuristicBot vs SearchBot, then each against a copy of itself) and
    adds every decision's position, from the side that made it, labelled by that side's result."""
    from agents.v0_heuristic.agent import HeuristicBot
    from agents.v1_search.agent import SearchBot
    from arena.sim import BattleSimulator
    from pkmn_engine.agent import BaseAgent
    from pkmn_engine.deterministic import DeterministicEngine

    judge = SearchBot(engine=DeterministicEngine(seed=seed))

    class Recorder(BaseAgent):
        """Plays as ``agent`` and notes the components of each position it faces."""

        def __init__(self, name: str, agent: BaseAgent):
            super().__init__(name)
            self.agent = agent
            self.seen: List[Dict[str, float]] = []

        def reset(self, battle_id: str) -> None:
            self.agent.reset(battle_id)

        def choose_action(self, state):
            if state.active_pokemon is not None:
                self.seen.append(judge.evaluation_components(state, judge._opponent_view(state)))
            return self.agent.choose_action(state)

    def make(kind: str, i: int):
        if kind == "H":
            return HeuristicBot()
        return SearchBot(engine=DeterministicEngine(seed=seed + i), budget_ms=15.0, max_samples=4)

    pairings = [("H", "S"), ("H", "H"), ("S", "S")]
    added = 0
    for i in range(n):
        kinds = pairings[i % len(pairings)]
        a, b = Recorder("A", make(kinds[0], i)), Recorder("B", make(kinds[1], i + 1))
        first, second = (a, b) if (i // len(pairings)) % 2 == 0 else (b, a)
        result = BattleSimulator(max_turns=100, seed=seed + i).run_battle(first, second, battle_id=f"selfplay-{i}")
        if result.winner not in ("A", "B"):
            continue
        for recorder in (a, b):
            for components in recorder.seen:
                positions.add(components, 1.0 if result.winner == recorder.name else 0.0, f"selfplay-{i}/{recorder.name}")
                added += 1
    return added


# --- Logistic regression ----------------------------------------------------


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1e-3, iterations: int = 50) -> np.ndarray:
    """Newton's method for logistic regression without an intercept, with a ridge penalty ``l2``."""
    w = np.zeros(X.shape[1])
    for _ in range(iterations):
        p = _sigmoid(X @ w)
        gradient = X.T @ (p - y) + l2 * w
        hessian = X.T @ (X * (p * (1 - p))[:, None]) + l2 * np.eye(X.shape[1])
        step = np.linalg.solve(hessian, gradient)
        w = w - step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def accuracy(z: np.ndarray, y: np.ndarray) -> float:
    """Share of positions where the sign of the score picks the winner (a score of 0 counts as wrong)."""
    return float(np.mean((z > 0) == (y > 0.5)) if len(y) else 0.0)


def split_battles(battles: Sequence[str], test_fraction: float, seed: int) -> Tuple[set, set]:
    unique = sorted(set(battles))
    random.Random(seed).shuffle(unique)
    n_test = max(1, round(len(unique) * test_fraction)) if len(unique) > 1 else 0
    return set(unique[n_test:]), set(unique[:n_test])


def evaluate(positions: Positions, test_fraction: float = 0.25, seed: int = 0, l2: float = 1e-3) -> dict:
    """Fits on the training battles and scores the constant, fixed-weight and fitted models on the held-out ones."""
    train_battles, test_battles = split_battles(positions.battles, test_fraction, seed)
    if not train_battles or not test_battles:
        raise ValueError("need positions from at least two battles to hold some out")
    X_train, y_train = positions.subset(train_battles)
    X_test, y_test = positions.subset(test_battles)
    fixed = np.array([EVAL_WEIGHTS[n] for n in NAMES])

    scale = float(fit_logistic((X_train @ fixed)[:, None], y_train, l2=1e-6)[0])
    fitted = fit_logistic(X_train, y_train, l2=l2)
    z_fixed, z_fitted = scale * (X_test @ fixed), X_test @ fitted
    material = fitted[NAMES.index("material")]
    return {
        "positions": {"train": len(y_train), "held_out": len(y_test)},
        "battles": {"train": len(train_battles), "held_out": len(test_battles)},
        "constant": {"log_loss": log_loss(np.full(len(y_test), 0.5), y_test), "accuracy": 0.5},
        "fixed": {"log_loss": log_loss(_sigmoid(z_fixed), y_test), "accuracy": accuracy(z_fixed, y_test),
                  "weights": dict(EVAL_WEIGHTS), "scale": scale},
        "fitted": {"log_loss": log_loss(_sigmoid(z_fitted), y_test), "accuracy": accuracy(z_fitted, y_test),
                   "weights": dict(zip(NAMES, map(float, fitted))),
                   "relative": dict(zip(NAMES, (float(w / material) for w in fitted))) if abs(material) > 1e-9 else None},
    }


def format_report(r: dict) -> str:
    lines = [
        f"Positions: {r['positions']['train']} train / {r['positions']['held_out']} held out "
        f"({r['battles']['train']} / {r['battles']['held_out']} battles)",
        f"{'model':<10}{'log-loss':>10}{'accuracy':>10}",
    ]
    for name in ("constant", "fixed", "fitted"):
        lines.append(f"{name:<10}{r[name]['log_loss']:>10.4f}{r[name]['accuracy']:>10.3f}")
    lines.append("")
    lines.append(f"{'term':<10}{'fixed':>9}{'fitted':>9}{'relative':>10}")
    relative = r["fitted"]["relative"] or {}
    for n in NAMES:
        rel = f"{relative[n]:.3f}" if n in relative else "n/a"
        lines.append(f"{n:<10}{r['fixed']['weights'][n]:>9.3f}{r['fitted']['weights'][n]:>9.3f}{rel:>10}")
    lines.append(f"(fixed weights use one fitted scale factor, {r['fixed']['scale']:.3f}, to turn the score into a probability)")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Fit SearchBot's evaluation weights from game outcomes.")
    parser.add_argument("--dataset", type=Path, action="append", default=[], help="A decision dataset from export_decisions.py (repeatable).")
    parser.add_argument("--selfplay", type=int, default=0, metavar="N", help="Also play N fast-sim battles (HeuristicBot, SearchBot) for free positions.")
    parser.add_argument("--test-fraction", type=float, default=0.25)
    parser.add_argument("--l2", type=float, default=1e-3, help="Ridge penalty. Default: 0.001.")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, default=None, help="Write the report as JSON.")
    args = parser.parse_args(argv)
    if not args.dataset and not args.selfplay:
        parser.error("give --dataset, --selfplay N, or both")

    positions = Positions()
    for path in args.dataset:
        print(f"{path}: {load_dataset(path, positions)} positions with components and a win or loss")
    if args.selfplay:
        print(f"self-play: {generate_selfplay(args.selfplay, positions, args.seed)} positions from {args.selfplay} battles")
    try:
        report = evaluate(positions, args.test_fraction, args.seed, args.l2)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(format_report(report))
    if args.out:
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
