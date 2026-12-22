"""Arceus: PokeChamp's minimax search with no LLM, at a fixed setting. The hosted Arena's strongest bot.

This reproduces the search in PokéChamp (Karten, Nguyen & Jin, ICML 2025, arXiv:2503.04094; code at
github.com/sethkarten/pokechamp, (c) 2025 Seth Karten, MIT licence plus an attribution term and a ban on
use in Japan). No PokéChamp code is copied here; the search is rebuilt on our engine. PokéChamp's LLM plays three roles: it proposes
our candidate actions, predicts the opponent's replies, and scores the leaf positions. Here ``SearchBot``'s code plays
all three (``agents.pokechamp.search.heuristic_roles``), so Arceus makes no model or network calls.

The search is ``agents.pokechamp_nollm.agent.PokeChampNoLLM`` with these settings:

* depth 2: this turn, then the next turn for the pairs that look best;
* the 4 best actions after this turn, each against its 3 worst opponent replies (``top_k`` and ``top_k_replies``);
* 8 sims per (action, reply) pair on this turn and 2 per pair on the next (``samples`` and ``samples2``);
* ``lambda`` 1.0, so an action is worth its worst reply.

The settings are fixed here. Unlike ``PokeChampNoLLM``, Arceus ignores the ``POKECHAMP_*`` environment variables, so a
variable left in a server's environment cannot change the hosted bot.

By default a decision has no time limit, which is how the figures below were measured. ``ARCEUS_BUDGET_MS`` sets one:
at that many milliseconds Arceus plays the best answer it has (``PokeChampNoLLM._answer_by_deadline``) and logs a
warning. The hosted copy sets it (``deploy/arena-bot@.service``), since its slowest moves came close to its 10 s clock.

Measured against Mewtwo (``v1-search``) in ``gen9randombattle`` on the local runner, this setting won 542 of 1,000
battles (54.2%, 95% Wilson interval 51.1% to 57.3%). The narrower setting Arceus had before, 2 actions and 2 replies,
won 494 on the same seeds: a paired gap of +4.8 points, McNemar p = 0.020 (``results/wide-1000/``). A decision took
670 ms on average and 3.1 s at most on a 10-core Mac with two simulator processes, against 316 ms and 2.7 s for the
narrow setting. That is over the CPU League's 500 ms clock, so the hosted Arceus has its own longer clock
(``arena.bots.DECISION_TIMEOUTS``), and ``ArceusCPU`` keeps the narrow setting.
"""

from __future__ import annotations

import logging
import os
from typing import Tuple

from agents.pokechamp.search import Budget, mixed_reduce
from agents.pokechamp_nollm.agent import PokeChampNoLLM
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

DEPTH = 2
TOP_K = 4
TOP_K_REPLIES = 3
SAMPLES = 8
SAMPLES2 = 2
LAMBDA = 1.0
# Node processes sharing each simulation call: the CPU League's 2 vCPU (#145). The count changes only speed, never
# a decision (tests/test_showdown_sim.py), so ARCEUS_SIM_WORKERS may set it; the hosted Arena sets 1 to save memory.
SIM_WORKERS = 2
# Weight the opponent's sampled sets by who moved first in earlier turns (#140, pkmn_engine/speed_evidence.py).
# Off: 154/300 against 156/300 without it (results/speed-beliefs-ab-2026-12-05/), so the hosted bots stay as they were.
SPEED_BELIEFS = False


class Arceus(PokeChampNoLLM):
    def __init__(self, name: str = "Arceus"):
        super().__init__(name=name)

    def read_settings(self) -> None:
        self.samples, self.reduce = SAMPLES, mixed_reduce(LAMBDA)
        self.depth, self.top_k, self.samples2 = DEPTH, TOP_K, SAMPLES2
        self.top_k_replies = TOP_K_REPLIES
        self.budget_ms = float(os.environ.get("ARCEUS_BUDGET_MS", "").strip() or 0)
        self.speed_beliefs = SPEED_BELIEFS
        self.decision_log = ""

    def _answer_by_deadline(self, state: BattleState, budget: Budget) -> Tuple[Action, str]:
        action, answer = super()._answer_by_deadline(state, budget)
        if answer != f"depth{self.depth}":
            self._log_cut_short(answer)
        return action, answer

    def _log_cut_short(self, answer: str) -> None:
        logger.warning("%s: search cut short at %.0f ms, played its %s answer", self.name, self.budget_ms, answer)

    @property
    def engine(self):
        if self._engine is None:
            workers = int(os.environ.get("ARCEUS_SIM_WORKERS", "").strip() or SIM_WORKERS)
            self._engine = (ShowdownSimEngine(seed=42, workers=workers) if showdown_available()
                            else DeterministicEngine(seed=42))
        return self._engine
