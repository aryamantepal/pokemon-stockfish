import logging
from types import SimpleNamespace

import pytest
from poke_env.battle import Battle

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


def test_result_record_names_the_format_only_when_given():
    plain = serve.result_record(battle(True, False), "Bot")
    assert "format" not in plain
    record = serve.result_record(battle(True, False), "BotLong", battle_format="gen9randombattlelongtimer")
    assert record.pop("format") == "gen9randombattlelongtimer"
    assert record.keys() == plain.keys()


@pytest.mark.parametrize("argv, expected", [
    (["--agent", "Mewtwo", "--username", "Mewtwo"], "gen9randombattle"),
    (["--agent", "Mewtwo2", "--username", "Mewtwo2"], "gen9randombattle"),
    (["--agent", "MewtwoLong", "--username", "MewtwoLong"], "gen9randombattlelongtimer"),
    (["--agent", "v0-heuristic", "--username", "AlakazamLong2"], "gen9randombattlelongtimer"),
    (["--agent", "v0-heuristic", "--username", "AlakazamLong", "--format", "gen9randombattle"], "gen9randombattle"),
    (["--agent", "v0-heuristic", "--username", "Alakazam", "--format", "gen9randombattlelongtimer"], "gen9randombattlelongtimer"),
    (["--agent", "v0-heuristic", "--username", "AshBot"], "gen9randombattle"),
    (["--agent", "MewtwoLong", "--username", "AshBot"], "gen9randombattle"),
    (["--agent", "MewtwoLong"], "gen9randombattle"),  # logs in as the agent's own name, Stub
])
def test_served_format(monkeypatch, argv, expected):
    served = {}

    async def fake_serve(agent, username, battle_format, *args):
        served["format"] = battle_format

    monkeypatch.setattr(serve, "serve", fake_serve)
    monkeypatch.setattr(serve, "load_agent_from_path", lambda spec: SimpleNamespace(name="Stub"))
    serve.main(argv)
    assert served["format"] == expected


@pytest.mark.parametrize("argv, expected", [
    (["--agent", "Mewtwo", "--username", "Mewtwo"], 0.5),
    (["--agent", "Arceus", "--username", "Arceus"], 10.0),
    (["--agent", "Arceus", "--username", "ArceusLong"], 10.0),
    (["--agent", "Arceus", "--username", "Arceus", "--timeout", "3"], 3.0),
    (["--agent", "Mewtwo", "--username", "Mewtwo", "--timeout", "60"], 60.0),
    (["--agent", "v0-heuristic", "--username", "AshBot"], 0.5),
])
def test_served_decision_timeout(monkeypatch, argv, expected):
    served = {}

    async def fake_serve(agent, username, battle_format, team, host, port, max_battles, timeout, *args):
        served["timeout"] = timeout

    monkeypatch.setattr(serve, "serve", fake_serve)
    monkeypatch.setattr(serve, "load_agent_from_path", lambda spec: SimpleNamespace(name="Stub"))
    serve.main(argv)
    assert served["timeout"] == expected


def finished_battle(tag="battle-gen9randombattle-42", opponent="Ash"):
    log = [
        ["", "player", "p1", "Alakazam", "1"],
        ["", "player", "p2", opponent, "2"],
        ["", "c", opponent, "hello there"],
        ["", "c:", "1700000000", opponent, "hello again"],
        ["", "chat", opponent, "old style"],
        ["", "raw", "<b>raw</b>"],
        ["", "html", "<i>html</i>"],
        ["", "uhtml", "box", "<u>x</u>"],
        ["", "move", "p1a: Alakazam", "Psychic", "p2a: Pikachu"],
        ["", "win", "Alakazam"],
    ]
    battle = Battle(tag, "Alakazam", logging.getLogger("test"), gen=9)
    battle._replay_data = log
    battle._opponent_username = opponent
    return battle


