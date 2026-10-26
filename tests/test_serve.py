from types import SimpleNamespace

import pytest

from arena import serve


def battle(won, lost, opponent="Ash"):
    return SimpleNamespace(won=won, lost=lost, opponent_username=opponent, turn=12, battle_tag="battle-x-1")


def test_result_record():
    record = serve.result_record(battle(True, False), "Bot")
    assert {k: record[k] for k in ("bot", "opponent", "outcome", "turns", "battle")} == {
        "bot": "Bot", "opponent": "Ash", "outcome": "won", "turns": 12, "battle": "battle-x-1"}
    assert record["time"].endswith("+00:00")
    assert serve.result_record(battle(False, True), "Bot")["outcome"] == "lost"
    tied = serve.result_record(battle(None, None, opponent=None), "Bot")
    assert (tied["outcome"], tied["opponent"]) == ("tied", "?")


def test_result_record_has_the_battle_clock():
    clock = {"timeouts": 2, "random_moves": 3, "max_decision_ms": 512.4, "forfeited": False}
    record = serve.result_record(battle(True, False), "Bot", clock)
    assert (record["timeouts"], record["random_moves"], record["max_decision_ms"]) == (2, 3, 512)
    assert serve.describe_result(record) == "Bot won vs Ash in 12 turns (battle-x-1), 2 missed deadlines, 1 other random move"
    clock.update(timeouts=1, random_moves=1, forfeited=True)
    record = serve.result_record(battle(False, True), "Bot", clock)
    assert serve.describe_result(record) == "Bot lost vs Ash in 12 turns (battle-x-1), 1 missed deadline, forfeited"
    unknown = serve.result_record(battle(True, False), "Bot")
    assert (unknown["timeouts"], unknown["random_moves"], unknown["max_decision_ms"], unknown["forfeited"]) == (0, 0, 0, False)


def test_describe_result():
    record = serve.result_record(battle(True, False), "Bot")
    assert serve.describe_result(record) == "Bot won vs Ash in 12 turns (battle-x-1)"


def test_fixed_team_format_needs_team():
    with pytest.raises(SystemExit):
        serve.main(["--format", "gen9ou"])


def test_bad_server_address():
    with pytest.raises(SystemExit):
        serve.main(["--server", "host:abc"])


@pytest.mark.parametrize("name", ["", "has space", "x" * 19, "bad!"])
def test_invalid_username(name):
    with pytest.raises(SystemExit):
        serve.main(["--username", name])


def test_unwritable_results_file():
    with pytest.raises(SystemExit):
        serve.main(["--results", "does/not/exist/results.jsonl"])


def test_missing_team_file():
    with pytest.raises(SystemExit):
        serve.main(["--format", "gen9ou", "--team", "does/not/exist.txt"])
