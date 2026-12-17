"""Arceus with its root solved as a simultaneous-move game (#175): ``agents.arceus.nash``.

Everything else is Arceus's setting when this was measured (depth 2, 2 actions, 2 replies, 8 and 2 sims). ``ARCEUS_NASH_MODE`` (``depth1`` or
``depth2``, default ``depth2``) and ``ARCEUS_NASH_PLAY`` (``argmax`` or ``sample``, default ``argmax``) choose the
variant, so A/B runs can load it by path with no arguments."""

from __future__ import annotations

import os

from agents.arceus.agent import Arceus
from agents.arceus.nash import nash_root
from agents.pokechamp.search import Engine, Budget, heuristic_roles
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class ArceusNash(Arceus):
    def __init__(self, name: str = "ArceusNash"):
        super().__init__(name=name)
        self.top_k = self.top_k_replies = 2
        self.mode = os.environ.get("ARCEUS_NASH_MODE", "").strip() or "depth2"
        self.play = os.environ.get("ARCEUS_NASH_PLAY", "").strip() or "argmax"

    def _search(self, state: BattleState, engine: Engine, budget: "Budget | None") -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        return nash_root(state, roles, engine, self.samples, self.top_k, self.top_k_replies, self.samples2,
                         mode=self.mode, play=self.play)
