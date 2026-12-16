#!/usr/bin/env python3
"""Fit the weights of ArceusFitted's leaf score from the leaves its search scored (#140).

Input is the leaf log ``ArceusFitted`` writes when ``ARCEUS_FITTED_LOG`` is set, plus the ``--results-jsonl`` of the
run that made it (for each battle's outcome). Each logged decision holds up to 60 of the leaves the search scored,
as rows of ``agents.arceus_fitted.features.COLUMNS``. Every leaf is labelled with its battle's outcome (win 1, loss 0,
draws dropped) and each decision counts once, however many of its leaves were logged.

The fit is a logistic regression with no intercept, shrunk toward the hand-tuned weights: the prior mean is the
hand-tuned score times one fitted scale (logit per point), and the strength ``l2`` is chosen by 5-fold cross-validation
over the training battles. The ``revealed`` column (how many Pokémon the opponent has shown) is the same for every leaf
of a decision, so it can only absorb a difference between decisions. It is fitted, to keep that shift out of the other
weights, and is never used to score a leaf.

Battles, not decisions, are split between the fit (75%) and the held-out set. On the held-out leaves it compares

    constant     0.5
    hand         the hand-tuned score times its fitted scale
    hand+shift   the same with ``revealed`` as a free extra term: the baseline for what a between-decision shift alone buys
    fitted       the fitted weights, ``revealed`` included
    fitted-bot   the fitted weights with ``revealed`` set to its training mean: what the agent can use

in log-loss and accuracy, with 95% bootstrap intervals over held-out battles for each model's difference from ``hand``.

    python scripts/fit_leaf_weights.py --log DIR --results data.jsonl --out report.json --weights-out weights.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.arceus_fitted.features import COLUMNS, HAND_WEIGHTS, NUISANCE, TERMS  # noqa: E402

K = len(COLUMNS)
HAND = np.array([HAND_WEIGHTS[t] for t in TERMS] + [0.0] * len(NUISANCE))


class Leaves:
    """Leaf feature rows with their label, decision and battle."""

    def __init__(self) -> None:
        self.X: np.ndarray = np.zeros((0, K))
        self.y: np.ndarray = np.zeros(0)
        self.w: np.ndarray = np.zeros(0)
        self.battle: List[str] = []
        self.decision: List[Tuple[str, int]] = []

    def __len__(self) -> int:
        return len(self.y)

    def take(self, battles: set) -> "Leaves":
        keep = np.array([b in battles for b in self.battle])
        out = Leaves()
        out.X, out.y, out.w = self.X[keep], self.y[keep], self.w[keep]
        out.battle = [b for b, k in zip(self.battle, keep) if k]
        out.decision = [d for d, k in zip(self.decision, keep) if k]
        return out


def load(log_dir: Path, results: Path) -> Leaves:
    outcomes: Dict[str, float] = {}
    for line in results.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            if r.get("outcome") in ("win", "loss") and not r.get("unplayed"):
                outcomes[r["battle_id"]] = 1.0 if r["outcome"] == "win" else 0.0
    rows: List[List[float]] = []
    y: List[float] = []
    w: List[float] = []
    battle: List[str] = []
    decision: List[Tuple[str, int]] = []
    for path in sorted(glob.glob(os.path.join(log_dir, "*.jsonl"))):
        with open(path) as f:
            for line in f:
                r = json.loads(line)
                if r["battle_id"] not in outcomes or not r["leaves"]:
                    continue
                if r["columns"] != list(COLUMNS):
                    raise ValueError(f"{path}: columns {r['columns']} are not {list(COLUMNS)}")
                n = len(r["leaves"])
                for leaf in r["leaves"]:
                    rows.append(leaf)
                    y.append(outcomes[r["battle_id"]])
                    w.append(1.0 / n)
                    battle.append(r["battle_id"])
                    decision.append((r["battle_id"], r["turn"]))
    out = Leaves()
    out.X, out.y, out.w, out.battle, out.decision = np.array(rows), np.array(y), np.array(w), battle, decision
    return out


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def fit(X: np.ndarray, y: np.ndarray, w: np.ndarray, prior: np.ndarray, l2: float, columns: Optional[Sequence[int]] = None,
        iterations: int = 60) -> np.ndarray:
    """Weighted logistic regression, no intercept, penalty ``l2 / 2 * |beta - prior|^2``. Columns not in ``columns`` stay at the prior."""
    cols = list(range(X.shape[1])) if columns is None else list(columns)
    beta = prior.copy()
    for _ in range(iterations):
        p = sigmoid(X @ beta)
        A = X[:, cols]
        g = A.T @ (w * (p - y)) + l2 * (beta[cols] - prior[cols])
        h = A.T @ (A * (w * p * (1 - p))[:, None]) + l2 * np.eye(len(cols))
        step = np.linalg.solve(h, g)
        beta[cols] -= step
        if np.max(np.abs(step)) < 1e-9:
            break
    return beta


def log_loss_terms(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def scale_of(X: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    """Logit per hand-tuned point."""
    return float(fit((X @ HAND)[:, None], y, w, np.zeros(1), 1e-9)[0])


def choose_l2(train: Leaves, prior_scale: float, grid: Sequence[float], folds: int, seed: int) -> Tuple[float, Dict[float, float]]:
    battles = sorted(set(train.battle))
    random.Random(seed).shuffle(battles)
    fold_of = {b: i % folds for i, b in enumerate(battles)}
    f = np.array([fold_of[b] for b in train.battle])
    losses: Dict[float, float] = {}
    for l2 in grid:
        total, weight = 0.0, 0.0
        for k in range(folds):
            tr, te = f != k, f == k
            s = scale_of(train.X[tr], train.y[tr], train.w[tr])
            beta = fit(train.X[tr], train.y[tr], train.w[tr], s * HAND, l2)
            total += float(np.sum(train.w[te] * log_loss_terms(sigmoid(train.X[te] @ beta), train.y[te])))
            weight += float(train.w[te].sum())
        losses[l2] = total / weight
    return min(losses, key=losses.get), losses


def per_battle(test: Leaves, loss: np.ndarray, hit: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Weighted loss sum, weighted hit sum and weight sum for each held-out battle."""
    index = {b: i for i, b in enumerate(sorted(set(test.battle)))}
    ids = np.array([index[b] for b in test.battle])
    n = len(index)
    return (np.bincount(ids, test.w * loss, n), np.bincount(ids, test.w * hit, n), np.bincount(ids, test.w, n))


