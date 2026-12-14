"""AgentProcess (arena/agent_process.py): each agent and its clock in a process of its own, for the local runner."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from arena.agent_process import AgentProcess
from arena.local import BattleHost, play_battle
from arena.runner import FALLBACK_FIELDS
from arena.sim import AgentForfeit
from pkmn_engine.agent import LookaheadFallbackError
from pkmn_engine.showdown_sim import available
from tests.test_tinypolicy import hand_state

needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")

HEADER = "import os, time\nfrom pkmn_engine.agent import BaseAgent\n\n\n"
AGENTS = {
    "pids": '''class WritesItsPid(BaseAgent):
    def __init__(self):
        super().__init__(name="WritesItsPid")

    def choose_action(self, state):
        with open(os.path.join(os.environ["PID_DIR"], str(os.getpid())), "w"):
            pass
        return state.get_legal_actions()[0]
''',
    "sleeps": '''class Sleeps(BaseAgent):
    def __init__(self):
        super().__init__(name="Sleeps")

    def choose_action(self, state):
        time.sleep(2)
        return state.get_legal_actions()[0]
''',
    "falls": '''class Falls(BaseAgent):
    def __init__(self):
        super().__init__(name="Falls")

    def choose_action(self, state):
        self._record_fallback("engine_failed", "made up for the test")
        return state.get_legal_actions()[0]
''',
    "notes": '''class KeepsNotes(BaseAgent):
    def __init__(self):
        super().__init__(name="KeepsNotes")
        self.results = {}

    def choose_action(self, state):
        return state.get_legal_actions()[0]

    def battle_finished(self, battle_id, outcome):
        self.results[battle_id] = outcome

    def llm_battle_summary(self, battle_id):
        return {"llm_calls": 3, "outcome_seen": self.results[battle_id]}
''',
    "searches": """class Searches(BaseAgent):
    def __init__(self):
        super().__init__(name="Searches")
        self.last_search = None
        self.n = 0

    def choose_action(self, state):
        self.n += 1
        self.last_search = {"decision": self.n, "values": [0.5, -1.25]}
        return state.get_legal_actions()[0]
""",
}


@pytest.fixture
def spawn(tmp_path):
    """Starts an AgentProcess on one of AGENTS (or a keyword) and closes it after the test."""
    started = []

    def start(agent, **kwargs):
        if agent in AGENTS:
            path = tmp_path / f"{agent}_agent.py"
            path.write_text(HEADER + AGENTS[agent])
            agent = str(path)
        proxy = AgentProcess(agent, **kwargs)
        started.append(proxy)
        return proxy

    yield start
    for proxy in started:
        proxy.close()


@needs_showdown
def test_each_agent_decides_in_a_process_of_its_own(spawn, tmp_path, monkeypatch):
    pids = tmp_path / "pids"
    pids.mkdir()
    monkeypatch.setenv("PID_DIR", str(pids))
    a = spawn("pids", seat="challenger", seed=1)
    b = spawn("pids", seat="benchmark", seed=2)
    with BattleHost() as host, ThreadPoolExecutor(max_workers=2) as threads:
        result = play_battle(host, a, b, index=0, seed=5, pool=threads)
    assert result.record["outcome"] in ("win", "loss", "draw") and set(FALLBACK_FIELDS) <= set(result.record)
    assert result.challenger_clock["decisions"] > 0 and result.benchmark_clock["decisions"] > 0
    assert {int(p.name) for p in pids.iterdir()} == {a.pid, b.pid}
    assert os.getpid() not in (a.pid, b.pid) and a.pid != b.pid


def test_a_forfeit_in_the_child_reaches_the_runner(spawn):
    proxy = spawn("sleeps", timeout_seconds=0.05)
    state = hand_state()
    proxy.reset(state.battle_id)
    for _ in range(2):
        assert proxy.choose_action(state) in state.get_legal_actions()  # a random move in place of a missed deadline
    with pytest.raises(AgentForfeit) as forfeit:
        proxy.choose_action(state)
    assert forfeit.value.agent is proxy and "3 consecutive timeouts" in str(forfeit.value)
    clock = proxy.battle_clocks[state.battle_id]
    assert clock["timeouts"] == 3 and clock["random_moves"] == 3 and clock["forfeited"]
    assert proxy.pop_battle_clock(state.battle_id) == clock and proxy.battle_clocks == {}


def test_fallbacks_are_counted_in_the_child_and_a_strict_one_stops_the_runner(spawn):
    proxy = spawn("falls", seat="benchmark")
    state = hand_state()
    proxy.choose_action(state)
    assert proxy.take_fallbacks() == {"engine_failed": 1} and proxy.take_fallbacks() == {}
    proxy.set_strict_fallbacks(True)
    with pytest.raises(LookaheadFallbackError) as strict:
        proxy.choose_action(state)
    assert "benchmark seat" in strict.value.where and strict.value.reason == "engine_failed"


def test_an_agent_that_fails_to_load_raises_its_own_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        AgentProcess(str(tmp_path / "missing.py"))


def test_a_dead_agent_process_is_replaced_at_the_next_call(spawn):
    proxy = spawn("falls")
    proxy.set_strict_fallbacks(True)
    first = proxy.pid
    proxy._proc.kill()
    proxy._proc.join()
    proxy.reset("battle-2")
    assert proxy.pid != first and proxy.name == "Falls"
    with pytest.raises(LookaheadFallbackError):  # the new agent is strict too
        proxy.choose_action(hand_state())


def test_the_agent_hears_how_the_battle_ended(spawn):
    proxy = spawn("notes")
    assert proxy.end_battle("battle-1", "win") == {"llm_calls": 3, "outcome_seen": "win"}
    assert spawn("random").end_battle("battle-1", "loss") == {}


def test_an_illegal_action_is_counted_on_the_childs_clock(spawn):
    proxy = spawn("random")
    proxy.note_random_move("battle-1")
    assert proxy.battle_clocks["battle-1"]["random_moves"] == 1
    assert proxy.pop_battle_clock("battle-1")["random_moves"] == 1


def test_the_childs_search_comes_back_with_each_move(spawn):
    proxy = spawn("searches")
    state = hand_state()
    for n in (1, 2):
        assert proxy.choose_action(state) == state.get_legal_actions()[0]
        assert proxy.last_search == {"decision": n, "values": [0.5, -1.25]}
    plain = spawn("random")
    plain.choose_action(state)
    assert plain.last_search is None  # an agent with no last_search sends none
