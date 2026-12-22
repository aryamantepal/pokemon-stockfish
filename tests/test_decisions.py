"""Decision-model agents (#224, #225): client, options, fallback, shared cap and the match driver. No test calls a model:
the transports are fakes, or the real ones pointed at a server on this machine."""

import gzip
import json
import multiprocessing
import os
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agents.decision.options import describe, ko_chance, option_keys
from agents.gemini_decision.agent import GeminiDecisionAgent
from agents.jev.agent import JevAgent
from agents.porimon.agent import PorimonAgent
from agents.pokechamp.fake_llm import FakeLLM
from arena import decision_match
from arena.decisions import DecisionClient, IllegalChoice
from arena.llm import BudgetExhausted, DailyBudget, LLMClient, LLMConfigError, LLMError, TotalBudget, TransientError
from pkmn_engine.action import Action
from pkmn_engine.showdown_sim import available
from test_porimon import move, position

ENV = {"TYPESAFE_API_KEY": "test-key", "GEMINI_API_KEY": "test-key"}
needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def reply(probabilities, model="jev-1.16.0", tokens=1000):
    best = max(probabilities, key=probabilities.get)
    return {"model": model, "answers": {"action": {"type": "choice", "choice": best, "confidence": 0.5, "probabilities": probabilities}},
            "usage": {"input_tokens": tokens, "output_tokens": 5}}


class Fake:
    """A transport that puts ``p`` on the option ``pick`` names, after raising ``errors``."""

    def __init__(self, pick=None, errors=(), data=None):
        self.pick, self.errors, self.data, self.payloads = pick, list(errors), data, []

    def __call__(self, url, headers, payload, timeout):
        self.payloads.append(payload)
        if self.errors:
            raise self.errors.pop(0)
        if self.data is not None:
            return self.data
        keys = list(payload["questions"]["action"]["criteria"])
        return reply({k: 0.9 if k == (self.pick or keys[0]) else 0.1 / len(keys) for k in keys})


def client(tmp_path, transport, provider="typesafe", model="jev-1.16.0", budget=None):
    return DecisionClient(provider, model, "Jev", transport=transport, env=ENV, log_dir=tmp_path / "logs", sleep=lambda s: None,
                          budget=budget or DailyBudget(tmp_path / "budget.json"))


def agent(tmp_path, transport, variant="annotated", **kwargs):
    a = JevAgent(client=client(tmp_path, transport, **kwargs), variant=variant)
    a.reset("b1")
    return a


def rows(tmp_path, event="decision"):
    lines = [json.loads(line) for f in (tmp_path / "logs").glob("*/*.jsonl") for line in f.read_text().splitlines()]
    return [r for r in lines if r.get("event") == event]


# --- options ---

def test_keys_are_unique_and_map_to_their_actions():
    state = position()
    state.active_pokemon.moves = [move("a", "ghost"), move("b", "ghost")]
    for m in state.active_pokemon.moves:
        m.name = "Hidden Power"
    legal = [Action.create_move("a"), Action.create_move("b"), Action.create_switch("clefable"), Action.create_switch("clefable")]
    assert option_keys(state, legal) == {"Move Hidden Power [a]": legal[0], "Move Hidden Power [b]": legal[1], "Switch to clefable": legal[2]}


def test_annotation_has_damage_effectiveness_speed_and_ko_chance():
    state = position(opp_hp=20)
    text = describe(state, Action.create_move("shadowball"))
    assert "2x effective" in text and "100% chance to KO now" in text and "you move first (300 vs 250)" in text
    assert "their best attack on you" in text
    assert "its best attack: moonblast" in describe(state, Action.create_switch("clefable"))


def test_a_tera_option_is_computed_with_the_tera_type():
    state = position()
    state.active_pokemon.tera_type = "normal"
    plain, tera = describe(state, Action.create_move("tackle")), describe(state, Action.create_move("tackle", terastallize=True))
    assert tera.startswith("become normal type first") and plain not in tera
    assert not state.active_pokemon.terastallized  # the state is not touched


