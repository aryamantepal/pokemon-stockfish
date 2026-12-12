"""Arceus with value net v0 as its leaf score (#198, step 3). An experiment, not a hosted bot.

The same search as ``agents/arceus`` (PokéChamp's depth-2 minimax with no LLM; see that file for the credit and licence
terms) at the same fixed setting, with one change: a leaf is scored by value net v0 (``agents/tinypolicy/value_leaf.py``)
in place of ``SearchBot.evaluate_state``. Proposals and replies are unchanged. The net's P(win) is put in the leaf
score's units, so a simulated battle end (+-1000) weighs the same against the leaves as in Arceus.

``ARCEUS_VALUE_NET`` must name the checkpoint: ``value_net.pt`` from the value net v0 job
(``/checkpoints/value-net-v0/20261211T060558Z/`` on the ``stockfish-data`` volume; the results in
``results/value-net-v0-2026-12-11/``). There is no default, so the agent never plays without the net it claims to use.
"""

from __future__ import annotations

import os
from typing import Optional

from agents.arceus.agent import Arceus
from agents.pokechamp.search import Budget, Engine, heuristic_roles, minimax
from agents.tinypolicy.value_leaf import ValueLeaf
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


class ArceusValue(Arceus):
    def __init__(self, name: str = "ArceusValue"):
        super().__init__(name=name)
        path = os.environ.get("ARCEUS_VALUE_NET", "").strip()
        if not path:
            raise RuntimeError("set ARCEUS_VALUE_NET to value net v0's value_net.pt")
        self.leaf = ValueLeaf(path)

    def _search(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.evaluate = self.leaf.score
        roles.evaluate_many = self.leaf.scores
        roles.budget = budget
        return minimax(state, self.depth, roles, engine, reduce=self.reduce, samples=self.samples, top_k=self.top_k,
                       samples2=self.samples2, top_k_replies=self.top_k_replies)
