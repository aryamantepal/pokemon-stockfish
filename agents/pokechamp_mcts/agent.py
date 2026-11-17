"""PokeChampMCTS: PokeChamp with Monte Carlo tree search in place of minimax.

Same LLM prompts, parsers, fallbacks and forced-switch path as ``PokeChampAgent``; only ``_search``
differs. See ``search.py`` for the design and the LLM call budget.
Run it with ``python -m arena.remote --agent agents/pokechamp_mcts/agent.py --username PokeChampMCTS``.
"""

from __future__ import annotations

from typing import Optional

from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp_mcts.search import SEED, mcts
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class PokeChampMCTS(PokeChampAgent):
    def __init__(self, name: str = "PokeChampMCTS", llm: Optional[LLMClient] = None):
        super().__init__(name=name, llm=llm)

    def _search(self, state: BattleState) -> Action:
        return mcts(self.llm, state, self.engine, seed=SEED + state.turn_number)
