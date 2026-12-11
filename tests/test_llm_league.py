"""The LLM League runner, its mock model, its standard player and the cost table.

Nothing here calls a model or needs a key: the paid paths are checked up to the point where they would call.
"""

import dataclasses
import json
import math
import os

import pytest

from agents.llm_player.agent import LLMPlayer, parse_spec
from agents.v0_heuristic.agent import HeuristicBot
from arena import llm, llm_league
from arena.llm_mock import REPLY_CHARS, TOKENIZERS, MockTransport, mock_client
from arena.runner import load_agent_from_path
from tests.test_porimon import position

KEYS = [p.key_variable for p in llm.PROVIDERS.values() if p.key_variable]


@pytest.fixture
def no_network(monkeypatch, tmp_path):
    """No key in the environment, a cwd with nothing in it, and any HTTP attempt fails the test."""
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)

    def refuse(*args, **kwargs):
        raise AssertionError("a dry run tried to reach a provider")

    monkeypatch.setattr(llm, "urllib_transport", refuse)
    monkeypatch.setattr(llm.urllib.request, "urlopen", refuse)
    monkeypatch.setattr(llm, "AnthropicTransport", refuse)


# --- the mock model ---


def test_mock_reply_names_the_set_action_and_counts_tokens_by_measured_ratio():
    transport = MockTransport(TOKENIZERS["deepseek"])
    transport.answer = 3
    payload = {"messages": [{"role": "system", "content": "s" * 100}, {"role": "user", "content": "u" * 2000}]}
    reply = transport("unused", {}, payload, 1.0)
    text = reply["choices"][0]["message"]["content"]
    assert json.loads(text)["action"] == 3 and len(text) == REPLY_CHARS
    assert reply["usage"] == {"prompt_tokens": math.ceil(2100 / 3.02), "completion_tokens": math.ceil(REPLY_CHARS / 3.58)}
    assert transport.calls == 1 and MockTransport.offline


def test_mock_client_reads_no_key_and_prices_as_the_model(no_network, tmp_path):
    client = mock_client("anthropic", "claude-opus-5-5", "Opus (mock)", env={"ARENA_LLM_LOG_DIR": str(tmp_path / "logs")})
    result = client.chat([{"role": "user", "content": "x" * 4000}])
    tokens = TOKENIZERS["anthropic"]
    assert result.prompt_tokens == math.ceil(4000 / tokens.prompt_chars)
    assert result.cost_usd == pytest.approx(llm.price_for("anthropic", "claude-opus-5-5").cost(result.prompt_tokens, result.completion_tokens))
    assert client._key == "" and not client.tracer.enabled
    # its projected spend has its own uncapped budget, never a real agent's
    assert client.budget.path == tmp_path / "logs" / "mock-budget.json" and (client.budget.max_usd, client.budget.max_tokens) == (0, 0)
    assert not (tmp_path / "logs" / "budget-Opus__mock_.json").exists()


def test_mock_client_refuses_a_provider_with_no_measured_tokenizer(no_network):
    with pytest.raises(llm.LLMConfigError, match="no measured tokenizer"):
        mock_client("nvidia", "anything", "A")
    with pytest.raises(llm.LLMConfigError, match="no price"):
        mock_client("deepseek", "deepseek-v9-ultra", "A")


def test_a_real_client_still_needs_its_key(no_network, tmp_path):
    with pytest.raises(llm.LLMConfigError, match="ANTHROPIC_API_KEY"):
        llm.LLMClient("anthropic", "claude-haiku-5-5", "A", env={}, log_dir=tmp_path)


def test_clients_that_name_one_budget_file_share_its_cap(tmp_path):
    env = {"DEEPSEEK_API_KEY": "k", "ARENA_LLM_BUDGET_FILE": str(tmp_path / "shared.json"), "ARENA_LLM_DAILY_USD": "1", "ARENA_LLM_DAILY_TOKENS": "0"}
    transport = lambda *a: {"choices": [{"message": {"content": "1"}}], "usage": {"prompt_tokens": 2_000_000, "completion_tokens": 0}}  # $0.60
    first = llm.LLMClient("deepseek", "deepseek-chat", "A", env=env, log_dir=tmp_path, transport=transport, tracer=llm.NullTracer())
    second = llm.LLMClient("deepseek", "deepseek-flash", "B", env=env, log_dir=tmp_path, transport=transport, tracer=llm.NullTracer())
    first.chat([])
    second.chat([])  # $1.20 together: over the shared $1
    with pytest.raises(llm.BudgetExhausted):
        first.chat([])


