"""LLM-guided Monte Carlo tree search for one Pokémon decision.

PokeChamp's minimax sweeps every (our action, their reply) pair to a fixed depth. This search
spends a time and iteration budget instead, on the pairs that matter.

Design (a first variant to measure, not a research system):

* Root only. Both sides pick at once, so the root is a matrix game. Each side keeps its own
  visit counts and mean values and picks independently ("decoupled" UCT), by PUCT:
  ``Q + C * prior * sqrt(N) / (1 + n)``. The opponent maximises ``-Q``.
* Priors come from the LLM's ranked shortlists: ``candidate_actions`` for us and
  ``opponent_actions`` for them. Rank ``r`` (0 first) gets weight ``1 / (r + 1)``, normalised.
  That is 2 LLM calls.
* An iteration steps the engine once on the chosen pair, then plays ``PLAYOUT_TURNS`` more turns
  with HeuristicBot on both sides (free), and scores the final position with
  ``SearchBot.evaluate_state`` squashed into (-1, 1). A battle that ends scores +1 or -1,
  a little more extreme the sooner it ends.
* After the loop, the ``LEAF_TOP_ACTIONS`` most visited actions are each paired with the
  ``LEAF_TOP_REPLIES`` most visited replies, and the LLM scores the position one turn after each
  pair (one batched ``evaluate_leaves``, at most ``LLM_LEAF_SCORES`` calls). Our final value for an
  action is ``(1 - LLM_WEIGHT) * Q + LLM_WEIGHT * llm`` with the LLM part averaged over the replies,
  weighted by visits. Pairs that end the battle skip the LLM.
* The LLM is never called inside the loop. Calls per decision: at most ``LLM_CALL_BUDGET``.
* Stops at ``MAX_ITERATIONS`` or ``TIME_LIMIT`` seconds, whichever comes first.
* Our randomness (tie breaks) comes from ``random.Random(seed)``; the engine brings its own.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from agents.pokechamp.search import (
    Engine,
    candidate_actions,
    evaluate_leaves,
    opponent_actions,
    opponent_view,
)
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

LLM_CALL_BUDGET = 30  # hard cap on LLM calls per decision (2 for priors, the rest leaf scores)
LLM_LEAF_SCORES = 8  # at most this many leaf scores; also capped by LLM_CALL_BUDGET - 2
LEAF_TOP_ACTIONS = 4
LEAF_TOP_REPLIES = 2
LLM_WEIGHT = 0.5  # share of the LLM leaf score in our final value for an action

MAX_ITERATIONS = 400
TIME_LIMIT = 20.0  # seconds of search, not counting the LLM calls
PLAYOUT_TURNS = 3  # turns played by HeuristicBot after the first step
C_PUCT = 1.5
SCORE_SCALE = 2.0  # evaluate_state is in "Pokémon"; tanh(score / SCORE_SCALE) maps it to (-1, 1)
SEED = 0


@dataclass
class Side:
    """One player's statistics at the root."""

    actions: List[Action]
    priors: List[float]
    visits: List[int] = field(init=False)
    total: List[float] = field(init=False)  # sum of values from this side's point of view

    def __post_init__(self) -> None:
        self.visits = [0] * len(self.actions)
        self.total = [0.0] * len(self.actions)

    def mean(self, i: int) -> float:
        return self.total[i] / self.visits[i] if self.visits[i] else 0.0

    def select(self, rng: random.Random) -> int:
        root_n = math.sqrt(sum(self.visits) + 1)
        scores = [
            self.mean(i) + C_PUCT * self.priors[i] * root_n / (1 + self.visits[i])
            for i in range(len(self.actions))
        ]
        best = max(scores)
        return rng.choice([i for i, s in enumerate(scores) if s == best])

    def update(self, i: int, value: float) -> None:
        self.visits[i] += 1
        self.total[i] += value


def rank_priors(n: int) -> List[float]:
    weights = [1.0 / (rank + 1) for rank in range(n)]
    total = sum(weights)
    return [w / total for w in weights]


def squash(score: float) -> float:
    return math.tanh(score / SCORE_SCALE)


