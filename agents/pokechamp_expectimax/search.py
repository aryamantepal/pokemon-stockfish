"""Expectimax over predicted replies: PokeChamp's search with the opponent's MIN replaced by an average.

Minimax scores each of our actions by the opponent's best reply, which is pessimistic: the opponent
rarely plays the one reply that hurts us most. The predict role lists replies most likely first (the
appended HeuristicBot pick goes last), so that order tells us how much to trust each one.

An action's value over ``n`` replies is

    LAMBDA * min(values) + (1 - LAMBDA) * sum(w[k] * values[k])      with w[k] proportional to 1 / (k + 1)

The weights (1, 1/2, 1/3, ... normalised) fall off slowly: the first guess counts most, but the
third still counts. A small floor of ``min`` stays in, since the LLM's ranking is a guess and a bad
surprise (a KO against us) should not be averaged away. With one reply it is the same as minimax.
Everything else (roles, engine, leaf batching) is ``agents.pokechamp.search``.
"""

from __future__ import annotations

from typing import List

from agents.pokechamp.search import Engine, Roles, minimax
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

LAMBDA = 0.25  # weight on the worst case; 1.0 is plain minimax


def reply_weights(n: int) -> List[float]:
    """Rank weights for ``n`` replies, most likely first: proportional to 1 / (rank + 1), summing to 1."""
    raw = [1.0 / (rank + 1) for rank in range(n)]
    total = sum(raw)
    return [w / total for w in raw]


def blend(values: List[float]) -> float:
    """``LAMBDA`` times the worst case plus the rest times the rank-weighted mean. ``values`` is in reply order."""
    mean = sum(w * v for w, v in zip(reply_weights(len(values)), values))
    return LAMBDA * min(values) + (1 - LAMBDA) * mean


def expectimax(state: BattleState, depth: int, roles: Roles, engine: Engine) -> Action:
    """``minimax`` with ``blend`` over the opponent's replies."""
    return minimax(state, depth, roles, engine, reduce=blend)