def bootstrap(models: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]], base: str, draws: int, seed: int) -> dict:
    n = len(models[base][0])
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, n, size=(draws, n))
    out = {}
    stats = {}
    for name, (loss, hit, wt) in models.items():
        stats[name] = (loss[picks].sum(1) / wt[picks].sum(1), hit[picks].sum(1) / wt[picks].sum(1))
        out[name] = {"log_loss": float(loss.sum() / wt.sum()), "accuracy": float(hit.sum() / wt.sum())}
        out[name]["log_loss_ci"] = [float(v) for v in np.percentile(stats[name][0], [2.5, 97.5])]
        out[name]["accuracy_ci"] = [float(v) for v in np.percentile(stats[name][1], [2.5, 97.5])]
    for name in models:
        if name == base:
            continue
        d_loss = stats[name][0] - stats[base][0]  # negative: better than the base
        d_acc = stats[name][1] - stats[base][1]
        out[name]["log_loss_minus_hand"] = {"value": out[name]["log_loss"] - out[base]["log_loss"],
                                            "ci": [float(v) for v in np.percentile(d_loss, [2.5, 97.5])]}
        out[name]["accuracy_minus_hand"] = {"value": out[name]["accuracy"] - out[base]["accuracy"],
                                            "ci": [float(v) for v in np.percentile(d_acc, [2.5, 97.5])]}
    return out


