"""Mewtwo with its root solved as a simultaneous-move game (#175).

``SearchBot`` scores each action by a mix of its worst and its average reply (``worst_case_weight``). This variant fills
the same matrix of mean outcomes (our actions by the opponent's replies), solves it for the opponent's Nash strategy,
and scores each action by its expected outcome against that strategy. Every action in our own Nash support then
scores the game value; ties go to the action our strategy weights most. Everything else (budget, Tera cost, forced
switches) is ``SearchBot``'s."""

from __future__ import annotations

from typing import Dict

import numpy as np

from agents.arceus.nash import solve_game
from agents.v1_search.agent import SearchBot
from pkmn_engine.action import Action


class SearchBotNash(SearchBot):
    def __init__(self, name: str = "SearchBot-v1-nash"):
        super().__init__(name=name)

    def _values(self, actions, replies, totals, counts) -> Dict[Action, float]:  # type: ignore[no-untyped-def]
        rows = [i for i in range(len(actions)) if all((i, j) in counts for j in range(len(replies)))]
        if not rows:
            return {}
        a = np.array([[totals[i, j] / counts[i, j] for j in range(len(replies))] for i in rows])
        ours, _ = solve_game(a.tolist())
        theirs, _ = solve_game((-a.T).tolist())  # the column player minimises our payoff
        expected = a @ np.asarray(theirs)
        return {actions[i]: float(expected[k]) + 1e-6 * ours[k] for k, i in enumerate(rows)}
