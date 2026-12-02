"""PokeChamp's minimax with no LLM: SearchBot's code fills all three roles (``search.heuristic_roles``).

Every legal action against every opponent reply, one turn deep, scored by ``SearchBot.evaluate_state``.
It isolates the search from the LLM: if this loses as often as PokeChamp does, the search is the problem.

``POKECHAMP_SAMPLES`` (default 1) is how many sims each (ours, theirs) pair gets, and ``POKECHAMP_LAMBDA``
(default 1.0, pure worst case) weights the worst reply against the mean in ``search.mixed_reduce``.

``POKECHAMP_DEPTH`` (default 1) is how many turns deep. From 2 on, ``POKECHAMP_TOPK`` (default 3) is how many of our
actions get the next turn, ``POKECHAMP_TOPK_REPLIES`` (default: the same) is how many of the opponent's replies to each,
and ``POKECHAMP_SAMPLES2`` (default 2) is the sims per pair at every turn below the root (``search.depth_settings``,
``search.replies_setting``, ``search._deepen``). Depth 3 prunes again inside each kept pair's search. Each turn costs
about ``TOPK * TOPK_REPLIES * SAMPLES2`` times the one before: depth 3 at 2 / 2 / 2 with 8 root samples is 152 rounds of
a turn's pairs, against 24 at depth 2.

``POKECHAMP_BUDGET_MS`` (default 0, no budget) makes depth 2 and deeper an anytime search that fits the CPU League's 500 ms
clock (with ``POKECHAMP_TOPK`` above 0; the unpruned search ignores it). The clock starts when ``choose_action`` is called. Depth 1 always runs first. Then the kept (action, reply)
pairs get their deeper turns, best action first and its worst replies first, until every one is done or the budget
runs out. If it runs out, the depth-1 best action is played, because depth-1 and depth-2 values can't be compared.
Set it a little below the clock (400 for 500 ms) to leave room for Showdown and the websocket.
``POKECHAMP_DECISION_LOG``, when set to a path, gets one JSON line per decision: its time and whether the deeper turns finished.
"""

from __future__ import annotations

import json
import logging
import os
import time

from agents.pokechamp.search import Budget, depth_settings, heuristic_roles, minimax, replies_setting, search_settings
from agents.v1_search.agent import default_engine
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)


class PokeChampNoLLM(BaseAgent):
    def __init__(self, name: str = "PokeChampNoLLM"):
        super().__init__(name=name)
        self.read_settings()
        self._engine = None
        self.fallback = DeterministicEngine(seed=42)
        self.sweep_value = None  # None: SearchBot's default (agents.v1_search.agent.SWEEP_VALUE)
        self.monotone_eval = True  # False: SearchBot's evaluation from before the monotone fix, for A/B runs

    def read_settings(self) -> None:
        """Sets the search's settings from the ``POKECHAMP_*`` environment variables. A subclass can fix them instead."""
        self.samples, self.reduce = search_settings()
        self.depth, self.top_k, self.samples2 = depth_settings()
        self.top_k_replies = replies_setting(self.top_k)
        self.budget_ms = float(os.environ.get("POKECHAMP_BUDGET_MS", "").strip() or 0)
        self.decision_log = os.environ.get("POKECHAMP_DECISION_LOG", "").strip()

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    def choose_action(self, state: BattleState) -> Action:
        started = time.monotonic()
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        try:
            roles, action = self._search(state, self.engine, started)
        except RuntimeError as e:
            # Showdown's simulator rejects a position it can't play, such as the fast sim's made-up species
            # (p1-Cinderace). Decide on the fast sim instead, as SearchBot does.
            if self.engine is self.fallback:
                raise
            logger.warning("%s: lookahead engine failed, using the fast sim: %s", self.name, (str(e).splitlines() or [""])[0])
            roles, action = self._search(state, self.fallback, started)
        log = self.decision_log
        if log:
            done = roles.budget.depth2_completed if roles.budget is not None else None
            with open(log, "a") as f:
                f.write(json.dumps({"ms": round((time.monotonic() - started) * 1000, 1), "depth2_completed": done}) + "\n")
        return action

    def _search(self, state: BattleState, engine, started: float):
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        if self.budget_ms > 0 and self.depth >= 2 and self.top_k > 0:  # only the pruned search checks the budget
            roles.budget = Budget(deadline=started + self.budget_ms / 1000)
        action = minimax(state, self.depth, roles, engine, reduce=self.reduce,
                         samples=self.samples, top_k=self.top_k, samples2=self.samples2,
                         top_k_replies=self.top_k_replies)
        return roles, action
