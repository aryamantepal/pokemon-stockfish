"""PokeChamp's minimax with no LLM: SearchBot's code fills all three roles (``search.heuristic_roles``).

Every legal action against every opponent reply, one turn deep, scored by ``SearchBot.evaluate_state``.
It isolates the search from the LLM: if this loses as often as PokeChamp does, the search is the problem.

``POKECHAMP_SAMPLES`` (default 1) is how many sims each (ours, theirs) pair gets, and ``POKECHAMP_LAMBDA``
(default 1.0, pure worst case) weights the worst reply against the mean in ``search.mixed_reduce``.
"""

from __future__ import annotations

from agents.pokechamp.search import heuristic_roles, minimax, search_settings
from agents.v1_search.agent import default_engine
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState


class PokeChampNoLLM(BaseAgent):
    def __init__(self, name: str = "PokeChampNoLLM"):
        super().__init__(name=name)
        self.samples, self.reduce = search_settings()
        self._engine = None

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    def choose_action(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        return minimax(state, 1, heuristic_roles(self.engine), self.engine, reduce=self.reduce, samples=self.samples)
