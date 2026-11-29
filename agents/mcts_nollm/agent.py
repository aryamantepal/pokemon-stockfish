"""MCTSNoLLM: Monte Carlo tree search with double progressive widening and decoupled UCT, and no LLM.

It fills the same three roles as Arceus (every legal action, every opponent reply, ``SearchBot.evaluate_state``) and
makes no model or network call. See ``search.py`` for the search. Settings come from the environment (``Settings.from_env``);
``MCTS_BUDGET_MS`` (default 8000, sized for Arceus's 10 s clock) is the time one decision may search, counted from the call to
``choose_action``. Use 400 for the CPU League's 500 ms.

A forced switch is SearchBot's: it values each switch-in by its best move next turn, with the hazard cost. Terastallization
is what Arceus does (the legal Tera moves are ordinary actions of the search, with no extra cost).
``MCTS_DECISION_LOG``, when set to a path, gets one JSON line per decision: its time and how many iterations the search ran and how long the slowest one took.
"""

from __future__ import annotations

import json
import logging
import os
import time

from agents.mcts_nollm import search
from agents.v1_search.agent import SearchBot, default_engine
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
        self._forced_switch = None  # SearchBot, on the same engine
        self._battles = 0

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        return self._engine

    @property
    def forced_switch_bot(self) -> SearchBot:
        if self._forced_switch is None:
            self._forced_switch = SearchBot(engine=self.engine)
        return self._forced_switch

    def reset(self, battle_id: str) -> None:
        self._battles += 1
        if self._engine is not None and self._battles % ENGINE_RECYCLE_BATTLES == 0:
            self.close()
            self._engine = self._forced_switch = None
        # Pay for Node's cold start before the first decision, which is on the clock
        self.forced_switch_bot.reset(battle_id)

    def close(self) -> None:
        if hasattr(self._engine, "close"):
            self._engine.close()

    def choose_action(self, state: BattleState) -> Action:
        started = time.monotonic()
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        engine = self.engine
        if not getattr(engine, "alive", True):
            engine = self.fallback
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            return self.forced_switch_bot.choose_action(state)
        seed = search.SEED + state.turn_number
        with search.gc_paused():
            try:
                action, tree = search.mcts(state, engine, self.settings, seed=seed, started=started)
            except RuntimeError as e:
                # Showdown's simulator rejects a position it can't play, such as the fast sim's made-up species. Decide on the fast sim.
                if engine is self.fallback:
                    raise
                logger.warning("%s: lookahead engine failed, using the fast sim: %s", self.name, (str(e).splitlines() or [""])[0])
                action, tree = search.mcts(state, self.fallback, self.settings, seed=seed, started=started)
            stats = {"iterations": tree.iterations, "slowest_iteration_ms": round(tree.slowest * 1000, 1)}
            del tree  # freed here, while the collector is still off
        if self.decision_log:
            with open(self.decision_log, "a") as f:
                f.write(json.dumps({"ms": round((time.monotonic() - started) * 1000, 1), **stats}) + "\n")
        return action