def test_ko_chance_counts_rolls_and_accuracy():
    from pkmn_engine.damage_calc import AVG_ROLL, calculate_damage

    state = position()
    me, opp, ball = state.active_pokemon, state.opponent_active, state.active_pokemon.moves[0]
    top = calculate_damage(me, opp, ball) / AVG_ROLL
    assert ko_chance(me, replace(opp, current_hp=top * 0.925), ball, None) == 0.5  # rolls 93 to 100
    assert ko_chance(me, replace(opp, current_hp=1), replace(ball, accuracy=0.7), None) == pytest.approx(0.7)
    assert ko_chance(me, replace(opp, current_hp=top * 1.01), ball, None) == 0


# --- the agent ---

def test_bare_sends_porimons_facts_and_no_numbers_from_the_calculator(tmp_path):
    fake = Fake("Switch to clefable")
    a = agent(tmp_path, fake, "bare")
    state = position()
    assert a.choose_action(state) == Action.create_switch("clefable")
    sent = fake.payloads[0]
    assert set(sent["questions"]["action"]["criteria"].values()) == {None}
    text = json.dumps(sent, ensure_ascii=False)
    assert "Damage calculator" not in text and "KO in" not in text and "% of" not in text and "Speed:" not in text
    porimon = PorimonAgent(llm=FakeLLM(), memory_dir="off")
    porimon.memory.observe(state)
    assert porimon.prompt(state, state.get_legal_actions())[1]["content"].startswith(sent["state"] + "\n")


def test_the_variants_differ_only_in_the_descriptions(tmp_path):
    bare, annotated = Fake(), Fake()
    agent(tmp_path, bare, "bare").choose_action(position())
    agent(tmp_path, annotated, "annotated").choose_action(position())
    a, b = bare.payloads[0], annotated.payloads[0]
    assert all(b["questions"]["action"]["criteria"].values())
    b["questions"]["action"]["criteria"] = dict.fromkeys(b["questions"]["action"]["criteria"])
    assert a == b


def test_a_decision_is_logged_with_every_probability(tmp_path):
    a = agent(tmp_path, Fake("Move tackle", errors=[TransientError("HTTP 429")]))
    a.choose_action(position())
    (row,) = rows(tmp_path)
    assert set(row["probabilities"]) == set(row["options"]) and len(row["options"]) == 3
    assert (row["chosen"], row["played"], row["source"]) == ("Move tackle", "Move tackle", "model")
    assert row["model_reported"] == "jev-1.16.0" and row["input_tokens"] == 1000 and row["cost_usd"] == pytest.approx(0.042 / 1000)
    assert row["api_errors"] == ["HTTP 429"] and row["confidence"] == 0.5
    summary = a.llm_battle_summary("b1")
    assert summary["llm_calls"] == 1 and summary["llm_api_errors"] == 1 and summary["llm_fallback_decisions"] == 0


@pytest.mark.parametrize("fake, illegal, errors", [
    (Fake(errors=[LLMError("HTTP 422")]), 0, 1),
    (Fake(errors=[TransientError("HTTP 529")] * 7), 0, 7),
    (Fake(data=reply({"Move splash": 0.9, "Move tackle": 0.1})), 1, 0),
    (Fake(data=reply({"Move tackle": 1.0})), 0, 0),  # not every option scored
    (Fake(data={"answers": {}}), 0, 0),
    (Fake(data=reply({"Move tackle": float("nan")})), 0, 0),
])
def test_a_bad_answer_plays_a_counted_and_logged_fallback(tmp_path, fake, illegal, errors):
    a = agent(tmp_path, fake)
    state = position()
    assert a.choose_action(state) == a.fallback.choose_action(state)
    (row,) = rows(tmp_path)
    assert row["source"] == "fallback" and row["error"] and len(row["options"]) == 3 and len(row["api_errors"]) == errors
    summary = a.llm_battle_summary("b1")
    assert (summary["llm_fallback_decisions"], summary["llm_illegal_choices"], summary["llm_api_errors"]) == (1, illegal, errors)
    assert a.llm_battle_summary("b1")["llm_fallback_decisions"] == 0


