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

``POKECHAMP_BUDGET_MS`` (default 0, no budget) is a hard deadline, for the CPU League's 500 ms clock: ``choose_action``
answers at most that many milliseconds after it is called, whatever the search is doing, even if a simulator call
never returns. The search runs on its own thread. At depth 2 and deeper (with ``POKECHAMP_TOPK`` above 0) it is an
anytime search: depth 1 runs first, then the kept (action, reply) pairs get their deeper turns, best action first and
its worst replies first, until every one is done or the budget runs out. At the deadline the agent plays the best it
has: the finished search's action; else the depth-1 best action (depth-1 and depth-2 values can't be compared); else
the best action over the first turn's sample rounds played so far; else, with not one round played, ``HeuristicBot``'s
pick, worked out before the search starts. The search stops at its next check once the agent has answered. A
simulator process that has kept a request for ``STALLED_AFTER_S`` without answering is killed at the next decision,
and a new one started. Set the budget a little below the clock (400 for 500 ms) to leave room for Showdown and the
websocket.
``POKECHAMP_DECISION_LOG``, when set to a path, gets one JSON line per decision: its time, whether the deeper turns
finished, and which answer it played (``answer``): ``depth2`` (``depth<N>`` for the search's depth N, every turn
done), ``depth1``, ``depth1-partial`` (some of the first turn's rounds) or ``heuristic``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from agents.pokechamp.search import (Budget, Engine, SearchTimeout, depth_settings, heuristic_roles, minimax,
                                     replies_setting, search_settings)
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot, default_engine, is_default_fast_sim
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent, LookaheadFallbackError
from pkmn_engine.damage_calc import effective_speed
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.speed_evidence import SpeedTracker
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

STALLED_AFTER_S = 2.0  # a simulator request unanswered this long is stuck: one takes tens of milliseconds


def _next_opponent_unseen(state: BattleState) -> bool:
    """True when the opponent has no Pokémon we know of left to send in, as after a double KO."""
    return state.opponent_active is None or all(p.is_fainted for p in state.opponent_revealed_team or [state.opponent_active])


def _switch_in_blind(state: BattleState, switches: List[Action]) -> Action:
    """The switch to make against an opponent we haven't seen. The search can't rank these: with nobody to play
    against, the simulator returns the position unchanged and every switch ties. So rank them by what doesn't depend
    on the opponent: HP and status, less the entry hazards on our side, then Speed."""
    team = {p.species.lower(): p for p in state.team}

    def value(action: Action) -> Tuple[float, float]:
        mon = team.get(action.choice)
        if mon is None:
            return -float("inf"), 0.0
        return SearchBot._mon_value(mon) - SearchBot._hazard_cost(state.field.side_conditions, mon), effective_speed(mon)

    return max(switches, key=value)


