"""Leaf scores that blend Mewtwo's hand-written evaluation with the LLM's.

PokeChamp's first benchmarks lost to Mewtwo (SearchBot) because the LLM alone scores positions
badly: most of its scores sat between 0.7 and 0.99, so the search could barely rank outcomes.
Mewtwo scores the same kind of position with a formula (material, HP, status, boosts, hazards,
the KO race) that it has been tuned against. Here each leaf gets both:

    leaf = FORMULA_WEIGHT * formula + (1 - FORMULA_WEIGHT) * llm

``formula`` is ``SearchBot.evaluate_state`` (measured in Pokémon, roughly -6 to 6) squashed into
0..1 with ``(tanh(score / SCORE_SCALE) + 1) / 2``, the same scale as the LLM's win probability.
The formula costs nothing; the LLM calls per decision are the same as PokeChamp's.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import List

from agents.pokechamp.search import Engine, Position, Roles, evaluate_leaves, llm_roles
from agents.v1_search.agent import SearchBot
from arena.llm import LLMClient
from pkmn_engine.state import BattleState

FORMULA_WEIGHT = 0.6  # the formula leads; the LLM adjusts it with what a formula misses
SCORE_SCALE = 2.0  # evaluate_state units (Pokémon) per tanh unit, as in PokeChampMCTS


def formula_score(bot: SearchBot, state: BattleState, opp_state: BattleState) -> float:
    """Mewtwo's evaluation of the position, from our side, mapped to 0..1 (0.5 is even)."""
    return (math.tanh(bot.evaluate_state(state, opp_state) / SCORE_SCALE) + 1) / 2


def blend(formula: float, llm: float) -> float:
    return FORMULA_WEIGHT * formula + (1 - FORMULA_WEIGHT) * llm


def hybrid_roles(llm: LLMClient, engine: Engine) -> Roles:
    """PokeChamp's LLM roles, with every leaf scored by ``blend``. Leaf LLM calls still go out in parallel."""
    bot = SearchBot(engine=engine)
    base = llm_roles(llm)

    def evaluate(state: BattleState, opp_state: BattleState) -> float:
        return blend(formula_score(bot, state, opp_state), base.evaluate(state, opp_state))

    def evaluate_many(positions: List[Position]) -> List[float]:
        llm_scores = evaluate_leaves(llm, [state for state, _ in positions])
        return [blend(formula_score(bot, s, o), score) for (s, o), score in zip(positions, llm_scores)]

    return replace(base, evaluate=evaluate, evaluate_many=evaluate_many)
