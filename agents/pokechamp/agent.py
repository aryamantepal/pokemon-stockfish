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

from agents.pokechamp.search import (DecisionTrace, candidate_actions, describe_action, llm_roles, minimax, opponent_view,
                                     search_settings)
from agents.v1_search.agent import SearchBot, default_engine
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
        # Sims per (ours, theirs) pair and the worst-case/mean mix; the defaults are the paper's 1 and pure min
        self.samples, self.reduce = search_settings()

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    def reset(self, battle_id: str) -> None:
        super().reset(battle_id)
        # TODO: per-battle opponent model (revealed moves/items, usage-stat priors)

    def decide(self, state: BattleState) -> Action:
        trace = self.llm.decision_trace = DecisionTrace()
        action = self._decide(state)
        self._log_decision(state, action, trace)
        return action

    def _decide(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if len(legal) == 1:
            return legal[0]
        if all(action.is_switch for action in legal):
            # A forced switch, such as after a faint: one propose call, not a full search (8-14 calls).
            return candidate_actions(self.llm, state)[0]
        return self._search(state)

    def _log_decision(self, state: BattleState, action: Action, trace: DecisionTrace) -> None:
        """Writes a ``decision`` line to the battle's LLM log: the turn, our pick, the candidates with the
        search's value for each (None where the search gives none), the replies considered, whether it was
        a forced switch, and SearchBot's evaluation components for the position (for ``scripts/fit_evaluation.py``)."""
        legal = state.get_legal_actions()
        data = trace.to_log()
        if not data["candidates"]:  # a single legal action: no search ran
            data["candidates"] = [{"action": describe_action(a), "value": None} for a in legal]
        try:
            components = SearchBot().evaluation_components(state, opponent_view(state)) if state.active_pokemon else None
        except Exception:  # a log field must never cost a move
            components = None
        self.llm.log_event("decision", {
            "turn": state.turn_number,
            "chosen": describe_action(action),
            "forced_switch": bool(legal) and all(a.is_switch for a in legal),
            **data,
            "eval_components": components,
        }, battle_id=state.battle_id)

    def _search(self, state: BattleState) -> Action:
        """The search a full decision runs; subclasses swap it."""
        return minimax(state, DEPTH, llm_roles(self.llm), self.engine, reduce=self.reduce, samples=self.samples)