class PokeChampNoLLM(BaseAgent):
    speed_beliefs = False  # True: weight the opponent's sampled sets by who moved first (pkmn_engine/speed_evidence.py)

    def __init__(self, name: str = "PokeChampNoLLM"):
        super().__init__(name=name)
        self.read_settings()
        self._engine = None
        self._search_thread: Optional[threading.Thread] = None  # the last decision's search, which may outlive it
        self.fallback = DeterministicEngine(seed=42)
        self._pending_strict: Optional[LookaheadFallbackError] = None  # a strict fallback raised on the search thread
        self.sweep_value = None  # None: SearchBot's default (agents.v1_search.agent.SWEEP_VALUE)
        self.speed_tracker = SpeedTracker()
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

    def reset(self, battle_id: str) -> None:
        self.speed_tracker.reset()

    def choose_action(self, state: BattleState) -> Action:
        started = time.monotonic()
        self._raise_pending_strict()
        if self.speed_beliefs:
            self.speed_tracker.update(state)  # attaches the move orders seen so far to the opponent's Pokémon
        legal = state.get_legal_actions()
        if len(legal) > 1 and all(a.is_switch for a in legal) and _next_opponent_unseen(state):
            return _switch_in_blind(state, legal)
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        budget = Budget(deadline=started + self.budget_ms / 1000) if self.budget_ms > 0 else None
        if budget is not None:
            action, answer = self._answer_by_deadline(state, budget)
        else:
            action, answer = self._search_or_fall_back(state, self.engine, None), f"depth{self.depth}"
        log = self.decision_log
        if log:
            if budget is None or self.depth < 2:
                done = budget.depth2_completed if budget is not None else None
            else:  # from the answer: an abandoned search may still set budget.depth2_completed after this
                done = answer == f"depth{self.depth}"
            with open(log, "a") as f:
                f.write(json.dumps({"ms": round((time.monotonic() - started) * 1000, 1), "depth2_completed": done,
                                    "answer": answer}) + "\n")
        return action

    def _answer_by_deadline(self, state: BattleState, budget: Budget) -> Tuple[Action, str]:
        """The search on its own thread, and the best answer it has at ``budget.deadline`` (see the module docstring)."""
        stuck = self._engine
        if stuck is not None and getattr(stuck, "stalled", lambda seconds: False)(STALLED_AFTER_S):
            logger.warning("%s: the simulator has not answered for %.0f s, starting a new one", self.name, STALLED_AFTER_S)
            stuck.kill()  # the search waiting on it raises and ends
            self._engine = None
        previous = self._search_thread
        if previous is not None and previous.is_alive():
            # The last decision's search stops at its next check. Let it finish its simulator call rather than
            # race this one for the engine's locks and random state, but don't spend much of this budget on it.
            previous.join(min(0.1, max(0.0, budget.deadline - time.monotonic()) / 4))
        engine = self.engine
        try:
            heuristic = HeuristicBot().choose_action(state)
        except Exception as e:  # the last resort must not fail the decision
            logger.warning("%s: HeuristicBot failed, the last resort is the first legal action: %r", self.name, e)
            heuristic = state.get_legal_actions()[0]
        done = threading.Event()
        box: Dict[str, Any] = {}

        def run() -> None:
            try:
                box["action"] = self._search_or_fall_back(state, engine, budget)
            except SearchTimeout:
                pass  # the decision was answered without it
            except LookaheadFallbackError as e:
                self._pending_strict = e  # --no-fallback: not a search failure, it stops the run
            except Exception as e:
                box["error"] = e
            finally:
                done.set()

        self._search_thread = threading.Thread(target=run, name=f"{self.name}-search", daemon=True)
        self._search_thread.start()
        self._wait(done, budget.deadline)
        budget.cancelled = True
        self._raise_pending_strict()
        action = box.get("action")
        if action is not None:
            return action, "depth1" if budget.depth2_completed is False else f"depth{self.depth}"
        if "error" in box:
            logger.warning("%s: the search failed, playing the best answer it had: %r", self.name, box["error"])
        first_turn = budget.first_turn
        if first_turn is not None:
            played, values = first_turn
            best = max(values, key=lambda pair: pair[1])[0]  # a tie goes to the action proposed first, as in minimax
            return best, "depth1" if played >= max(1, self.samples) else "depth1-partial"
        return heuristic, "heuristic"

    def _raise_pending_strict(self) -> None:
        error, self._pending_strict = self._pending_strict, None
        if error is not None:
            raise error

    def _wait(self, done: threading.Event, deadline: float) -> None:
        """Returns once the search is done or ``deadline`` (``time.monotonic``) has passed."""
        done.wait(max(0.0, deadline - time.monotonic()))

    def _search_or_fall_back(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        if engine is not self.fallback and is_default_fast_sim(engine):
            self._record_fallback("no_showdown", "Showdown is not installed")
        try:
            return self._search(state, engine, budget)
        except RuntimeError as e:
            # Showdown's simulator rejects a position it can't play, such as the fast sim's made-up species
            # (p1-Cinderace). Decide on the fast sim instead, as SearchBot does.
            if engine is self.fallback or (budget is not None and budget.cancelled):
                raise
            self._record_fallback("engine_failed", (str(e).splitlines() or [""])[0])
            return self._search(state, self.fallback, budget)

    def _search(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        return minimax(state, self.depth, roles, engine, reduce=self.reduce,
                       samples=self.samples, top_k=self.top_k, samples2=self.samples2,
                       top_k_replies=self.top_k_replies)
