"""Picks ``agents.arceus_unseen.agent.COEFFICIENT`` from our own logged Arceus decisions (#140), not from the 216600 battles.

    PYTHONPATH=. python scripts/fit_unseen_coefficient.py data/decisions/arceus-mewtwo --max-battles 1500 --out features.npz

For each logged decision of the challenger it computes ``SearchBot``'s evaluation of the position, how many opponent
Pokémon are unseen, and the matchup term (``UnseenMatchup.term``) per unseen Pokémon. A logistic regression of the
battle's outcome on those, fit on one half of the battles, gives the matchup term's weight in evaluation points
(its coefficient over the evaluation's). The other half scores each weight by log loss. The number of unseen Pokémon
is a covariate of its own, so the fit credits the matchup term only for what it adds beyond a flat count.
"""

from __future__ import annotations

import argparse
from typing import Dict, List, Tuple
import zlib
from pathlib import Path

import numpy as np

from agents.arceus_unseen.agent import UnseenMatchup
from agents.v1_search.agent import SearchBot
from arena.decision_log import read_decisions, state_from_dict


def features(paths: List[Path], side: str, max_battles: int, stride: int) -> np.ndarray:
    bot = SearchBot()
    rows: List[Tuple[float, ...]] = []
    seen: Dict[Tuple[str, str], int] = {}
    for d in read_decisions(paths):
        if d["side"] != side or not d["own"] or d["outcome"] == "draw":
            continue
        key = (d["run"], d["battle_id"])
        if key not in seen:
            if len(seen) >= max_battles:
                continue
            seen[key] = len(seen)
        if d["turn"] % stride:
            continue
        state = state_from_dict(d["state"])
        if state.opponent_active is None or state.active_pokemon is None:
            continue
        matchup = UnseenMatchup(state)
        base = bot.evaluate_state(state, bot._opponent_view(state))
        per = matchup.term(state) / matchup.unseen if matchup.unseen else 0.0
        rows.append((seen[key], base, matchup.unseen, per, 1.0 if d["outcome"] == "win" else 0.0, d["turn"]))
    return np.array(rows)


def logistic(x: np.ndarray, y: np.ndarray, ridge: float = 1e-3, steps: int = 50) -> np.ndarray:
    x = np.column_stack([np.ones(len(x)), x])
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ w))
        hess = x.T @ (x * (p * (1 - p))[:, None]) + ridge * np.eye(len(w))
        w += np.linalg.solve(hess, x.T @ (y - p) - ridge * w)
    return w


def log_loss(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    z = np.column_stack([np.ones(len(x)), x]) @ w
    return float(np.mean(np.logaddexp(0, z) - y * z))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--side", default="challenger")
    ap.add_argument("--max-battles", type=int, default=1500)
    ap.add_argument("--stride", type=int, default=2, help="keep every Nth turn")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    data = features([Path(p) for p in args.logs], args.side, args.max_battles, args.stride)
    if args.out:
        np.save(args.out, data)
    battle, base, unseen, per, y = data[:, 0], data[:, 1], data[:, 2], data[:, 3], data[:, 4]
    print(f"{len(data)} positions, {int(battle.max()) + 1} battles, win share {y.mean():.3f}, mean unseen {unseen.mean():.2f}")
    train = np.array([zlib.crc32(str(int(b)).encode()) % 2 == 0 for b in battle])
    cols = np.column_stack([base, unseen, unseen * per])
    for name, x in (("eval only", cols[:, :1]), ("eval + unseen count", cols[:, :2]), ("eval + unseen count + matchup", cols)):
        w = logistic(x[train], y[train])
        print(f"{name}: weights {np.round(w, 4)}, held-out log loss {log_loss(x[~train], y[~train], w):.5f}")
    w = logistic(cols, y)
    print(f"all battles, eval + unseen count + matchup: {np.round(w, 4)}; matchup coefficient in evaluation points = {w[3] / w[1]:.3f}")
    for part, mask in (("even battles", train), ("odd battles", ~train)):
        wp = logistic(cols[mask], y[mask])
        print(f"  {part}: matchup coefficient = {wp[3] / wp[1]:.3f}")
    rng = np.random.default_rng(0)
    ids = np.unique(battle)
    boots = []
    for _ in range(200):
        pick = rng.choice(ids, len(ids))
        mask = np.isin(battle, pick)
        wb = logistic(cols[mask], y[mask])
        boots.append(wb[3] / wb[1])
    print(f"  bootstrap over battles: 2.5% {np.percentile(boots, 2.5):.3f}, median {np.median(boots):.3f}, 97.5% {np.percentile(boots, 97.5):.3f}")


if __name__ == "__main__":
    main()
