"""Arceus for the CPU League's 500 ms clock (#145).

The same search as ``agents/arceus`` (PokéChamp's depth-2 minimax with no LLM; see that file for the credit and
licence terms), deepening 2 actions against 2 replies instead of 4 and 3, run as an anytime search inside ``BUDGET_MS``. Depth 1 runs first. The kept pairs then get their
second turn, best action first, until the budget runs out. A decision whose second turn didn't finish plays the
depth-1 best action (``search._pruned_values``). Two Node simulator processes share each simulation call, for the
CPU League's 2 vCPU. Each turn's sample rounds go to them in one request (``ShowdownSimEngine.step_rounds``): the
first turn's 8 rounds, then the rounds of every second-turn search. Each pair plays on a copy of one built battle.
Neither changes a result, only how long it takes (#145).

``BUDGET_MS`` is a hard deadline: the search runs on its own thread, and ``choose_action`` answers by then even when a
simulator call is slow or never returns, with the best it has (depth 2, depth 1, the first turn's sample rounds so far,
or ``HeuristicBot``'s pick; ``PokeChampNoLLM._answer_by_deadline``). When the budget was checked only between
simulator calls, one slow call overran it: decisions took up to 734 ms under the 500 ms clock, and three late ones in
a row forfeit a battle.

``ARCEUS_DECISION_LOG`` (a file path) logs each decision's time, whether depth 2 finished, and which of those answers
it played. It only logs.
"""

from __future__ import annotations

import os

from agents.arceus.agent import Arceus

# Arceus's setting before it was widened to 4 and 3 (results/wide-1000/). The wider search takes about twice as long and
# hasn't been measured inside BUDGET_MS.
TOP_K = 2
TOP_K_REPLIES = 2
BUDGET_MS = 400.0  # leaves 100 ms of the 500 ms clock for the harness and the websocket


class ArceusCPU(Arceus):
    def __init__(self, name: str = "ArceusCPU"):
        super().__init__(name=name)

    def read_settings(self) -> None:
        super().read_settings()
        self.top_k, self.top_k_replies = TOP_K, TOP_K_REPLIES
        self.budget_ms = BUDGET_MS
        self.decision_log = os.environ.get("ARCEUS_DECISION_LOG", "").strip()

    def _log_cut_short(self, answer: str) -> None:
        """Quiet: at 400 ms this is routine, and ``ARCEUS_DECISION_LOG`` records it."""
