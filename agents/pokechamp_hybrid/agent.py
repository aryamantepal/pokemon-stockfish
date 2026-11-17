"""PokeChampHybrid: PokeChamp whose leaf scores blend Mewtwo's evaluation with the LLM's (see ``search.py``).

Same prompts, parsers, fallbacks, forced-switch path and LLM calls per decision as PokeChamp.
Run it with ``python -m arena.remote --agent agents/pokechamp_hybrid/agent.py --username PokeChampHybrid``.
"""

from __future__ import annotations

from typing import Optional

from agents.pokechamp.agent import DEPTH, PokeChampAgent
from agents.pokechamp.search import minimax
from agents.pokechamp_hybrid.search import hybrid_roles
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class PokeChampHybrid(PokeChampAgent):
    def __init__(self, name: str = "PokeChampHybrid", llm: Optional[LLMClient] = None):
        super().__init__(name=name, llm=llm)

    def _search(self, state: BattleState) -> Action:
        return minimax(state, DEPTH, hybrid_roles(self.llm, self.engine), self.engine)
