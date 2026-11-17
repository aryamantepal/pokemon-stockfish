"""PokeChampExpectimax: PokeChamp with expectimax in place of minimax (see ``search.py``).

Same prompts, parsers, fallbacks, forced-switch path and LLM calls per decision as PokeChamp.
Run it with ``python -m arena.remote --agent agents/pokechamp_expectimax/agent.py --username PokeChampExpectimax``.
"""

from __future__ import annotations

from typing import Optional

from agents.pokechamp.agent import DEPTH, PokeChampAgent
from agents.pokechamp.search import llm_roles
from agents.pokechamp_expectimax.search import expectimax
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class PokeChampExpectimax(PokeChampAgent):
    def __init__(self, name: str = "PokeChampExpectimax", llm: Optional[LLMClient] = None):
        super().__init__(name=name, llm=llm)

    def _search(self, state: BattleState) -> Action:
        return expectimax(state, DEPTH, llm_roles(self.llm), self.engine)
