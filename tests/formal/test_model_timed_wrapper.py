"""MODEL-CHECKED: the TimedAgentWrapper miss/forfeit counter.

The model is an explicit finite state machine. Its state is (consecutive misses saturated at K, forfeited).
Events are the four things one agent call can do: HIT (a legal action in time), NONE (in time, but no
action), MISS (past the deadline) and RESET (a new battle starts; RESET_HUNG when reset itself misses).

1. Exhaustive reachability: breadth-first over every reachable state and every event, asserting the
   invariants in each. (K is small, so the whole state space is a few states.)
2. Conformance: every event sequence up to a length bound is run against the real ``TimedAgentWrapper``
   (its thread call is replaced by the scripted outcome) and the counters must match the model's.
"""

import itertools
import os

import pytest

from arena.runner import TimedAgentWrapper
from arena.sim import AgentForfeit
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

from conftest import THOROUGH

HIT, NONE, MISS, RESET, RESET_HUNG = "hit", "none", "miss", "reset", "reset_hung"
EVENTS = (HIT, NONE, MISS, RESET, RESET_HUNG)


class Model:
    """The reference semantics (AGENTS.md: a miss plays a random legal move, K misses in a row forfeit)."""

    def __init__(self, k):
        self.k, self.consec, self.timeouts, self.random_moves, self.forfeits, self.decisions = k, 0, 0, 0, 0, 0

    def step(self, ev):
        """Returns "forfeit" if the call forfeits, else "agent" or "random" (whose move was played)."""
        if ev == RESET:
            self.consec = 0
            return "agent"
        if ev == RESET_HUNG:
            self.consec = 0
            self.forfeits += 1
            return "forfeit"
        self.decisions += 1
        if ev == MISS:
            self.timeouts += 1
            self.consec += 1
            self.random_moves += 1
            if self.consec >= self.k:
                self.forfeits += 1
                return "forfeit"
            return "random"
        self.consec = 0
        if ev == NONE:
            self.random_moves += 1
            return "random"
        return "agent"


def reachable_states(k):
    """Breadth-first over the abstract machine (consecutive misses saturate at K), checking invariants."""
    start = (0, False)  # (consecutive misses, the last event forfeited)
    seen, frontier = {start}, [start]
    while frontier:
        nxt = []
        for consec, _forfeited in frontier:
            for ev in EVENTS:
                m = Model(k)
                m.consec = consec
                out = m.step(ev)
                state = (min(m.consec, k), out == "forfeit")
                # invariants
                assert 0 <= state[0] <= k
                assert (out == "forfeit") == (ev == RESET_HUNG or (ev == MISS and consec + 1 >= k))
                if ev in (HIT, NONE, RESET, RESET_HUNG):
                    assert m.consec == 0  # anything but a miss clears the run
                if ev == MISS:
                    assert m.consec == consec + 1  # a miss extends it
                if state not in seen:
                    seen.add(state)
                    nxt.append(state)
        frontier = nxt
    return seen


@pytest.mark.parametrize("k", [1, 2, 3, 4, 7])
def test_model_state_space_is_small_and_forfeit_needs_exactly_k_misses(k):
    seen = reachable_states(k)
    assert len(seen) <= 2 * (k + 1)
    assert (k, True) in seen and (k - 1, False) in seen or k == 1
    assert all(c <= k for c, _ in seen)


class _Agent(BaseAgent):
    def __init__(self):
        super().__init__("scripted")

    def choose_action(self, state):
        raise AssertionError("never called: the deadline call is scripted")


def _state():
    mon = PokemonState("a", ("normal",), 10, 10, moves=[MoveInfo("tackle", "t", "normal", 40, 1.0, "physical")])
    bench = PokemonState("b", ("normal",), 10, 10, moves=[MoveInfo("tackle", "t", "normal", 40, 1.0, "physical")])
    return BattleState("battle", 1, mon, [mon, bench], None, [], BattleField())


def run_trace(trace, k):
    """Runs the events on the real wrapper and on the model; they must agree after every event."""
    wrapper = TimedAgentWrapper(_Agent(), max_consecutive_timeouts=k, seed=0)
    script = {HIT: (True, Action.create_move("tackle")), NONE: (True, None), MISS: (False, None),
              RESET: (True, None), RESET_HUNG: (False, None)}
    current = []
    wrapper._call_with_deadline = lambda fn, *a, timeout: script[current[0]]
    state, model = _state(), Model(k)
    legal = state.get_legal_actions()
    for ev in trace:
        current[:] = [ev]
        expected = model.step(ev)
        try:
            if ev in (RESET, RESET_HUNG):
                wrapper.reset("battle")
                got = "agent"
            else:
                action = wrapper.choose_action(state)
                got = "agent" if action == Action.create_move("tackle") and ev == HIT else "random"
                assert action in legal or action == Action.create_move("struggle")
        except AgentForfeit:
            got = "forfeit"
        assert got == expected, (trace, ev, got, expected)
        assert wrapper.consecutive_timeouts == model.consec, (trace, ev)
        assert wrapper.timeout_count == model.timeouts
        assert wrapper.forfeit_count == model.forfeits
        clock = wrapper.battle_clocks["battle"]
        assert clock["timeouts"] == model.timeouts and clock["random_moves"] == model.random_moves
        assert clock["decisions"] == model.decisions and clock["forfeited"] == (model.forfeits > 0)
        assert clock["random_moves"] >= clock["timeouts"]


BOUND = 8 if THOROUGH else 5


@pytest.mark.parametrize("k", [1, 2, 3])
def test_real_wrapper_conforms_to_the_model_on_every_trace(k):
    for n in range(1, BOUND + 1):
        for trace in itertools.product(EVENTS, repeat=n):
            run_trace(trace, k)


def test_three_misses_in_a_row_forfeit_and_a_hit_in_between_does_not():
    run_trace((MISS, MISS, HIT, MISS, MISS), 3)
    with pytest.raises(AgentForfeit):
        w = TimedAgentWrapper(_Agent(), seed=0)
        w._call_with_deadline = lambda fn, *a, timeout: (False, None)
        for _ in range(3):
            w.choose_action(_state())
