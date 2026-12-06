"""ArceusCPU's hard deadline: ``choose_action`` answers within its budget with the best it has, even when a simulator
call never returns.

``SlowEngine`` stands in for a slow Node process: its chosen call blocks until the test lets it go. The agent's wait
for the search (``_wait``) is replaced so that the deadline comes exactly when that call blocks, so what each test
checks does not depend on how fast this machine is. One test keeps the real clock with an engine that never answers,
and checks only that an answer comes back, long before the engine would have.
"""

import json
import os
import threading
import time

import pytest

from agents.arceus import agent as arceus_module
from agents.arceus.agent import Arceus
from agents.arceus_cpu.agent import ArceusCPU
from agents.pokechamp import search
from agents.v0_heuristic.agent import HeuristicBot
from arena.sim import create_sample_team
from pkmn_engine import showdown_sim
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState

WAIT_S = 30.0  # caps every wait here, so a deadline that doesn't hold fails a test instead of hanging it
SAMPLES = arceus_module.SAMPLES  # first-turn sample rounds: one step_many call each


class SlowEngine:
    """The fast sim behind a ``step_many`` whose ``stall_at``-th call (from 1) blocks until ``release()`` or ``kill()``.
    ``stuck`` is set once it blocks. ``stalled`` and ``kill`` are ``ShowdownSimEngine``'s: a call waiting on a killed
    engine raises ``RuntimeError``, as when Node exits."""

    def __init__(self, stall_at=None):
        self.inner = DeterministicEngine(seed=7)
        self.stall_at, self.calls, self.killed = stall_at, 0, False
        self.stuck, self.released = threading.Event(), threading.Event()
        self.threads = set()

    def step_many(self, s1, s2, pairs):
        self.calls += 1
        self.threads.add(threading.current_thread())
        if self.calls == self.stall_at:
            self.stuck.set()
            self.released.wait(WAIT_S)
            if self.killed:
                raise RuntimeError("the Showdown sim process exited")
        return [self.inner.step(s1, s2, a1, a2) for a1, a2 in pairs]

    def step(self, s1, s2, a1, a2):
        return self.step_many(s1, s2, [(a1, a2)])[0]

    def release(self):
        self.released.set()

    def stalled(self, seconds):
        return self.stuck.is_set() and not self.released.is_set()

    def kill(self):
        self.killed = True
        self.release()


@pytest.fixture
def slow():
    """Makes ``SlowEngine``s, and lets every one go at the end, so no search thread is left blocked."""
    made = []

    def make(stall_at=None):
        made.append(SlowEngine(stall_at))
        return made[-1]

    yield make
    for engine in made:
        engine.release()


def position():
    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    return BattleState("b", 1, team1[0], list(team1), team2[0], [team2[0]], BattleField())


def until(condition):
    end = time.monotonic() + WAIT_S
    while not condition() and time.monotonic() < end:
        time.sleep(0.001)


def cpu(engine, log):
    """ArceusCPU on ``engine``, whose deadline is the moment ``engine`` blocks (none if the search finishes first). The
    budget is an hour, so the search's own checks of the clock can't end it sooner on a slow machine."""
    agent = ArceusCPU()
    agent._engine, agent.budget_ms, agent.decision_log = engine, 3_600_000.0, str(log)
    agent._wait = lambda done, deadline: until(lambda: done.is_set() or engine.stuck.is_set())
    return agent