# --- the player ---


def test_mock_player_plays_heuristicbots_choice_through_one_priced_call(no_network, tmp_path):
    player = LLMPlayer("mistral", "mistral-small-latest", mock=True)
    player.reset("b1")
    state = position()
    expected = HeuristicBot().choose_action(state)
    assert player.choose_action(state) == expected and not player.fallback_used
    assert player.mock.calls == 1
    usage = player.llm_battle_summary("b1")
    assert usage["llm_calls"] == 1 and usage["llm_prompt_tokens"] > 300 and usage["llm_cost_usd"] > 0
    assert player.name == "mistral-small-latest (mock)" and player.store is None and not player.reflect


def test_mock_player_makes_no_call_for_a_single_legal_action(no_network):
    player = LLMPlayer("deepseek", "deepseek-chat", mock=True)
    player.reset("b1")
    state = position()
    state = dataclasses.replace(state, team=[state.active_pokemon], available_actions=None)
    state.active_pokemon.moves = state.active_pokemon.moves[:1]
    assert player.choose_action(state) == state.get_legal_actions()[0] and player.mock.calls == 0


def test_the_loader_builds_players_from_a_spec(no_network):
    mock = load_agent_from_path("llm-mock:anthropic/claude-haiku-5-5")
    assert isinstance(mock, LLMPlayer) and mock.mock is not None and mock.llm.model == "claude-haiku-5-5"
    with pytest.raises(llm.LLMConfigError, match="DEEPSEEK_API_KEY"):
        load_agent_from_path("llm:deepseek/deepseek-chat")
    with pytest.raises(ValueError, match="provider"):
        parse_spec("deepseek-chat")


# --- the league runner ---


def fake_play(seen):
    def play(challenger, opponent, battles, results, battle_format, timeout, workers):
        seen.append((challenger, opponent, battles, battle_format, timeout,
                     {k: os.environ.get(k) for k in [*KEYS, "ARENA_LLM_BUDGET_FILE", "ARENA_LLM_DAILY_USD", "LANGFUSE_HOST"]}))
        with open(results, "w") as f:
            f.write(json.dumps(record()) + "\n")
    return play


def record(turns=20, calls=24, prompt=30_000, completion=2_000, usd=0.01, fallback=False):
    return {"turns": turns, "llm_calls": calls, "llm_prompt_tokens": prompt, "llm_completion_tokens": completion,
            "llm_cost_usd": usd, "llm_fallback": fallback, "unplayed": False, "outcome": "win"}


