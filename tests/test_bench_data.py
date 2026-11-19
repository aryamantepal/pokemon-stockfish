"""Per-battle results, the decision log and dataset exporter, and the evaluation fit. No network, no cost."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import EVAL_WEIGHTS, SearchBot
from arena import llm
from arena.runner import (ArenaStatistics, TimedAgentWrapper, _summarize_records, battle_record, new_battle_clock,
                          print_scorecard, run_tournament)
from arena.sim import BattleSimulator, create_sample_team
from pkmn_engine.agent import BaseAgent
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState

ROOT = Path(__file__).resolve().parent.parent


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def read_lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def pokechamp(client):
    agent = PokeChampAgent(llm=client)
    agent._engine = DeterministicEngine(seed=1)
    return agent


def scripted_transport(fail=False):
    """The model: lists nothing on propose/predict (the agent then tries every legal action) and scores 0.6."""
    def transport(url, headers, payload, timeout):
        if fail:
            raise llm.LLMError("HTTP 400: no")
        text = "0.6" if "from 1 to 100" in payload["messages"][-1]["content"] else ""
        return {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
    return transport


def llm_client(tmp_path, transport):
    return llm.LLMClient(
        "deepseek", "deepseek-chat", "PokeChamp", env={"DEEPSEEK_API_KEY": "k"}, log_dir=tmp_path / "logs",
        budget=llm.DailyBudget(tmp_path / "budget.json", max_usd=0, max_tokens=0), transport=transport, sleep=lambda s: None,
    )


# --- Per-battle results ------------------------------------------------------


def test_results_jsonl_has_one_line_per_battle_on_the_fast_sim(tmp_path):
    out = tmp_path / "results.jsonl"
    stats = run_tournament(HeuristicBot("H"), HeuristicBot("Other"), matches=4, seed=3, results_jsonl=str(out))
    lines = read_lines(out)
    assert [r["battle_id"] for r in lines] == ["battle-1", "battle-2", "battle-3", "battle-4"]
    first = lines[0]
    assert first["challenger"] == "H" and first["benchmark"] == "Other" and first["format"] == "gen9randombattle"
    assert first["outcome"] in ("win", "loss", "draw") and first["turns"] > 0
    assert first["latency_max_ms"] >= first["latency_mean_ms"] > 0
    assert (first["timeouts"], first["random_moves"], first["agent_exceptions"]) == (0, 0, 0)
    assert "llm_fallback" not in first  # not an LLM agent
    assert sum(r["outcome"] == "win" for r in lines) == stats.challenger_wins
    assert stats.clean_matches == 4 and stats.clean_wins == stats.challenger_wins and stats.llm_fallback_battles is None


def test_results_file_is_replaced_at_the_start_of_a_run(tmp_path):
    out = tmp_path / "r.jsonl"
    out.write_text('{"stale": true}\n')
    run_tournament(HeuristicBot("H"), HeuristicBot("O"), matches=1, seed=1, results_jsonl=str(out))
    assert len(read_lines(out)) == 1 and "stale" not in read_lines(out)[0]


class Crashy(BaseAgent):
    def choose_action(self, state):
        raise ValueError("None > 0")


def test_agent_exceptions_are_counted_and_leave_the_clean_win_rate(tmp_path, capsys):
    out = tmp_path / "r.jsonl"
    stats = run_tournament(Crashy("Crashy"), HeuristicBot("O"), matches=2, seed=1, results_jsonl=str(out))
    lines = read_lines(out)
    assert all(r["agent_exceptions"] > 0 and r["random_moves"] > 0 for r in lines)
    assert stats.exception_battles == 2 and stats.clean_matches == 0 and stats.challenger_errors > 0
    print_scorecard(stats)
    shown = capsys.readouterr().out
    assert "Agent exceptions (battles)" in shown and "Clean Win Rate" in shown and "LLM fallback battles" in shown


def test_a_battle_the_challenger_never_played_is_marked_and_not_clean(capsys):
    """A hung reset or a crashed handler ends the battle before the challenger's first decision. That
    loss says nothing about the agent, so it must not count against its clean win rate."""
    wrapper = TimedAgentWrapper(HeuristicBot("H"))
    played = {**new_battle_clock(), "decisions": 12, "latency_total_ms": 120.0}
    records = [
        battle_record("battle-1", "gen9randombattle", wrapper, "O", "win", 20, played),
        battle_record("battle-2", "gen9randombattle", wrapper, "O", "loss", 1, new_battle_clock()),
    ]
    assert [r["unplayed"] for r in records] == [False, True]
    blank = ArenaStatistics(challenger_name="H", benchmark_name="O", total_matches=2, challenger_wins=1,
                            benchmark_wins=1, draws=0, avg_turns=10.5, avg_challenger_latency_ms=10.0,
                            challenger_timeouts=0)
    stats = _summarize_records(blank, records)
    assert stats.unplayed_battles == 1 and stats.clean_matches == 1 and stats.clean_wins == 1
    print_scorecard(stats)
    assert "Unplayed battles" in capsys.readouterr().out


def test_llm_battles_report_calls_tokens_and_cost(tmp_path):
    out = tmp_path / "r.jsonl"
    agent = pokechamp(llm_client(tmp_path, scripted_transport()))
    stats = run_tournament(agent, HeuristicBot("O"), matches=2, seed=2, timeout_seconds=20, results_jsonl=str(out))
    for record in read_lines(out):
        assert record["llm_fallback"] is False and record["llm_fallback_reason"] is None
        assert record["llm_calls"] > 0
        assert record["llm_prompt_tokens"] == 100 * record["llm_calls"]
        assert record["llm_completion_tokens"] == 10 * record["llm_calls"]
        assert record["llm_cost_usd"] > 0
    assert stats.llm_fallback_battles == 0 and stats.clean_matches == 2


def test_a_battle_played_on_the_fallback_is_marked_and_not_clean(tmp_path, capsys):
    out = tmp_path / "r.jsonl"
    agent = pokechamp(llm_client(tmp_path, scripted_transport(fail=True)))
    stats = run_tournament(agent, HeuristicBot("O"), matches=2, seed=2, timeout_seconds=20, results_jsonl=str(out))
    for record in read_lines(out):
        assert record["llm_fallback"] is True and "HTTP 400" in record["llm_fallback_reason"]
    assert stats.llm_fallback_battles == 2 and stats.clean_matches == 0
    print_scorecard(stats)
    assert "LLM fallback battles" in capsys.readouterr().out


def test_cli_writes_results_jsonl(tmp_path):
    out = tmp_path / "cli.jsonl"
    result = subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", "v0-heuristic", "--benchmark", "random",
         "--matches", "2", "--seed", "1", "--results-jsonl", str(out)],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert len(read_lines(out)) == 2
    assert "Clean Win Rate" in result.stdout


# --- Decision log ------------------------------------------------------------


def test_llm_client_log_event_shares_the_battle_file(tmp_path):
    client = llm_client(tmp_path, scripted_transport())
    client.start_battle("b1")
    client.chat([{"role": "user", "content": "hi"}], meta={"role": "propose", "turn": 1})
    client.log_event("decision", {"turn": 1, "chosen": "move:x"})
    lines = read_lines(next((tmp_path / "logs").glob("*/b1.jsonl")))
    assert [bool(line.get("event")) for line in lines] == [False, True]
    assert lines[1]["event"] == "decision" and lines[1]["battle"] == "b1" and lines[1]["agent"] == "PokeChamp"
    assert client.pop_usage("b1")["calls"] == 1 and client.pop_usage("b1")["calls"] == 0


def sample_state(turn=3):
    team1, team2 = create_sample_team("P1"), create_sample_team("P2")
    return BattleState("b1", turn, team1[0], team1, team2[0], [team2[0]], BattleField(), can_terastallize=True)


def test_pokechamp_logs_a_decision_with_candidate_values():
    fake = FakeLLM(lambda messages: "0.5" if "from 1 to 100" in messages[-1]["content"] else "")
    agent = PokeChampAgent(llm=fake)
    agent._engine = DeterministicEngine(seed=1)
    agent.reset("b1")
    state = sample_state()
    action = agent.choose_action(state)
    (event,) = fake.events
    assert event["event"] == "decision" and event["turn"] == 3 and event["forced_switch"] is False
    assert event["chosen"].split(":")[1].split("+")[0] == action.choice
    assert event["candidates"] and all(isinstance(c["value"], float) for c in event["candidates"])
    assert event["replies"]
    assert set(event["eval_components"]) == set(EVAL_WEIGHTS)


def test_pokechamp_logs_a_forced_switch():
    fake = FakeLLM(lambda messages: "")
    agent = PokeChampAgent(llm=fake)
    agent.reset("b1")
    state = sample_state()
    state.active_pokemon.current_hp = 0
    state.force_switch = True
    state.active_pokemon = None
    agent.choose_action(state)
    (event,) = fake.events
    assert event["forced_switch"] is True and event["chosen"].startswith("switch:")
    assert event["eval_components"] is None


# --- Exporter ----------------------------------------------------------------


def write_log(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))


def call(role, turn, response, user="pos"):
    return {"agent": "PokeChamp", "model": "m", "battle": "b1", "meta": {"role": role, "turn": turn},
            "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": f"{user} t{turn}"}],
            "response": response}


def decision(turn, **extra):
    return {"event": "decision", "agent": "PokeChamp", "model": "m", "battle": "b1", "turn": turn,
            "chosen": "move:tackle", "forced_switch": False,
            "candidates": [{"action": "move:tackle", "value": 0.4}], "replies": ["move:psychic"],
            "eval_components": {"material": 1.0, "boosts": 0.0, "hazards": 0.0, "matchup": 0.5}, **extra}


@pytest.fixture
def fixture_files(tmp_path):
    logs = tmp_path / "logs"
    write_log(logs / "2026-11-17" / "b1.jsonl", [
        call("propose", 1, "1. tackle"), call("predict", 1, "1. psychic"),
        call("evaluate", 2, "0.7"), call("evaluate", 2, "0.3"), decision(1),
        call("propose", 2, "x"), call("evaluate", 3, "0.55"), decision(2),
    ])
    write_log(logs / "2026-11-17" / "b2.jsonl", [dict(call("propose", 1, "x"), battle="b2"), dict(decision(1), battle="b2")])
    write_log(logs / "2026-11-17" / "b3.jsonl", [dict(decision(1), battle="b3")])
    write_log(logs / "budget-PokeChamp.jsonl", [{"date": "x"}])
    results = tmp_path / "results.jsonl"
    write_log(results, [
        {"battle_id": "b1", "challenger": "PokeChamp", "outcome": "win"},
        {"battle_id": "b2", "challenger": "PokeChamp", "outcome": "loss", "llm_fallback": True},
    ])  # b3 has no result
    return logs, results


def test_export_joins_decisions_with_outcomes(fixture_files, tmp_path):
    export = load_script("export_decisions")
    logs, results = fixture_files
    rows = export.export(logs, export.load_results(results))
    assert [(r["battle_id"], r["turn"]) for r in rows] == [("b1", 1), ("b1", 2)]  # b2 fell back, b3 has no result
    one, two = rows
    assert one["position"] == "pos t1" and one["outcome"] == "win" and one["score"] == 1.0
    assert one["leaf_scores"] == [{"turn": 2, "score": 0.7}, {"turn": 2, "score": 0.3}]
    assert two["leaf_scores"] == [{"turn": 3, "score": 0.55}]
    assert one["candidates"] == [{"action": "move:tackle", "value": 0.4}] and one["chosen"] == "move:tackle"
    assert one["agent"] == "PokeChamp" and one["model"] == "m"
    kept = export.export(logs, export.load_results(results), include_fallback=True)
    assert {r["battle_id"] for r in kept} == {"b1", "b2"}


def test_export_writes_jsonl_and_csv(fixture_files, tmp_path):
    export = load_script("export_decisions")
    logs, results = fixture_files
    assert export.main(["--results-jsonl", str(results), "--logs-dir", str(logs), "--out", str(tmp_path / "d.jsonl")]) == 0
    assert len(read_lines(tmp_path / "d.jsonl")) == 2
    export.main(["--results-jsonl", str(results), "--logs-dir", str(logs), "--out", str(tmp_path / "d.csv")])
    import csv
    rows = list(csv.DictReader(open(tmp_path / "d.csv")))
    assert len(rows) == 2 and json.loads(rows[0]["candidates"])[0]["value"] == 0.4 and rows[0]["outcome"] == "win"


# --- Evaluation components and the fit -----------------------------------------


def test_evaluation_components_weighted_sum_is_evaluate_state():
    bot = SearchBot(engine=DeterministicEngine(seed=1))
    state = sample_state()
    state.field.side_conditions["stealthrock"] = 1
    state.team[1].current_hp = 100
    state.active_pokemon.boosts["atk"] = 2
    opp = bot._opponent_view(state)
    components = bot.evaluation_components(state, opp)
    assert set(components) == {"material", "boosts", "hazards", "matchup"}
    assert components["hazards"] != 0 and components["boosts"] != 0
    assert bot.evaluate_state(state, opp) == pytest.approx(sum(EVAL_WEIGHTS[k] * v for k, v in components.items()))


def test_fit_recovers_weights_from_synthetic_outcomes():
    fit = load_script("fit_evaluation")
    rng = np.random.default_rng(0)
    true = np.array([0.8, 0.3, 0.2, -0.5])
    X = rng.normal(size=(4000, 4))
    y = (rng.random(4000) < 1 / (1 + np.exp(-X @ true))).astype(float)
    w = fit.fit_logistic(X, y)
    assert np.allclose(w, true, atol=0.15)

    positions = fit.Positions()
    for i, (row, label) in enumerate(zip(X, y)):
        positions.add(dict(zip(fit.NAMES, row)), label, f"g{i // 20}")
    report = fit.evaluate(positions)
    assert report["fitted"]["log_loss"] < report["constant"]["log_loss"]
    assert report["battles"]["held_out"] > 0
    assert "fitted" in fit.format_report(report)


def test_fit_selfplay_runs_on_the_fast_sim(tmp_path, capsys):
    fit = load_script("fit_evaluation")
    out = tmp_path / "w.json"
    assert fit.main(["--selfplay", "6", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["positions"]["train"] > 0 and report["positions"]["held_out"] > 0
    assert set(report["fitted"]["weights"]) == set(EVAL_WEIGHTS)
    assert "log-loss" in capsys.readouterr().out


def test_pipeline_from_battles_to_fit(tmp_path):
    """Battles with a logging agent, the exported dataset, then the fit reads it."""
    export, fit = load_script("export_decisions"), load_script("fit_evaluation")
    agent = pokechamp(llm_client(tmp_path, scripted_transport()))
    results = tmp_path / "r.jsonl"
    run_tournament(agent, HeuristicBot("O"), matches=4, seed=5, timeout_seconds=20, results_jsonl=str(results))
    dataset = tmp_path / "d.jsonl"
    export.main(["--results-jsonl", str(results), "--logs-dir", str(tmp_path / "logs"), "--out", str(dataset)])
    rows = read_lines(dataset)
    assert rows and all(r["position"] and r["eval_components"] and r["leaf_scores"] for r in rows if not r["forced_switch"])
    positions = fit.Positions()
    assert fit.load_dataset(dataset, positions) > 0


def test_export_survives_records_without_a_turn(tmp_path):
    export = load_script("export_decisions")
    logs = tmp_path / "logs"
    no_turn = call("evaluate", None, "0.6")
    write_log(logs / "2026-11-17" / "b1.jsonl", [call("propose", 1, "1. tackle"), no_turn, decision(1), decision(None)])
    results = tmp_path / "results.jsonl"
    write_log(results, [{"battle_id": "b1", "challenger": "PokeChamp", "outcome": "win"}])
    rows = export.export(logs, export.load_results(results))
    assert [r["turn"] for r in rows] == [1, None]
