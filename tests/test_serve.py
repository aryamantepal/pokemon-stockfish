from types import SimpleNamespace

import pytest

from arena import serve


def battle(won, lost, opponent="Ash"):
    return SimpleNamespace(won=won, lost=lost, opponent_username=opponent, turn=12, battle_tag="battle-x-1")


def test_describe_result():
    assert serve.describe_result(battle(True, False), "Bot") == "Bot won vs Ash in 12 turns (battle-x-1)"
    assert serve.describe_result(battle(False, True), "Bot").startswith("Bot lost vs Ash")
    assert serve.describe_result(battle(None, None, opponent=None), "Bot").startswith("Bot tied vs ?")


def test_fixed_team_format_needs_team():
    with pytest.raises(SystemExit):
        serve.main(["--format", "gen9ou"])


def test_bad_server_address():
    with pytest.raises(SystemExit):
        serve.main(["--server", "host:abc"])
