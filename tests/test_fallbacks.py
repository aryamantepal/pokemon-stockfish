"""Fast-sim fallbacks of the lookahead agents: counted per agent instance and reason, per seat in every record,
and fatal under ``--no-fallback``."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import agents.mcts_nollm.agent as mcts_agent
import agents.v1_search.agent as search_agent
from agents.mcts_nollm import search
from agents.mcts_nollm.agent import MCTSNoLLM
from agents.pokechamp_nollm.agent import PokeChampNoLLM
from agents.v1_search.agent import SearchBot
from arena.runner import (
    FALLBACK_FIELDS, MissingFallbackFields, ResultsWriter, TimedAgentWrapper, battle_record, fallback_fields,
    load_agent_from_path, new_battle_clock, run_tournament, validate_fallback_fields,
)
from pkmn_engine.action import Action
from pkmn_engine.agent import FALLBACK_REASONS, BaseAgent, LookaheadFallbackError
from pkmn_engine.showdown_sim import available as showdown_installed
from tests.test_pokechamp import lethal_position
from tests.test_search_bot import ShowdownLikeEngine, battle, mon, move

ROOT = Path(__file__).resolve().parent.parent


class Falls(BaseAgent):
    """Plays the first legal action and records one fallback (``reason``) on every decision, or none."""

    def __init__(self, name="Mewtwo", falls=True, reason="too_slow"):
        super().__init__(name=name)
        self.falls, self.reason = falls, reason

    def choose_action(self, state):
        if self.falls:
            self._record_fallback(self.reason, "test")
        return state.get_legal_actions()[0]


def position():
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    return battle(me, opp)


@pytest.fixture
def showdown_present(monkeypatch):
    """Pretend Showdown is installed, so an injected fast sim is not counted as ``no_showdown``."""
    monkeypatch.setattr(search_agent, "showdown_available", lambda: True)


@pytest.fixture
def showdown_absent(monkeypatch):
    monkeypatch.setattr(search_agent, "showdown_available", lambda: False)


# --- the tally -------------------------------------------------------------------------------------


def test_every_agent_starts_with_an_empty_tally():
    for spec in ("random", "max-power", "v0-heuristic", "v1-search", "arceus", "arceus-cpu", "agents/mcts_nollm/agent.py",
                 "agents/pokechamp_nollm/agent.py", "agents/arceus_nash/agent.py", "agents/v1_search_nash/agent.py",
                 "agents/setup_sweeper/agent.py", "agents/tinypolicy/agent.py"):
        agent = load_agent_from_path(spec)
        assert agent.fallbacks == {} and agent.strict_fallbacks is False, spec


def test_an_unknown_reason_is_a_bug():
    with pytest.raises(ValueError):
        Falls(reason="slow")._record_fallback("slow")


def test_the_warning_keeps_the_wording_old_log_parsers_match(caplog):
    Falls().choose_action(position())
    assert "Mewtwo: lookahead engine too slow, using the fast sim: test" in caplog.text


# --- attribution by seat ---------------------------------------------------------------------------


@pytest.mark.parametrize("challenger_falls", [True, False])
def test_two_seats_with_the_same_name_are_counted_separately(tmp_path, challenger_falls):
    """A mirror (Mewtwo v Mewtwo): one instance falls back on every decision, the other never does."""
    path = tmp_path / "r.jsonl"
    challenger, benchmark = Falls(falls=challenger_falls), Falls(falls=not challenger_falls)
    stats = run_tournament(challenger, benchmark, matches=3, seed=1, timeout_seconds=5.0, results_jsonl=str(path))
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(records) == 3
    falling, quiet = ("challenger", "benchmark") if challenger_falls else ("benchmark", "challenger")
    for r in records:
        assert r[f"{falling}_fallbacks"] > 0 and r[f"{falling}_fallback_reasons"] == {"too_slow": r[f"{falling}_fallbacks"]}
        assert r[f"{quiet}_fallbacks"] == 0 and r[f"{quiet}_fallback_reasons"] == {}
    total = sum(r[f"{falling}_fallbacks"] for r in records)
    assert (challenger if challenger_falls else benchmark).fallbacks == {"too_slow": total}
    assert getattr(stats, f"{falling}_fallback_reasons") == {"too_slow": total}
    assert getattr(stats, f"{quiet}_fallback_reasons") == {}


def test_a_battle_counts_only_what_happened_in_it():
    challenger, benchmark = TimedAgentWrapper(Falls()), TimedAgentWrapper(Falls(falls=False))
    from arena.runner import battle_fallbacks

    challenger.choose_action(position())
    challenger.choose_action(position())
    assert battle_fallbacks(challenger, benchmark, "b1")["challenger_fallback_reasons"] == {"too_slow": 2}
    challenger.choose_action(position())
    assert battle_fallbacks(challenger, benchmark, "b2")["challenger_fallback_reasons"] == {"too_slow": 1}
    assert battle_fallbacks(challenger, benchmark, "b3")["challenger_fallbacks"] == 0


def test_a_wrapper_counts_from_the_tally_its_agent_had_when_it_was_made():
    agent = Falls()
    agent.choose_action(position())  # before the wrapper
    timed = TimedAgentWrapper(agent)
    timed.choose_action(position())
    assert timed.take_fallbacks() == {"too_slow": 1}


# --- each trigger is counted, the silent ones too ---------------------------------------------------


def test_a_dead_engine_is_counted(showdown_present):
    dead = ShowdownLikeEngine(seed=0)
    dead.alive = False
    bot = SearchBot(engine=dead)
    bot.choose_action(position())
    assert bot.fallbacks == {"engine_dead": 1}


def test_no_known_opponent_is_counted(showdown_present):
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric")])
    bot = SearchBot(engine=ShowdownLikeEngine(seed=0))
    bot.choose_action(battle(me, mon("Squirtle", ("water",), hp=0)))
    assert bot.fallbacks == {"no_known_opponent": 1}


def test_a_slow_engine_is_counted_as_too_slow(showdown_present):
    me = mon("Pikachu", ("electric",), moves=[move("thunderbolt", "electric"), move("tackle", "normal", 40, "physical")])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water")])
    slow = ShowdownLikeEngine(seed=0)
    slow.pair_seconds = 0.05
    bot = SearchBot(engine=slow, budget_ms=100.0)
    bot.choose_action(battle(me, opp))  # learns the cost of a round
    assert bot.fallbacks == {}
    bot.choose_action(battle(me, opp))
    assert bot.fallbacks == {"too_slow": 1}


def test_a_failing_engine_is_counted_as_failed(showdown_present):
    class BrokenEngine:
        fills_hidden_info = True

        def step_many(self, *args):
            raise RuntimeError("boom")

    bot = SearchBot(engine=BrokenEngine())
    bot.choose_action(position())
    assert bot.fallbacks == {"engine_failed": 1}


def test_no_showdown_is_counted_on_every_decision_and_logged_once(showdown_absent, caplog):
    bot = SearchBot()  # its own default engine is the fast sim
    for _ in range(3):
        bot.choose_action(position())
    assert bot.fallbacks == {"no_showdown": 3}
    assert caplog.text.count("using the fast sim") == 1


def test_an_injected_fast_sim_is_not_a_missing_showdown(showdown_absent):
    from pkmn_engine.deterministic import DeterministicEngine

    bot = SearchBot(engine=DeterministicEngine(seed=42))
    bot.choose_action(position())
    assert bot.fallbacks == {}


def test_pokechamp_nollm_counts_failed_engine_and_missing_showdown(showdown_present):
    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    class Broken:
        def step(self, *a, **k):
            raise RuntimeError("Unidentified species: p1cinderace")
        step_many = step

    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    state = BattleState("b", 1, team1[0], list(team1), team2[0], [team2[0]], BattleField())
    agent = PokeChampNoLLM()
    agent._engine = Broken()
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallbacks == {"engine_failed": 1}


def test_pokechamp_nollm_counts_missing_showdown(showdown_absent):
    agent = PokeChampNoLLM()
    state = lethal_position()
    agent.choose_action(state)
    assert agent.fallbacks == {"no_showdown": 1}


def test_mcts_counts_dead_engine_failed_engine_and_missing_showdown(monkeypatch):
    monkeypatch.setattr(search_agent, "showdown_available", lambda: True)
    state = lethal_position()

    dead = MCTSNoLLM()
    dead._engine = ShowdownLikeEngine(seed=1)
    dead._engine.alive = False
    dead.settings = search.Settings(budget_ms=100)
    dead.choose_action(state)
    assert dead.fallbacks == {"engine_dead": 1}

    class Broken(ShowdownLikeEngine):
        def step(self, *args):
            raise RuntimeError("the Showdown sim process failed")

    failed = MCTSNoLLM()
    failed._engine = Broken(seed=1)
    failed.settings = search.Settings(budget_ms=100)
    failed.choose_action(state)
    assert failed.fallbacks == {"engine_failed": 1}

    monkeypatch.setattr(search_agent, "showdown_available", lambda: False)
    missing = MCTSNoLLM()
    missing.settings = search.Settings(budget_ms=100)
    missing.choose_action(state)
    assert missing.fallbacks == {"no_showdown": 1}


def test_mcts_forced_switch_bot_shares_its_tally_and_strictness(showdown_present):
    bot = MCTSNoLLM()
    bot._engine = ShowdownLikeEngine(seed=1)
    bot.strict_fallbacks = True
    inner = bot.forced_switch_bot
    assert inner.fallbacks is bot.fallbacks and inner.strict_fallbacks is True


def test_every_reason_has_a_counter_test():
    assert set(FALLBACK_REASONS) == {"too_slow", "engine_failed", "engine_dead", "no_known_opponent", "no_showdown"}


# --- the records -----------------------------------------------------------------------------------


def clean_record():
    timed = TimedAgentWrapper(Falls(falls=False))
    return battle_record("b", "f", timed, "O", "win", 5, new_battle_clock(), fallback_fields({}, {"too_slow": 2}))


def test_the_record_carries_the_four_fields():
    r = clean_record()
    assert set(FALLBACK_FIELDS) <= set(r)
    assert r["challenger_fallbacks"] == 0 and r["benchmark_fallbacks"] == 2
    assert r["challenger_fallback_reasons"] == {} and r["benchmark_fallback_reasons"] == {"too_slow": 2}
    validate_fallback_fields(r)


@pytest.mark.parametrize("missing", FALLBACK_FIELDS)
def test_a_record_missing_a_field_cannot_be_written(tmp_path, missing):
    r = clean_record()
    del r[missing]
    for writer in (ResultsWriter(None), ResultsWriter(str(tmp_path / "r.jsonl"))):
        with pytest.raises(MissingFallbackFields, match=missing):
            writer.write(r)
    assert (tmp_path / "r.jsonl").read_text() == ""


def test_a_record_built_without_fallbacks_cannot_be_written():
    timed = TimedAgentWrapper(Falls(falls=False))
    r = battle_record("b", "f", timed, "O", "win", 5, new_battle_clock())
    with pytest.raises(MissingFallbackFields):
        ResultsWriter(None).write(r)


def test_a_total_that_disagrees_with_its_reasons_is_refused():
    r = clean_record()
    r["benchmark_fallbacks"] = 5
    with pytest.raises(MissingFallbackFields, match="benchmark_fallbacks"):
        validate_fallback_fields(r)


# --- strict mode (--no-fallback) -------------------------------------------------------------------


def test_strict_mode_raises_after_counting(showdown_present):
    dead = ShowdownLikeEngine(seed=0)
    dead.alive = False
    bot = SearchBot(engine=dead)
    bot.strict_fallbacks = True
    with pytest.raises(LookaheadFallbackError) as info:
        bot.choose_action(position())
    assert info.value.reason == "engine_dead" and bot.fallbacks == {"engine_dead": 1}


def test_the_wrapper_does_not_swallow_a_strict_error():
    timed = TimedAgentWrapper(Falls(), seat="benchmark")
    timed.set_strict_fallbacks(True)
    with pytest.raises(LookaheadFallbackError, match=r"benchmark seat, battle b1, turn 1"):
        timed.choose_action(position())
    assert timed.error_count == 0 and timed.timeout_count == 0


def test_a_strict_error_that_arrives_after_the_deadline_still_stops_the_run():
    class SlowFall(Falls):
        def choose_action(self, state):
            time.sleep(0.1)
            return super().choose_action(state)

    timed = TimedAgentWrapper(SlowFall(), timeout_seconds=0.02, seat="challenger")
    timed.set_strict_fallbacks(True)
    timed.choose_action(position())  # misses its deadline: a random move
    time.sleep(0.2)
    from arena.runner import battle_fallbacks

    with pytest.raises(LookaheadFallbackError, match="challenger seat, battle b1"):
        battle_fallbacks(timed, TimedAgentWrapper(Falls(falls=False)), "b1")


def test_a_strict_fallback_stops_a_fast_sim_run_and_names_the_seat(tmp_path):
    with pytest.raises(LookaheadFallbackError, match=r"too_slow \(benchmark seat, battle battle-1, turn \d+\)"):
        run_tournament(Falls(falls=False), Falls(), matches=2, timeout_seconds=5.0, strict_fallbacks=True,
                       results_jsonl=str(tmp_path / "r.jsonl"))


def test_a_strict_fallback_on_the_search_thread_of_a_budgeted_agent_stops_the_run(showdown_present):
    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    class Broken:
        def step(self, *a, **k):
            raise RuntimeError("nope")
        step_many = step

    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    state = BattleState("b", 1, team1[0], list(team1), team2[0], [team2[0]], BattleField())
    agent = PokeChampNoLLM()
    agent._engine, agent.budget_ms, agent.strict_fallbacks = Broken(), 2000.0, True
    with pytest.raises(LookaheadFallbackError, match="engine_failed"):
        agent.choose_action(state)


def test_the_poke_env_adapter_forfeits_the_battle_and_keeps_the_strict_error():
    from poke_env.player import ForfeitBattleOrder

    from pkmn_engine.agent import PokeEnvAgentAdapter
    from tests.test_showdown_adapter import fake_battle

    adapter = PokeEnvAgentAdapter(Falls(), start_listening=False)
    adapter.timed.seat = "challenger"
    adapter.timed.set_strict_fallbacks(True)
    order = asyncio.run(adapter.handle_choose_move(fake_battle()))
    assert isinstance(order, ForfeitBattleOrder)
    with pytest.raises(LookaheadFallbackError, match="challenger seat"):
        adapter.raise_strict_error()
    adapter.raise_strict_error()  # raised once


AGENT_FILE = '''
from pkmn_engine.agent import BaseAgent


class FallsEveryDecision(BaseAgent):
    def __init__(self):
        super().__init__(name="FallsEveryDecision")

    def choose_action(self, state):
        self._record_fallback("engine_failed", "made up for the test")
        return state.get_legal_actions()[0]
'''


def run_cli(tmp_path, *args):
    agent = tmp_path / "falls_agent.py"
    agent.write_text(AGENT_FILE)
    env = {**os.environ, "PYTHONPATH": str(ROOT), "LANGFUSE_HOST": ""}
    return subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", str(agent), "--benchmark", "random", "--matches", "2",
         "--timeout", "5", "--results-jsonl", str(tmp_path / "r.jsonl"), *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300,
    )


def test_the_cli_counts_fallbacks_per_seat_and_exits_cleanly(tmp_path):
    done = run_cli(tmp_path)
    assert done.returncode == 0, done.stderr
    records = [json.loads(line) for line in (tmp_path / "r.jsonl").read_text().splitlines()]
    assert len(records) == 2 and all(set(FALLBACK_FIELDS) <= set(r) for r in records)
    assert all(r["challenger_fallbacks"] > 0 and r["benchmark_fallbacks"] == 0 for r in records)
    assert "Fast-sim fallbacks, challenger" in done.stdout and "engine_failed" in done.stdout


def test_the_cli_stops_with_no_fallback_and_says_which_seat(tmp_path):
    done = run_cli(tmp_path, "--no-fallback")
    assert done.returncode == 2
    assert "--no-fallback" in done.stderr and "challenger seat" in done.stderr and "engine_failed" in done.stderr
    assert "BENCHMARK SCORECARD" not in done.stdout


@pytest.mark.skipif(not showdown_installed(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_the_local_engine_aborts_instead_of_dropping_the_battle(tmp_path):
    """The worker process's strict error must reach the parent: ``_play_index`` drops other exceptions."""
    done = run_cli(tmp_path, "--engine", "local", "--workers", "1", "--no-fallback")
    assert done.returncode == 2, done.stderr[-2000:]
    assert "challenger seat" in done.stderr and "engine_failed" in done.stderr


@pytest.mark.skipif(not showdown_installed(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_the_local_engine_writes_the_per_seat_fields(tmp_path):
    done = run_cli(tmp_path, "--engine", "local", "--workers", "1")
    assert done.returncode == 0, done.stderr[-2000:]
    records = [json.loads(line) for line in (tmp_path / "r.jsonl").read_text().splitlines()]
    assert len(records) == 2
    assert all(r["challenger_fallbacks"] > 0 and r["benchmark_fallbacks"] == 0 for r in records)
    assert all(r["challenger_fallback_reasons"] == {"engine_failed": r["challenger_fallbacks"]} for r in records)