def logged(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


def plain_best(depth, samples):
    """The search with no budget, run to the end on an engine that draws the same rolls."""
    engine = SlowEngine()
    return search.minimax(position(), depth, search.heuristic_roles(engine), engine, samples=samples)


def search_ended(engine):
    for thread in engine.threads:
        thread.join(WAIT_S)
    return not any(thread.is_alive() for thread in engine.threads)


def test_a_search_that_finishes_in_time_plays_what_arceus_plays(slow, tmp_path):
    action = cpu(slow(), tmp_path / "log").choose_action(position())
    arceus = Arceus()
    arceus._engine = slow()
    assert action == arceus.choose_action(position())
    [decision] = logged(tmp_path / "log")
    assert decision["answer"] == "depth2" and decision["depth2_completed"] is True


def test_a_call_that_stalls_in_the_second_turn_plays_the_depth_1_best(slow, tmp_path):
    engine = slow(stall_at=SAMPLES + 1)  # the first turn's rounds are done; the first second-turn call never returns
    action = cpu(engine, tmp_path / "log").choose_action(position())
    assert action == plain_best(1, SAMPLES)
    assert logged(tmp_path / "log")[0]["answer"] == "depth1"
    engine.release()  # the late reply comes back: the abandoned search stops there, with no further call
    assert search_ended(engine) and engine.calls == SAMPLES + 1


def test_a_call_that_stalls_in_the_first_turn_plays_the_best_over_the_rounds_played(slow, tmp_path):
    engine = slow(stall_at=4)
    action = cpu(engine, tmp_path / "log").choose_action(position())
    assert action == plain_best(1, 3)  # 3 of the 8 rounds were played
    assert logged(tmp_path / "log")[0]["answer"] == "depth1-partial"
    engine.release()
    assert search_ended(engine) and engine.calls == 4


def test_a_call_that_stalls_before_any_round_plays_the_heuristic_pick(slow, tmp_path):
    action = cpu(slow(stall_at=1), tmp_path / "log").choose_action(position())
    assert action == HeuristicBot().choose_action(position())
    assert logged(tmp_path / "log")[0]["answer"] == "heuristic"


def test_on_the_real_clock_a_simulator_that_never_answers_cannot_hold_the_decision(slow, tmp_path):
    engine = slow(stall_at=1)
    agent = ArceusCPU()
    agent._engine, agent.budget_ms, agent.decision_log = engine, 50.0, str(tmp_path / "log")
    box = {}
    decision = threading.Thread(target=lambda: box.update(action=agent.choose_action(position())), daemon=True)
    started = time.monotonic()
    decision.start()
    decision.join(WAIT_S)
    # Without the deadline it would wait for the engine, which answers only when released (WAIT_S).
    assert not decision.is_alive() and time.monotonic() - started < WAIT_S / 3
    assert box["action"] == HeuristicBot().choose_action(position())
    assert logged(tmp_path / "log")[0]["answer"] == "heuristic"


def test_a_stalled_simulator_is_killed_and_replaced_at_the_next_decision(slow, tmp_path, monkeypatch):
    monkeypatch.setattr(arceus_module, "showdown_available", lambda: False)  # the new engine is the fast sim
    stuck = slow(stall_at=1)
    agent = cpu(stuck, tmp_path / "log")
    agent.choose_action(position())
    assert stuck.stalled(0) and not stuck.killed

    agent._wait = lambda done, deadline: done.wait(WAIT_S)
    action = agent.choose_action(position())
    assert stuck.killed and isinstance(agent._engine, DeterministicEngine)
    assert search_ended(stuck)  # the first decision's search raised once its engine was killed
    assert action in position().get_legal_actions()
    assert [d["answer"] for d in logged(tmp_path / "log")] == ["heuristic", "depth2"]


def test_a_simulator_process_that_stops_answering_reads_as_stalled_and_kill_ends_the_wait(tmp_path, monkeypatch):
    """``ShowdownSimEngine``'s own ``stalled`` and ``kill``, on a stand-in for Node that reads requests and never replies."""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\nexec sleep 600\n")  # keeps its stdout open and silent
    node.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(showdown_sim, "available", lambda: True)
    engine = showdown_sim.ShowdownSimEngine(seed=0, workers=2)
    errors = []

    def ask():
        try:
            engine.sample_sets([])
        except RuntimeError as e:
            errors.append(str(e))

    asker = threading.Thread(target=ask, daemon=True)
    try:
        assert not engine.stalled(0)
        asker.start()
        until(lambda: engine.stalled(0, first_request_seconds=0))
        assert engine.stalled(0, first_request_seconds=0) and not engine.stalled(WAIT_S * 100)
        assert not engine.stalled(0)  # a process that has never answered gets the longer first-request limit
    finally:
        engine.kill()
    asker.join(WAIT_S)
    assert not asker.is_alive() and errors == ["the Showdown sim process exited"]
    with pytest.raises(RuntimeError, match="^the Showdown sim process exited$"):
        engine.sample_sets([])  # a call that reaches the pipes after kill closed them: the same error
    assert not engine.stalled(0)
    engine.close()  # returns at once: the processes are gone


def test_a_heuristic_that_fails_does_not_fail_the_decision(slow, tmp_path, monkeypatch):
    """HeuristicBot is only the last resort: if it raises, the search still answers."""
    def broken(self, state):
        raise KeyError("p1-Cinderace")
    monkeypatch.setattr(HeuristicBot, "choose_action", broken)
    agent = cpu(slow(), tmp_path / "log")
    assert agent.choose_action(position()) in position().get_legal_actions()
    assert logged(tmp_path / "log")[-1]["answer"] == "depth2"


class SkippingEngine(SlowEngine):
    """A ``SlowEngine`` with ``step_rounds``, as ``ShowdownSimEngine`` has: all of a request's rounds at once. Its time
    limit passes at round ``skip_at`` (from 1, over all requests), which raises ``TimeoutError`` as a skipped round does."""

    def __init__(self, skip_at):
        super().__init__()
        self.skip_at, self.rounds = skip_at, 0

    def step_rounds(self, jobs, time_limit=None):
        for s1, s2, pairs, n in jobs:
            for _ in range(n):
                self.rounds += 1
                if self.rounds == self.skip_at:
                    raise TimeoutError("the Showdown sim skipped a round: its time limit had passed")
                yield [self.inner.step(s1, s2, a1, a2) for a1, a2 in pairs]


@pytest.mark.parametrize("skip_at, answer, best", [
    (SAMPLES + 1, "depth1", (1, SAMPLES)),  # the first second-turn round
    (4, "depth1-partial", (1, 3)),  # the fourth of the first turn's rounds
])
def test_a_round_the_simulator_skipped_ends_the_search_as_a_spent_budget_does(tmp_path, caplog, skip_at, answer, best):
    """Not as a failed simulator: the agent must not search again on the fast sim, which logs a fallback."""
    agent = cpu(SkippingEngine(skip_at), tmp_path / "log")
    assert agent.choose_action(position()) == plain_best(*best)
    assert logged(tmp_path / "log")[0]["answer"] == answer
    assert "using the fast sim" not in caplog.text