def evaluate(data: Leaves, test_fraction: float, seed: int, grid: Sequence[float], draws: int) -> dict:
    battles = sorted(set(data.battle))
    random.Random(seed).shuffle(battles)
    n_test = max(1, round(len(battles) * test_fraction))
    test_battles, train_battles = set(battles[:n_test]), set(battles[n_test:])
    train, test = data.take(train_battles), data.take(test_battles)

    s = scale_of(train.X, train.y, train.w)
    l2, cv = choose_l2(train, s, grid, 5, seed)
    fitted = fit(train.X, train.y, train.w, s * HAND, l2)
    shift_col = [COLUMNS.index(c) for c in NUISANCE]
    hand_shift = fit(train.X, train.y, train.w, s * HAND, 1e-9, columns=shift_col)  # only the shift is free
    mean_revealed = float(np.average(train.X[:, shift_col[0]], weights=train.w))
    X = test.X
    X_bot = X.copy()
    X_bot[:, shift_col] = mean_revealed
    z = {
        "constant": np.zeros(len(test)),
        "hand": s * (X @ HAND),
        "hand+shift": X @ hand_shift,
        "fitted": X @ fitted,
        "fitted-bot": X_bot @ fitted,
    }
    models = {}
    for name, zz in z.items():
        loss = log_loss_terms(sigmoid(zz), test.y)
        hit = ((zz > 0) == (test.y > 0.5)).astype(float) if name != "constant" else np.full(len(test), 0.5)
        models[name] = per_battle(test, loss, hit)
    result = bootstrap(models, "hand", draws, seed)
    weights = {t: float(fitted[i] / s) for i, t in enumerate(TERMS)}
    return {
        "leaves": {"train": len(train), "held_out": len(test)},
        "decisions": {"train": len(set(train.decision)), "held_out": len(set(test.decision))},
        "battles": {"train": len(train_battles), "held_out": len(test_battles)},
        "scale_logit_per_point": s, "l2": l2, "cv_log_loss": {str(k): v for k, v in cv.items()},
        "weights_hand_units": weights, "hand_weights": {t: HAND_WEIGHTS[t] for t in TERMS},
        "fitted_logit_weights": {c: float(fitted[i]) for i, c in enumerate(COLUMNS)},
        "hand_shift_logit_weights": {c: float(hand_shift[i]) for i, c in enumerate(COLUMNS)},
        "models": result, "held_out_battles": sorted(test_battles), "train_battles": sorted(train_battles),
        "mean_revealed_train": mean_revealed,
    }


def format_report(r: dict) -> str:
    lines = [f"leaves {r['leaves']}, decisions {r['decisions']}, battles {r['battles']}",
             f"scale {r['scale_logit_per_point']:.3f} logit/point, l2 {r['l2']}, cv {r['cv_log_loss']}", "",
             f"{'model':<12}{'log-loss':>10}{'  95% CI':>20}{'  vs hand':>10}{'  95% CI':>20}{'acc':>8}{'  vs hand':>10}{'  95% CI':>20}"]
    for name, m in r["models"].items():
        ll, ac = m.get("log_loss_minus_hand"), m.get("accuracy_minus_hand")
        lines.append(f"{name:<12}{m['log_loss']:>10.4f}  [{m['log_loss_ci'][0]:.4f},{m['log_loss_ci'][1]:.4f}]"
                     + (f"{ll['value']:>+10.4f}  [{ll['ci'][0]:+.4f},{ll['ci'][1]:+.4f}]" if ll else " " * 30)
                     + f"{m['accuracy']:>8.4f}"
                     + (f"{ac['value']:>+10.4f}  [{ac['ci'][0]:+.4f},{ac['ci'][1]:+.4f}]" if ac else ""))
    lines += ["", f"{'term':<10}{'hand':>8}{'fitted':>9}"]
    for t in TERMS:
        lines.append(f"{t:<10}{r['hand_weights'][t]:>8.3f}{r['weights_hand_units'][t]:>9.3f}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--log", type=Path, required=True)
    p.add_argument("--results", type=Path, required=True)
    p.add_argument("--test-fraction", type=float, default=0.25)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--l2-grid", type=float, nargs="+", default=[0.01, 0.1, 1.0, 10.0, 100.0, 1000.0])
    p.add_argument("--bootstrap", type=int, default=2000)
    p.add_argument("--out", type=Path)
    p.add_argument("--weights-out", type=Path, help="Write the fitted weights (hand-tuned units) for agents/arceus_fitted.")
    args = p.parse_args(argv)
    data = load(args.log, args.results)
    if not len(data):
        print("no leaves", file=sys.stderr)
        return 1
    r = evaluate(data, args.test_fraction, args.seed, args.l2_grid, args.bootstrap)
    print(format_report(r))
    if args.out:
        args.out.write_text(json.dumps(r, indent=2))
    if args.weights_out:
        args.weights_out.write_text(json.dumps({"weights": r["weights_hand_units"], "l2": r["l2"],
                                                "fitted_on_battles": r["battles"]["train"]}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