def test_one_legal_action_needs_no_call(tmp_path):
    fake = Fake()
    state = position()
    state.active_pokemon.current_hp = 0
    assert agent(tmp_path, fake).choose_action(state) == Action.create_switch("clefable")
    assert not fake.payloads and rows(tmp_path)[0]["source"] == "only option"


def test_a_tie_goes_to_the_alphabetically_first_key(tmp_path):
    c = client(tmp_path, Fake(data=reply({"b": 0.5, "a": 0.5})))
    assert c.decide("s", "i", {"b": "", "a": ""}).choice == "a"
    with pytest.raises(IllegalChoice):
        client(tmp_path, Fake(data=reply({"z": 1.0}))).decide("s", "i", {"a": "", "b": ""})


def test_an_unreadable_answer_is_still_paid_for(tmp_path):
    budget = DailyBudget(tmp_path / "budget.json")
    with pytest.raises(LLMError):
        client(tmp_path, Fake(data={"usage": {"input_tokens": 1_000_000}}), budget=budget).decide("s", "i", {"a": "", "b": ""})
    assert budget.spent_usd == pytest.approx(0.042)


def test_settings_are_checked_at_start(monkeypatch, tmp_path):
    monkeypatch.setenv("DECISION_OPTIONS", "fancy")
    with pytest.raises(LLMConfigError):
        JevAgent(client=client(tmp_path, Fake()))
    monkeypatch.setenv("DECISION_OPTIONS", "bare")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    with pytest.raises(LLMConfigError):
        JevAgent()


# --- the real transports, against a server on this machine ---

@pytest.fixture
def server():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, dict(self.headers), body))
            status = statuses.pop(0) if statuses else 200
            keys = body["questions"]["action"]["criteria"]
            data = reply({k: 1 / len(keys) for k in keys})
            if "decisions" in self.path:
                del data["model"]
                data["usage"] = {"total_input_tokens": 70, "total_output_tokens": 0, "total_tokens": 70}
            out = json.dumps(data if status == 200 else {"error": {"code": status, "message": "busy"}}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):
            pass

    statuses = []
    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}", seen, statuses
    http.shutdown()


def test_jev_over_http(server, tmp_path):
    url, seen, statuses = server
    statuses.append(529)
    c = DecisionClient("typesafe", "jev-1.16.0", "Jev", env={**ENV, "TYPESAFE_BASE_URL": url + "/v1"}, sleep=lambda s: None,
                       log_dir=tmp_path, budget=DailyBudget(tmp_path / "b.json"))
    d = c.decide("state", "pick", {"b": "", "a": "text"})
    assert d.choice == "a" and d.model == "jev-1.16.0" and len(d.errors) == 1
    path, headers, body = seen[-1]
    assert path == "/v1/systemone" and headers["Authorization"] == "Bearer test-key"
    assert body["questions"]["action"]["criteria"] == {"a": "text", "b": None}


def test_gemini_through_the_sdk(server, tmp_path):
    pytest.importorskip("google.genai")
    url, seen, statuses = server
    statuses.append(429)
    c = DecisionClient("gemini", "gemini-decision-1", "GeminiDecision", env={**ENV, "GEMINI_BASE_URL": url}, sleep=lambda s: None,
                       log_dir=tmp_path, budget=DailyBudget(tmp_path / "b.json"))
    d = c.decide("state", "pick", {"b": "", "a": "text"})
    assert d.choice == "a" and d.model is None and d.input_tokens == 70 and len(d.errors) == 1
    assert len(seen) == 2  # the SDK did not retry on its own
    path, headers, body = seen[-1]
    assert path.split("?")[0] == "/v1beta/decisions" and body["model"] == "gemini-decision-1" and body["input"] == "state"
    assert body["questions"]["action"]["criteria"] == {"a": "text", "b": ""}
    statuses.append(400)
    with pytest.raises(LLMError) as e:
        c.decide("state", "pick", {"b": "", "a": ""})
    assert not isinstance(e.value, TransientError) and len(seen) == 3
    assert GeminiDecisionAgent(client=c, variant="bare").name == "GeminiDecision-bare"


