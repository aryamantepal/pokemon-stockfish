"""Arceus's root as a simultaneous-move game (#175): solve the payoff matrix for a Nash mixed strategy.

``agents.pokechamp.search`` picks the action whose worst reply is best, as if the opponent saw our choice first. A turn
is simultaneous, so the root is a matrix game: our actions by the opponent's replies, valued by the same simulations.
This module fills that matrix with the search's own values (``search._action_values``, ``search._best_one_turn``) and
solves it. Nothing under ``agents/pokechamp/`` changes; the private helpers are called as they are.

``nash_root`` has two matrices (``mode``):

* ``depth1``: every action by every reply, the first turn's mean over its sims. The second turn is not searched.
* ``depth2``: our ``top_k`` actions (ranked by their Nash weight in the depth-1 game) against the union of each one's
  ``top_k_replies`` worst replies, every cell searched one more turn with ``samples2`` sims, as ``search._deepen`` does
  for the pairs it keeps. The game value of this matrix replaces the min.

The answer is the best action of the mixed strategy (``play="argmax"``) or a draw from it (``play="sample"``).
"""

from __future__ import annotations

import random
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from agents.pokechamp import search
from agents.pokechamp.search import Budget, Engine, Roles, SearchTimeout
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


def solve_game(payoffs: Sequence[Sequence[float]]) -> Tuple[List[float], float]:
    """The row player's optimal mixed strategy and the game value, for the row player maximising ``payoffs``.

    Exact, by the simplex method on the standard linear program for a matrix game: shift the payoffs to be positive,
    then maximise ``sum(w)`` subject to ``A w <= 1``, ``w >= 0``. The slack columns of the final tableau are the row
    player's strategy, up to scale. Bland's rule keeps it from cycling on ties."""
    a = np.asarray(payoffs, dtype=float)
    n, m = a.shape
    low, high = float(a.min()), float(a.max())
    if high - low < 1e-12:
        return [1.0 / n] * n, low
    shifted = (a - low) / (high - low) + 1.0  # in [1, 2]
    table = np.zeros((n + 1, m + n + 1))
    table[:n, :m] = shifted
    table[:n, m:m + n] = np.eye(n)
    table[:n, -1] = 1.0
    table[n, :m] = -1.0
    basis = list(range(m, m + n))
    for _ in range(50 * (n + m)):
        cols = np.flatnonzero(table[n, :-1] < -1e-12)
        if cols.size == 0:
            break
        col = int(cols[0])
        column = table[:n, col]
        ratios = np.full(n, np.inf)
        positive = column > 1e-12
        ratios[positive] = table[:n, -1][positive] / column[positive]
        best = ratios.min()
        row = min((i for i in range(n) if ratios[i] <= best + 1e-12), key=lambda i: basis[i])  # Bland: smallest index
        table[row] /= table[row, col]
        for i in range(n + 1):
            if i != row:
                table[i] -= table[i, col] * table[row]
        basis[row] = col
    u = np.maximum(table[n, m:m + n], 0.0)
    total = float(u.sum())
    if total <= 0:
        return [1.0 / n] * n, low
    x = (u / total).tolist()
    value = 1.0 / total
    return x, (value - 1.0) * (high - low) + low


def _pick(x: Sequence[float], play: str, rng: random.Random) -> int:
    if play == "sample":
        return rng.choices(range(len(x)), weights=[max(p, 0.0) for p in x])[0]
    return max(range(len(x)), key=lambda i: x[i])  # a tie goes to the first


def nash_root(state: BattleState, roles: Roles, engine: Engine, samples: int, top_k: int, top_k_replies: int,
              samples2: int, mode: str = "depth2", play: str = "argmax",
              rng: Optional[random.Random] = None) -> Action:
    """The action to play, from the root matrix game (see the module docstring)."""
    assert mode in ("depth1", "depth2") and play in ("argmax", "sample")
    rng = rng or random.Random()
    opp_state = search.opponent_view(state, engine)
    keep: Dict[str, object] = {}
    first = search._action_values(engine, state, opp_state, 1, roles, min, samples, keep=keep,
                                  report=roles.budget)
    if not keep:  # no replies: the values are the position's own
        return max(first, key=lambda pair: pair[1])[0]
    candidates: List[Action] = keep["candidates"]  # type: ignore[assignment]
    matrix: List[List[float]] = keep["pair_values"]  # type: ignore[assignment]
    x1, _ = solve_game(matrix)
    if mode == "depth1":
        return candidates[_pick(x1, play, rng)]
    try:
        answer = _depth2(engine, roles, keep, first, x1, top_k, top_k_replies, samples2, play, rng)
    except SearchTimeout:
        search._note_depth2(roles, False)
        return candidates[_pick(x1, play, rng)]
    search._note_depth2(roles, True)
    return answer


def _depth2(engine: Engine, roles: Roles, keep: Dict[str, object], first: List[Tuple[Action, float]],
            x1: List[float], top_k: int, top_k_replies: int, samples2: int, play: str,
            rng: random.Random) -> Action:
    candidates: List[Action] = keep["candidates"]  # type: ignore[assignment]
    replies: List[Action] = keep["replies"]  # type: ignore[assignment]
    pairs: List[Tuple[int, int]] = keep["pairs"]  # type: ignore[assignment]
    pair_values: List[List[float]] = keep["pair_values"]  # type: ignore[assignment]
    rounds = keep["rounds"]
    index = {pair: k for k, pair in enumerate(pairs)}
    ranked = sorted(range(len(candidates)), key=lambda i: (-x1[i], -first[i][1]))
    rows = ranked[:top_k]
    cols = sorted({j for i in rows for j in sorted(range(len(replies)), key=lambda j: pair_values[i][j])[:top_k_replies]})
    cells = [(i, j) for i in rows for j in cols]
    sims = {cell: [r[index[cell]] for r in rounds[:samples2]] for cell in cells}  # type: ignore[index]
    below = [o for cell in cells for o in sims[cell] if not o.winner]
    best = search._best_one_turn(engine, [(o.state1, o.state2) for o in below], roles, min, samples2)
    values: Dict[Tuple[int, int], float] = {}
    try:
        for cell in cells:
            if roles.budget is not None and roles.budget.expired():
                raise SearchTimeout
            outcomes = sims[cell]
            values[cell] = sum(search._terminal_value(o.winner, 2) if o.winner else next(best)
                               for o in outcomes) / len(outcomes)
    finally:
        best.close()
    x, _ = solve_game([[values[i, j] for j in cols] for i in rows])
    if roles.trace is not None:
        roles.trace.values = [(candidates[i], float(p)) for i, p in zip(rows, x)]
    return candidates[rows[_pick(x, play, rng)]]
