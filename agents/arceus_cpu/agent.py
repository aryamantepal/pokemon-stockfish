"""Arceus for the CPU League's 500 ms clock (#145).

The same search as ``agents/arceus`` (PokéChamp's depth-2 minimax with no LLM; see that file for the credit and
licence terms), run as an anytime search inside ``BUDGET_MS``. Depth 1 runs first. The kept pairs then get their
second turn, best action first, until the budget runs out. A decision whose second turn didn't finish plays the
depth-1 best action (``search._pruned_values``). Two Node simulator processes share each simulation call, for the
CPU League's 2 vCPU.

``ARCEUS_DECISION_LOG`` (a file path) logs each decision's time and whether depth 2 finished. It only logs.
"""

from __future__ import annotations

import os

from agents.arceus.agent import Arceus

BUDGET_MS = 400.0  # leaves 100 ms of the 500 ms clock for the harness and the websocket


class ArceusCPU(Arceus):
    def __init__(self, name: str = "ArceusCPU"):
        super().__init__(name=name)

    def read_settings(self) -> None:
        super().read_settings()
        self.budget_ms = BUDGET_MS
        self.decision_log = os.environ.get("ARCEUS_DECISION_LOG", "").strip()
