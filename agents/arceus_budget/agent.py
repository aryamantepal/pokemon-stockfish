"""Arceus with a larger search budget, for the search-budget test (#198). Local runs only.

Same as ``Arceus`` except for the counts below, read from the environment so one file serves every arm:
``ARCEUS_SAMPLES`` (sims per pair on this turn), ``ARCEUS_SAMPLES2`` (sims per pair on the next turn),
``ARCEUS_TOP_K`` (our actions deepened) and ``ARCEUS_TOP_K_REPLIES`` (replies to each). Unset means Arceus's value.
"""

from __future__ import annotations

import os

from agents.arceus import agent as base
from agents.arceus.agent import Arceus


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, "").strip() or default)


class ArceusBudget(Arceus):
    def __init__(self, name: str = "ArceusBudget"):
        super().__init__(name=name)

    def read_settings(self) -> None:
        super().read_settings()
        self.samples = _int("ARCEUS_SAMPLES", base.SAMPLES)
        self.samples2 = _int("ARCEUS_SAMPLES2", base.SAMPLES2)
        self.top_k = _int("ARCEUS_TOP_K", base.TOP_K)
        self.top_k_replies = _int("ARCEUS_TOP_K_REPLIES", base.TOP_K_REPLIES)