# --- the shared cap ---

def _spend(path):
    budget = TotalBudget(path, 8.0)
    for _ in range(25):
        budget.add(0.01, 10)


def test_the_cap_is_shared_by_processes_and_later_runs(tmp_path):
    path = tmp_path / "total.json"
    running = TotalBudget(path, 1.0)
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_spend, args=(str(path),)) for _ in range(4)]
    [w.start() for w in workers]
    [w.join() for w in workers]
    assert running.exhausted() and running.spent_usd == pytest.approx(1.0)
    assert TotalBudget(path, 1.0).exhausted() and not TotalBudget(path, 8.0).exhausted()


def test_the_cap_refuses_calls_when_its_file_is_damaged_or_gone(tmp_path):
    path = tmp_path / "total.json"
    budget = TotalBudget(path, 8.0)
    budget.add(0.5, 1)
    path.unlink()
    assert budget.exhausted()
    path.write_text("{oops")
    broken = TotalBudget(path, 8.0)
    broken.add(0.1, 1)
    assert broken.exhausted() and path.read_text() == "{oops"  # never written over


def test_both_seats_use_the_cap_from_the_environment(tmp_path):
    env = {**ENV, "DEEPSEEK_API_KEY": "k", "ARENA_LLM_TOTAL_USD": "8", "ARENA_LLM_TOTAL_PATH": str(tmp_path / "t.json"),
           "ARENA_LLM_LOG_DIR": str(tmp_path)}
    porimon = LLMClient("deepseek", "deepseek-chat", "Porimon", env=env)
    jev = DecisionClient("typesafe", "jev-1.16.0", "Jev", env=env, transport=Fake())
    porimon.budget.add(8.0, 1)
    with pytest.raises(BudgetExhausted):
        jev.decide("s", "i", {"a": "", "b": ""})
    with pytest.raises(LLMConfigError):
        LLMClient("deepseek", "deepseek-chat", "x", env={**env, "ARENA_LLM_TOTAL_PATH": ""})


# --- the driver ---

def test_the_driver_only_estimates_without_allow_spend(tmp_path, capsys):
    out = tmp_path / "out"
    args = ["--provider", "jev", "--options", "bare", "--seed", "1", "--out", str(out), "--budget-file", str(tmp_path / "t.json")]
    assert decision_match.main(args) == 0
    assert "Nothing was called" in capsys.readouterr().out and not out.exists()
    with pytest.raises(SystemExit):
        decision_match.main([*args, "--max-usd", "0.01"])


FAKE_AGENT = """
from agents.jev.agent import JevAgent
from arena.decisions import DecisionClient

def transport(url, headers, payload, timeout):
    keys = list(payload["questions"]["action"]["criteria"])
    return {"model": "fake-1", "usage": {"input_tokens": TOKENS, "output_tokens": 0}, "answers": {"action": {
        "choice": keys[0], "confidence": 0.5, "probabilities": {k: 1.0 if k == keys[0] else 0.0 for k in keys}}}}

class FakeJev(JevAgent):
    def __init__(self):
        super().__init__(client=DecisionClient("typesafe", "jev-1.16.0", "Jev", transport=transport))
"""