def test_a_dry_run_plays_every_pair_with_no_key_in_reach(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret")
    seen = []
    pairs = llm_league.run_league(["deepseek/deepseek-chat", "anthropic/claude-opus-5-5"], ["random", "v1-search"], 3,
                                  tmp_path / "run", mock=True, play=fake_play(seen))
    assert [(s[0], s[1]) for s in seen] == [("llm-mock:deepseek/deepseek-chat", "random"), ("llm-mock:deepseek/deepseek-chat", "v1-search"),
                                            ("llm-mock:anthropic/claude-opus-5-5", "random"), ("llm-mock:anthropic/claude-opus-5-5", "v1-search")]
    assert all(s[2:5] == (3, "gen9randombattlelongtimer", 300.0) for s in seen)
    assert all(all(s[5][k] is None for k in KEYS) for s in seen)  # every key removed while battles run
    assert all(s[5]["ARENA_LLM_BUDGET_FILE"] is None and s[5]["LANGFUSE_HOST"] == "" for s in seen)
    assert os.environ["DEEPSEEK_API_KEY"] == "secret"  # and put back afterwards
    manifest = json.loads((tmp_path / "run" / "league.json").read_text())
    assert manifest["mock"] and manifest["pairs"] == pairs and len(pairs) == 4


def test_a_paid_run_needs_a_cap_and_every_key_up_front(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    seen = []
    with pytest.raises(ValueError, match="dollar cap"):
        llm_league.run_league(["deepseek/deepseek-chat"], ["random"], 1, tmp_path / "a", mock=False, play=fake_play(seen))
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        llm_league.run_league(["deepseek/deepseek-chat", "anthropic/claude-haiku-5-5"], ["random"], 1, tmp_path / "b",
                              mock=False, max_usd=1, play=fake_play(seen))
    with pytest.raises(llm.LLMConfigError, match="no price"):
        llm_league.run_league(["deepseek/deepseek-v9-ultra"], ["random"], 1, tmp_path / "c", mock=True, play=fake_play(seen))
    assert seen == []  # none of them started a battle


def test_a_paid_run_shares_one_cap_and_stops_once_it_is_spent(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k")
    log_dir = tmp_path / "logs"
    seen = []

    def spend(*args):
        fake_play(seen)(*args)
        llm.DailyBudget(log_dir / "budget.json", max_usd=2, max_tokens=0).add(2.5, 1000)  # this pair overspends

    pairs = llm_league.run_league(["deepseek/deepseek-chat", "deepseek/deepseek-flash"], ["random", "max-power"], 2,
                                  tmp_path / "run", mock=False, max_usd=2, log_dir=log_dir, play=spend)
    assert len(seen) == 1 and len(pairs) == 1
    env = seen[0][5]
    assert seen[0][0] == "llm:deepseek/deepseek-chat" and env["DEEPSEEK_API_KEY"] == "k"
    assert env["ARENA_LLM_BUDGET_FILE"] == str(log_dir / "budget.json") and env["ARENA_LLM_DAILY_USD"] == "2"


def test_the_cli_refuses_a_paid_run_without_a_cap(tmp_path, capsys):
    with pytest.raises(SystemExit):
        llm_league.main(["run", "--out", str(tmp_path / "x"), "--players", "deepseek/deepseek-chat"])
    assert "--max-usd" in capsys.readouterr().err


# --- the cost table ---


def write_run(folder, rows):
    folder.mkdir()
    pairs = []
    for player, opponent, records in rows:
        file = llm_league.pair_file(player, opponent)
        (folder / file).write_text("".join(json.dumps(r) + "\n" for r in records))
        pairs.append({"player": player, "opponent": opponent, "file": file})
    players = list(dict.fromkeys(p for p, _, _ in rows))
    (folder / "league.json").write_text(json.dumps({"mock": True, "format": "gen9randombattlelongtimer", "players": players, "pairs": pairs}))


def test_cost_table_pools_in_reference_tokens_and_projects_each_model(tmp_path):
    ratio = TOKENIZERS["deepseek"].prompt_chars / TOKENIZERS["anthropic"].prompt_chars
    reply_ratio = TOKENIZERS["deepseek"].reply_chars / TOKENIZERS["anthropic"].reply_chars
    write_run(tmp_path / "run", [
        ("deepseek/deepseek-chat", "v0-heuristic", [record(prompt=30_000, completion=2_000), record(fallback=True, prompt=5)]),
        # the same text counted by Claude's tokenizer: the pool must see 30,000 and 2,000 again
        ("anthropic/claude-haiku-5-5", "v0-heuristic", [record(prompt=round(30_000 * ratio), completion=round(2_000 * reply_ratio))]),
        ("deepseek/deepseek-chat", "v1-search", [record(turns=30, calls=36, prompt=45_000, completion=3_000)]),
    ])
    text, data = llm_league.cost_report(tmp_path / "run", league_battles=10)
    assert data["battles"] == 3 and data["skipped"] == 1
    alakazam, mewtwo = data["opponents"]
    assert alakazam["name"] == "Alakazam" and alakazam["tokens_per_battle"] == pytest.approx(32_000, rel=1e-3)
    assert alakazam["tokens_per_turn"] == pytest.approx(1_600, rel=1e-3) and alakazam["prompt_tokens_per_call"] == pytest.approx(1_250, rel=1e-3)
    assert mewtwo["tokens_per_battle"] == pytest.approx(48_000)
    deepseek, haiku = data["models"]
    price = llm.price_for("deepseek", "deepseek-chat")
    assert deepseek["usd_per_battle"] == pytest.approx(price.cost(35_000, 7_000 / 3), rel=1e-3)
    assert deepseek["usd_league"] == pytest.approx(10 * (price.cost(30_000, 2_000) + price.cost(45_000, 3_000)), rel=1e-3)
    assert haiku["tokens_per_battle"] == pytest.approx(35_000 * ratio + 7_000 / 3 * reply_ratio, rel=1e-3)
    assert data["league_usd_all_models"] == pytest.approx(deepseek["usd_league"] + haiku["usd_league"])
    assert "| Alakazam | 2 |" in text and "40 battles" in text  # 2 models x 2 opponents x 10
