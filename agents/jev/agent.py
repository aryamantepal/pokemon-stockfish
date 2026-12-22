"""Jev, TypeSafe AI's decision model, as a battle agent (#224). See ``agents/decision/base.py``."""

from typing import Optional

from agents.decision.base import DecisionAgent
from arena.decisions import DecisionClient


class JevAgent(DecisionAgent):
    provider = "typesafe"
    model = "jev-1.16.0"  # pinned: the jev-latest alias moves

    def __init__(self, name: str = "Jev", client: Optional[DecisionClient] = None, variant: Optional[str] = None):
        super().__init__(name, client, variant)
