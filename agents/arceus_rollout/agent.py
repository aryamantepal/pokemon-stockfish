"""ArceusRollout: Arceus with a Monte Carlo value at the depth-2 leaves (#140).

Arceus scores each leaf of its second turn with ``SearchBot.evaluate_state``. This agent plays ``H`` more turns from a
leaf on Showdown's simulator, ``N`` playouts, with ``HeuristicBot``'s move choice for both sides, and scores where each
playout ends: a won or lost battle is worth ``+-WIN_VALUE``, any other position gets the static evaluation. A leaf is
worth ``(1 - BLEND)`` of its static score plus ``BLEND`` of the playouts' mean. No training and no model: the search is
Arceus's, only the leaf scoring changes.

A decision has about 450 second-turn leaves, and each playout turn costs a simulator battle, so rolling all of them
out is too slow. A second-turn position's value is its best action's worst reply, so only the leaves of the pairs
that value rests on are rolled out (``ArceusRollout.refiner``): the ``ROWS`` best actions, each with its ``REPLIES``
lowest-scoring replies. It hooks ``Roles.refine``, which is unset, and does nothing, in every other agent. The first
turn's leaves, which only rank the actions before the pruning, keep the static score.

The playouts of one batch go to the engine together, one request per turn played, so the cost is about ``H``
requests per batch, not one per playout. They run on their own engine (``ROLLOUT_SIM_WORKERS`` Node processes): the
search holds the main engine's pipes while it reads a request's rounds, so a playout on the same engine would wait
for them forever.

``ARCEUS_ROLLOUT_H``, ``_N``, ``_BLEND``, ``_ROWS`` and ``_REPLIES`` set the constants above for offline experiments.
With ``ARCEUS_ROLLOUT_H=0`` or ``ARCEUS_ROLLOUT_BLEND=0`` the search is Arceus's.
"""

from __future__ import annotations

import os
from typing import Callable, List, Optional, Tuple

from agents.arceus.agent import Arceus
from agents.pokechamp.search import Budget, Engine, Position, heuristic_roles, minimax
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available
from pkmn_engine.state import BattleState

H = 4
N = 2
BLEND = 0.75
ROWS = 2  # actions per second-turn position whose leaves are rolled out
REPLIES = 3  # replies per such action
ROLLOUT_SIM_WORKERS = 2
WIN_VALUE = 8.0  # a decided battle, on the scale of SearchBot.evaluate_state (a spare Pokémon is worth about 1.5)

Policy = Callable[[BattleState], Action]
Leaf = Tuple[int, int, Position, float]  # (ours, theirs, the position, its static score)


def _env(name: str, default: float) -> float:
    return float(os.environ.get(name, "").strip() or default)


def _has_mon(state: BattleState) -> bool:
    return any(not m.is_fainted for m in state.team)


class Playouts:
    """Plays ``h`` turns from each position with ``policy`` choosing for both sides and returns the mean end score."""

    def __init__(self, engine: Engine, bot: SearchBot, policy: Optional[Policy] = None, win_value: float = WIN_VALUE):
        self.engine = engine
        self.bot = bot
        self.policy = policy or HeuristicBot().choose_action
        self.win_value = win_value

    def values(self, positions: List[Position], h: int, n: int) -> List[float]:
        totals = [0.0] * len(positions)
        live = [(i, s1, s2) for i, (s1, s2) in enumerate(positions) for _ in range(n)]
        for _ in range(h):
            playable = []
            for i, s1, s2 in live:
                if _has_mon(s1) and _has_mon(s2):
                    playable.append((i, s1, s2))
                else:
                    totals[i] += self.bot.evaluate_state(s1, s2)
            live = []
            for (i, _, _), result in zip(playable, self._step([(s1, s2) for _, s1, s2 in playable])):
                if result.winner:
                    totals[i] += {"p1": self.win_value, "p2": -self.win_value}.get(result.winner, 0.0)
                else:
                    live.append((i, result.state1, result.state2))
        for i, s1, s2 in live:
            totals[i] += self.bot.evaluate_state(s1, s2)
        return [t / n for t in totals]

    def _step(self, positions: List[Position]) -> List[StepResult]:
        if not positions:
            return []
        choices = [(self.policy(s1), self.policy(s2)) for s1, s2 in positions]
        step_rounds = getattr(self.engine, "step_rounds", None)
        if step_rounds is not None:
            jobs = [(s1, s2, [pair], 1) for (s1, s2), pair in zip(positions, choices)]
            return [r for rnd in step_rounds(jobs) for r in rnd]
        return [self.engine.step(s1, s2, a1, a2) for (s1, s2), (a1, a2) in zip(positions, choices)]


class ArceusRollout(Arceus):
    def __init__(self, name: str = "ArceusRollout"):
        super().__init__(name=name)
        self.rollout_h = int(_env("ARCEUS_ROLLOUT_H", H))
        self.rollout_n = int(_env("ARCEUS_ROLLOUT_N", N))
        self.rollout_blend = _env("ARCEUS_ROLLOUT_BLEND", BLEND)
        self.rollout_rows = int(_env("ARCEUS_ROLLOUT_ROWS", ROWS))
        self.rollout_replies = int(_env("ARCEUS_ROLLOUT_REPLIES", REPLIES))
        self._rollout_engine: Optional[ShowdownSimEngine] = None

    def _search(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        if self.rollout_h > 0 and self.rollout_blend > 0:
            roles.refine = self.refiner(engine)
        return minimax(state, self.depth, roles, engine, reduce=self.reduce,
                       samples=self.samples, top_k=self.top_k, samples2=self.samples2,
                       top_k_replies=self.top_k_replies)

    def playout_engine(self, engine: Engine) -> Engine:
        """The engine the playouts run on: a second simulator beside the search's, or the fast sim when the search is on it."""
        if isinstance(engine, DeterministicEngine) or not showdown_available():
            return engine
        if self._rollout_engine is None:
            self._rollout_engine = ShowdownSimEngine(seed=43, workers=ROLLOUT_SIM_WORKERS)
        return self._rollout_engine

    def refiner(self, engine: Engine) -> Callable[[List[List[float]], List[Leaf], int], None]:
        """``Roles.refine``: for a second-turn position, plays out the leaves of the pairs its value rests on.

        The position's value is the best action's worst reply. So the rows are ranked by that value, and the ``ROWS``
        best actions each have their ``REPLIES`` lowest-scoring replies rolled out. A pair's total moves by ``BLEND``
        times the playouts' mean less the leaf's static score, summed over the pair's sims. The other pairs keep the
        static score."""
        playouts = Playouts(self.playout_engine(engine), SearchBot(engine=engine, monotone_eval=self.monotone_eval))
        w = self.rollout_blend

        def refine(totals: List[List[float]], leaves: List[Leaf], n: int) -> None:
            rows = sorted(range(len(totals)), key=lambda i: -self.reduce([t / n for t in totals[i]]))[:self.rollout_rows]
            pairs = {(i, j) for i in rows for j in sorted(range(len(totals[i])), key=lambda j: totals[i][j])[:self.rollout_replies]}
            chosen = [leaf for leaf in leaves if leaf[:2] in pairs]
            if not chosen:
                return
            for (i, j, _, static), rolled in zip(chosen, playouts.values([leaf[2] for leaf in chosen], self.rollout_h, self.rollout_n)):
                totals[i][j] += w * (rolled - static)

        return refine
