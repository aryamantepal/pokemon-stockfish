"""MCTSNoLLM: Monte Carlo tree search with double progressive widening and decoupled UCT, and no LLM.

It fills the same three roles as Arceus (every legal action, every opponent reply, ``SearchBot.evaluate_state``) and
makes no model or network call. See ``search.py`` for the search. Settings come from the environment (``Settings.from_env``);
``MCTS_BUDGET_MS`` (default 8000, sized for Arceus's 10 s clock) is the time one decision may search, counted from the call to
``choose_action``. Use 400 for the CPU League's 500 ms.

A forced switch is SearchBot's: it values each switch-in by its best move next turn, with the hazard cost. Terastallization
is what Arceus does (the legal Tera moves are ordinary actions of the search, with no extra cost).
``MCTS_RESAMPLE`` is ``decision`` (default: the opponent's hidden set is drawn once per decision) or ``iteration`` (a fresh draw each iteration; see ``search.py``).
``MCTS_DECISION_LOG``, when set to a path, gets one JSON line per decision: its time and how many iterations the search ran and how long the slowest one took, and how many distinct replies the root held.
"""

from __future__ import annotations

import gc
import json
import logging
import os
import time
from typing import Optional

from agents.mcts_nollm import search
from agents.v1_search.agent import SearchBot, default_engine, is_default_fast_sim
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

ENGINE_RECYCLE_BATTLES = 150  # a long-running Showdown process gets slower; start a fresh one every so many battles


class MCTSNoLLM(BaseAgent):
    def __init__(self, name: str = "MCTSNoLLM"):
        super().__init__(name=name)
        self.settings = search.Settings.from_env()
        self.decision_log = os.environ.get("MCTS_DECISION_LOG", "").strip()
        self._engine = None
        self.fallback = DeterministicEngine(seed=42)
        self._forced_switch: Optional[SearchBot] = None  # on the same engine
        self._battles = 0
        self._tree = None  # the last decision's search tree, freed at the start of the next one (``_release_tree``)

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    @property
    def forced_switch_bot(self) -> SearchBot:
        bot = self._forced_switch
        if bot is None:
            bot = self._forced_switch = SearchBot(engine=self.engine)
        # Its fallbacks are this agent's: one tally, and the same strict setting
        bot.fallbacks = self.fallbacks
        bot.strict_fallbacks = self.strict_fallbacks
        return bot

    def reset(self, battle_id: str) -> None:
        self._release_tree()
        self._battles += 1
        if self._engine is not None and self._battles % ENGINE_RECYCLE_BATTLES == 0:
            self.close()
            self._engine = self._forced_switch = None
        # Pay for Node's cold start before the first decision, which is on the clock
        self.forced_switch_bot.reset(battle_id)

    def close(self) -> None:
        self._release_tree()
        if hasattr(self._engine, "close"):
            self._engine.close()

    def choose_action(self, state: BattleState) -> Action:
        started = time.monotonic()
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        engine = self.engine
        if is_default_fast_sim(engine):
            self._record_fallback("no_showdown", "Showdown is not installed")
        elif not getattr(engine, "alive", True):
            self._record_fallback("engine_dead", "the lookahead process is not running")
            engine = self.fallback
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            return self.forced_switch_bot.choose_action(state)
        seed = search.SEED + state.turn_number
        # The cyclic collector stays off from here until the tree is freed. A collection over a tree of tens of thousands of
        # states takes seconds on a loaded machine, and it landed inside the search and again right after it, so a 10 s
        # decision took 10.3 s. Freeing the tree takes up to a second too, so it waits for the next decision (``_release_tree``),
        # whose search deadline is counted from its own start and so absorbs the cost. The tree has no reference cycles
        # (nothing in a node points back to its parent), so refcounting frees it.
        self._release_tree()
        gc.disable()
        try:
            try:
                action, tree = search.mcts(state, engine, self.settings, seed=seed, started=started)
            except RuntimeError as e:
                # Showdown's simulator rejects a position it can't play, such as the fast sim's made-up species. Decide on the fast sim.
                if engine is self.fallback:
                    raise
                self._record_fallback("engine_failed", (str(e).splitlines() or [""])[0])
                action, tree = search.mcts(state, self.fallback, self.settings, seed=seed, started=started)
        except BaseException:
            gc.enable()
            raise
        self._tree = tree
        if self.decision_log:
            with open(self.decision_log, "a") as f:
                f.write(json.dumps({"ms": round((time.monotonic() - started) * 1000, 1), "iterations": tree.iterations,
                                    "slowest_iteration_ms": round(tree.slowest * 1000, 1),
                                    "root_replies": len(tree.root.theirs)}) + "\n")
        return action

    def _release_tree(self) -> None:
        """Frees the last tree, collects what is left over a small heap, and turns the cyclic collector back on."""
        if self._tree is not None:
            self._tree = None
            gc.collect()
        gc.enable()
