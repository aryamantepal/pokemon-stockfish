"""Gemini Decision 1 and 2 as a battle agent (#225): Jev's agent on another provider. ``DECISION_MODEL_GEMINI``
picks the model."""

from typing import Optional

from agents.decision.base import DecisionAgent
from arena.decisions import DecisionClient


class GeminiDecisionAgent(DecisionAgent):
    provider = "gemini"
    model = "gemini-decision-2"

    def __init__(self, name: str = "GeminiDecision", client: Optional[DecisionClient] = None, variant: Optional[str] = None):
        super().__init__(name, client, variant)
