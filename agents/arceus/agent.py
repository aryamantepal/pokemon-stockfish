"""Arceus: PokeChamp's minimax search with no LLM, at a fixed setting. The hosted Arena's strongest bot.

This reproduces the search in PokéChamp (Karten, Nguyen & Jin, ICML 2025, arXiv:2503.04094; code at
github.com/sethkarten/pokechamp, (c) 2025 Seth Karten, MIT licence plus an attribution term and a ban on
use in Japan). No PokéChamp code is copied here; the search is rebuilt on our engine. PokéChamp's LLM plays three roles: it proposes
our candidate actions, predicts the opponent's replies, and scores the leaf positions. Here ``SearchBot``'s code plays
all three (``agents.pokechamp.search.heuristic_roles``), so Arceus makes no model or network calls.

The search is ``agents.pokechamp_nollm.agent.PokeChampNoLLM`` with these settings:

* depth 2: this turn, then the next turn for the pairs that look best;
* the 2 best actions after this turn, each against its 2 worst opponent replies (``top_k`` and ``top_k_replies``);
* 8 sims per (action, reply) pair on this turn and 2 per pair on the next (``samples`` and ``samples2``);
* ``lambda`` 1.0, so an action is worth its worst reply.

The settings are fixed here. Unlike ``PokeChampNoLLM``, Arceus ignores the ``POKECHAMP_*`` environment variables, so a
variable left in a server's environment cannot change the hosted bot. It runs no time budget either.

Measured against Mewtwo (``v1-search``) in ``gen9randombattle`` on a local Showdown server with a 60 s clock, this
setting won 712 of 1,310 battles (54%, 95% Wilson interval 52% to 57%), but those runs predate the Mewtwo timing fix
(#196), which had pushed Mewtwo onto its fast-sim fallback. After the fix it won 254 of 500 (50.8%, 46.4% to 55.2%):
not stronger than Mewtwo (``results/fallback-audit-2026-12-10/``, #200). A decision took about 0.8 s on average and
2.9 s at most in any of those runs on a 10-core Mac (``results/pokechamp-depth-k-2026-11-25/`` and ``results/pokechamp-depth2-2026-11-21/``).
That is far over the CPU League's 500 ms clock, so the hosted Arceus has its own longer clock (``arena.bots.DECISION_TIMEOUTS``).
"""

from __future__ import annotations

import os

from agents.pokechamp.search import mixed_reduce
from agents.pokechamp_nollm.agent import PokeChampNoLLM
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available

DEPTH = 2
TOP_K = 2
TOP_K_REPLIES = 2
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
        self.budget_ms = 0.0
        self.speed_beliefs = SPEED_BELIEFS
        self.decision_log = ""

    @property
    def engine(self):
        if self._engine is None:
            workers = int(os.environ.get("ARCEUS_SIM_WORKERS", "").strip() or SIM_WORKERS)
            self._engine = (ShowdownSimEngine(seed=42, workers=workers) if showdown_available()
                            else DeterministicEngine(seed=42))
        return self._engine