def test_result_record_has_the_replay_only_when_there_is_one():
    plain = serve.result_record(battle(True, False), "Bot")
    assert "replay" not in plain
    record = serve.result_record(battle(True, False), "Bot", replay="/replays/battle-x-1.html")
    assert record.pop("replay") == "/replays/battle-x-1.html"
    assert record.keys() == plain.keys()


def test_write_replay_saves_a_page_without_player_text(tmp_path):
    played = finished_battle()
    url = serve.write_replay(played, str(tmp_path))
    assert url == "/replays/battle-gen9randombattle-42.html"
    page = (tmp_path / "battle-gen9randombattle-42.html").read_text(encoding="utf-8")
    assert "|move|p1a: Alakazam|Psychic|p2a: Pikachu" in page and "|win|Alakazam" in page
    for text in ("|c|", "|c:|", "|chat|", "|raw|", "|html|", "|uhtml|", "hello", "old style", "<b>raw"):
        assert text not in page
    assert len(played._replay_data) == 10  # the battle keeps its own log


def test_write_replay_escapes_markup_in_names(tmp_path):
    played = finished_battle(opponent="</script><b>x")
    played._replay_data[1][3] = "</script><b>x"
    serve.write_replay(played, str(tmp_path))
    page = (tmp_path / "battle-gen9randombattle-42.html").read_text(encoding="utf-8")
    assert "</script><b>" not in page
    assert "&lt;/script&gt;&lt;b&gt;x vs. Alakazam" in page and "<\\/script><b>x" in page


def test_replay_page_links_back_to_the_arena(tmp_path):
    serve.write_replay(finished_battle(), str(tmp_path))
    page = (tmp_path / "battle-gen9randombattle-42.html").read_text(encoding="utf-8")
    assert '<a href="/">Pokémon Stockfish Arena</a>' in page and "Ash vs. Alakazam" in page


def test_write_replay_keeps_an_existing_page(tmp_path):
    (tmp_path / "battle-gen9randombattle-42.html").write_text("older battle", encoding="utf-8")
    with pytest.raises(FileExistsError):
        serve.write_replay(finished_battle(), str(tmp_path))
    assert (tmp_path / "battle-gen9randombattle-42.html").read_text(encoding="utf-8") == "older battle"


@pytest.mark.parametrize("tag", ["../evil", "battle/x", "Battle-X", "battle x", "", "battle-x\n.html"])
def test_write_replay_refuses_unsafe_names(tmp_path, tag):
    with pytest.raises(ValueError):
        serve.write_replay(finished_battle(tag=tag), str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_describe_result():
    record = serve.result_record(battle(True, False), "Bot")
    assert serve.describe_result(record) == "Bot won vs Ash in 12 turns (battle-x-1)"


def test_fixed_team_format_needs_team():
    # gen9ou has a pool in arena/teams/gen9ou/; a format with none needs --team
    with pytest.raises(SystemExit):
        serve.main(["--format", "gen9uu"])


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


def test_result_record_names_the_team_only_when_given():
    assert "team" not in serve.result_record(battle(True, False), "Bot")
    assert serve.result_record(battle(True, False), "BotOU", battle_format="gen9ou", team="stall")["team"] == "stall"


def test_gen9ou_serves_its_pool_by_default_and_a_directory_on_request(monkeypatch, tmp_path):
    seen = {}

    async def fake_serve(*args):
        seen["args"] = args

    monkeypatch.setattr(serve, "serve", fake_serve)
    serve.main(["--agent", "random", "--username", "MagikarpOU"])
    args = seen["args"]
    assert args[2] == "gen9ou" and args[3] is None  # the format, and no single team
    assert sorted(args[-1]) == ["balance", "offense", "stall"]

    (tmp_path / "only.txt").write_text("Great Tusk @ Leftovers\n- Earthquake\n", encoding="utf-8")
    serve.main(["--agent", "random", "--username", "MagikarpOU", "--team", str(tmp_path)])
    assert list(seen["args"][-1]) == ["only"]

    serve.main(["--agent", "random", "--username", "Magikarp"])  # Random Battle has no pool
    assert seen["args"][-1] is None