@pytest.fixture
def configured(tmp_path, monkeypatch):
    for name in [*os.environ]:  # ``configure`` writes to os.environ: undone by monkeypatch
        if name.startswith("LANGFUSE_"):
            monkeypatch.delenv(name)
    for name in ("DECISION_MODEL_TYPESAFE", "DECISION_MODEL_GEMINI", "DECISION_OPTIONS", "PORIMON_PROVIDER", "PORIMON_MODEL", "PORIMON_TOOLS", "PORIMON_MEMORY_DIR",
                 "ARENA_LLM_TOTAL_USD", "ARENA_LLM_TOTAL_PATH", "ARENA_LLM_LOG_DIR"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    out = tmp_path / "out"
    out.mkdir()
    decision_match.configure("typesafe", "jev-1.16.0", "annotated", out, 8.0, tmp_path / "total.json")

    def write(tokens):
        path = tmp_path / "fake_agent.py"
        path.write_text(FAKE_AGENT.replace("TOKENS", str(tokens)))
        return str(path)

    return out, write


@needs_showdown
def test_two_decision_models_play_each_other_and_are_told_apart(configured, tmp_path):
    out, write = configured
    jev = write(1000)
    gemini = tmp_path / "fake_gemini.py"
    gemini.write_text(
        FAKE_AGENT.replace("TOKENS", "2000").replace("agents.jev.agent import JevAgent", "agents.gemini_decision.agent import GeminiDecisionAgent")
        .replace("FakeJev(JevAgent)", "FakeGemini(GeminiDecisionAgent)").replace('"typesafe", "jev-1.16.0", "Jev"', '"gemini", "gemini-decision-2", "Gemini"')
        .replace('"fake-1"', '"fake-2"'))
    os.environ["GEMINI_API_KEY"] = "test-key"
    try:
        summary = decision_match.play(str(gemini), jev, out=out, matches=2, seed=3, provider="gemini")
    finally:
        del os.environ["GEMINI_API_KEY"]
    with gzip.open(out / "decisions.jsonl.gz", "rt") as f:
        seats = {(d["index"], d["provider"], d["side"]) for d in map(json.loads, f)}
    assert seats == {(0, "gemini", "p1"), (0, "typesafe", "p2"), (1, "gemini", "p2"), (1, "typesafe", "p1")}
    assert summary["models_reported"] == ["fake-2"] and summary["benchmark_usd_per_battle"] > 0


def test_each_provider_has_its_own_model_setting(monkeypatch):
    from agents.gemini_decision.agent import GeminiDecisionAgent

    monkeypatch.setenv("TYPESAFE_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("DECISION_MODEL_GEMINI", "gemini-decision-1")
    assert GeminiDecisionAgent().client.model == "gemini-decision-1" and JevAgent().client.model == "jev-1.16.0"
    one = decision_match.estimate_usd("gemini", "gemini-decision-2", "bare", 10, "v0-heuristic")
    both = decision_match.estimate_usd("gemini", "gemini-decision-2", "bare", 10, decision_match.AGENTS["jev"][0])
    assert one["opponent_usd"] == 0 and both["opponent_usd"] > 0


@needs_showdown
def test_a_run_with_a_fake_model_writes_every_file(configured):
    out, write = configured
    fake = write(1000)
    summary = decision_match.play(fake, fake, out=out, matches=2, seed=3, workers=2)
    records = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert len(records) == 2 and summary["overall"]["battles"] == 2 and summary["p1"]["battles"] == summary["p2"]["battles"] == 1
    assert all(r["llm_calls"] and r["benchmark_llm_calls"] and not r["llm_fallback"] for r in records)
    assert summary["usd"] == pytest.approx(summary["usd_total_on_cap"], abs=1e-5) and summary["fallback_decisions"] == 0
    with gzip.open(out / "decisions.jsonl.gz", "rt") as f:
        decisions = [json.loads(line) for line in f]
    assert {d["seed"] for d in decisions} == {3} and summary["models_reported"] == ["fake-1"]
    assert sorted(p.name for p in (out / "replays").iterdir()) == [f"battle-gen9randombattlelongtimer-{i}.html" for i in (1, 2)]


@needs_showdown
def test_a_run_stops_at_the_cap(configured):
    out, write = configured
    summary = decision_match.play(write(100_000_000), "random", out=out, matches=6, seed=3)
    assert summary["stopped"].startswith("cap reached") and summary["overall"]["battles"] < 6
    assert summary["fallback_decisions"] > 0 and summary["usd_total_on_cap"] == pytest.approx(8.4)