def _terminal(winner: str, turns_left: int) -> float:
    bonus = 0.01 * turns_left
    return {"p1": 1.0 + bonus, "p2": -1.0 - bonus}.get(winner, 0.0)


def _playout(engine: Engine, state: BattleState, opp_state: BattleState, bot: HeuristicBot, evaluator: SearchBot) -> float:
    """Play HeuristicBot against HeuristicBot, then score the position from our side."""
    for turn in range(PLAYOUT_TURNS):
        result = engine.step(state, opp_state, bot.choose_action(state), bot.choose_action(opp_state))
        if result.winner:
            return _terminal(result.winner, PLAYOUT_TURNS - turn)
        state, opp_state = result.state1, result.state2
    return squash(evaluator.evaluate_state(state, opp_state))


def mcts(
    llm: LLMClient,
    state: BattleState,
    engine: Engine,
    *,
    seed: int = SEED,
    max_iterations: int = MAX_ITERATIONS,
    time_limit: float = TIME_LIMIT,
    clock=time.monotonic,
) -> Action:
    """Pick our action for ``state``. Raises ``LLMError`` like the other PokeChamp roles."""
    rng = random.Random(seed)
    opp_state = opponent_view(state, engine)
    ours_list = candidate_actions(llm, state)
    theirs_list = opponent_actions(llm, opp_state)
    us = Side(ours_list, rank_priors(len(ours_list)))
    them = Side(theirs_list, rank_priors(len(theirs_list)))
    bot, evaluator = HeuristicBot(), SearchBot(engine=engine)
    pair_visits: Dict[Tuple[int, int], int] = {}

    deadline = clock() + time_limit
    for _ in range(max_iterations):
        if clock() >= deadline:
            break
        i, j = us.select(rng), them.select(rng)
        result = engine.step(state, opp_state, ours_list[i], theirs_list[j])
        if result.winner:
            value = _terminal(result.winner, PLAYOUT_TURNS + 1)
        else:
            value = _playout(engine, result.state1, result.state2, bot, evaluator)
        us.update(i, value)
        them.update(j, -value)
        pair_visits[(i, j)] = pair_visits.get((i, j), 0) + 1

    values = _final_values(llm, engine, state, opp_state, us, them, pair_visits)
    best = max(values)
    return ours_list[rng.choice([k for k, v in enumerate(values) if v == best])]


def _final_values(llm, engine, state, opp_state, us: Side, them: Side, pair_visits) -> List[float]:
    """Our MCTS value for each action, blended with the LLM's score of the next position for the top few."""
    values = [us.mean(i) if us.visits[i] else -float("inf") for i in range(len(us.actions))]
    top_ours = [i for i in sorted(range(len(us.actions)), key=lambda i: -us.visits[i])[:LEAF_TOP_ACTIONS] if us.visits[i]]
    top_theirs = sorted(range(len(them.actions)), key=lambda j: -them.visits[j])[:LEAF_TOP_REPLIES]
    cap = min(LLM_LEAF_SCORES, LLM_CALL_BUDGET - 2)
    pairs = [(i, j) for i in top_ours for j in top_theirs][:cap]

    leaves: List[BattleState] = []
    leaf_index: Dict[Tuple[int, int], int] = {}
    terminal: Dict[Tuple[int, int], float] = {}
    for i, j in pairs:
        result = engine.step(state, opp_state, us.actions[i], them.actions[j])
        if result.winner:
            terminal[(i, j)] = _terminal(result.winner, 0)
        else:
            leaf_index[(i, j)] = len(leaves)
            leaves.append(result.state1)
    scores = evaluate_leaves(llm, leaves)

    for i in top_ours:
        num = den = 0.0
        for j in top_theirs:
            weight = pair_visits.get((i, j), 0) + 1  # +1 so an unvisited pair still counts a little
            if (i, j) in terminal:
                num += weight * terminal[(i, j)]
            elif (i, j) in leaf_index:
                num += weight * (2 * scores[leaf_index[(i, j)]] - 1)
            else:
                continue
            den += weight
        if den:
            values[i] = (1 - LLM_WEIGHT) * values[i] + LLM_WEIGHT * num / den
    return values
