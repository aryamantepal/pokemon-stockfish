"""PokeChampDeep: PokeChamp with a depth-2 search that fits the clock (``search.py``).

Plain depth 2 makes about 341 sequential LLM calls a decision. This one prunes, caches and
parallelises to at most ``worst_case_calls()`` (42), well under ``MAX_CALLS`` (60).
Run it with ``python -m arena.remote --agent agents/pokechamp_deep/agent.py --username PokeChampDeep``.
"""

from __future__ import annotations

from typing import Optional

from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.search import llm_roles
from agents.pokechamp_deep.search import CachingLLM, minimax_deep
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class PokeChampDeep(PokeChampAgent):
    def __init__(self, name: str = "PokeChampDeep", llm: Optional[LLMClient] = None):
        super().__init__(name=name, llm=llm)

    def _search(self, state: BattleState) -> Action:
        return minimax_deep(state, llm_roles(CachingLLM(self.llm)), self.engine)
