"""PokeChamp: an LLM inside depth-limited minimax (Karten, Nguyen & Jin, ICML 2025, arXiv:2503.04094).

The LLM plays three roles in the search (``search.py``):
  1. proposes candidate actions for us,
  2. predicts the opponent's likely replies,
  3. scores leaf positions.

Run it on the Arena with ``python -m arena.remote --agent agents/pokechamp/agent.py --username PokeChamp``.
``LLMAgent`` plays HeuristicBot whenever ``decide`` raises ``LLMError`` or the daily budget is gone.
"""

from __future__ import annotations

import os
from typing import Optional

from agents.pokechamp.search import candidate_actions, llm_roles, minimax
from agents.v1_search.agent import default_engine
from arena.llm import LLMAgent, LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

# Mistral Small costs about two thirds of deepseek-chat per token (arena.llm.PRICES). Set
# POKECHAMP_PROVIDER and POKECHAMP_MODEL in .env.local to run another model without a code change.
PROVIDER = "mistral"
MODEL = "mistral-small-latest"
DEPTH = 1  # depth 2 is about 341 sequential calls a decision, past the 300 s turn limit


class PokeChampAgent(LLMAgent):
    def __init__(self, name: str = "PokeChamp", llm: Optional[LLMClient] = None):
        if llm is None:
            provider = os.environ.get("POKECHAMP_PROVIDER", "").strip() or PROVIDER
            model = os.environ.get("POKECHAMP_MODEL", "").strip() or MODEL
            llm = LLMClient.from_env(provider, model, agent=name)
        super().__init__(name, llm)
        self._engine = None  # started on first use: Showdown's simulator spawns a Node process

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    def reset(self, battle_id: str) -> None:
        super().reset(battle_id)
        # TODO: per-battle opponent model (revealed moves/items, usage-stat priors)

    def decide(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if len(legal) == 1:
            return legal[0]
        if all(action.is_switch for action in legal):
            # A forced switch, such as after a faint: one propose call, not a full search (8-14 calls).
            return candidate_actions(self.llm, state)[0]
        return self._search(state)

    def _search(self, state: BattleState) -> Action:
        """The search a full decision runs; subclasses swap it."""
        return minimax(state, DEPTH, llm_roles(self.llm), self.engine)
