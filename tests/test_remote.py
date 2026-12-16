import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from arena import remote
from arena.remote_agents import REMOTE_AGENTS, find_remote_agent, secret_variable

ROOT = Path(__file__).parents[1]
SECRET = "0123456789abcdef0123456789abcdef"


def test_login_proof_matches_the_server():
    # The same vector is asserted in tests/arena_guard_check.js against deploy/arena-guard.js
    assert remote.login_proof(SECRET, "c0ffee", "pokechamp") == (
        "arena:44abf764f1d01ba2d14c3d87f6cda8d068b4875b9218c192f0c571efff4fc273")


def test_login_proof_is_bound_to_the_connection_and_the_name():
    proof = remote.login_proof(SECRET, "c0ffee", "pokechamp")
    assert remote.login_proof(SECRET, "other", "pokechamp") != proof
    assert remote.login_proof(SECRET, "c0ffee", "pokechamp2") != proof
    assert remote.login_proof("x" * 32, "c0ffee", "pokechamp") != proof
    assert SECRET not in proof


class FakeClient:
    username = "PokeChamp"
    _avatar = None

    def __init__(self):
        self.sent = []

    async def send_message(self, message, room="", message_2=None):
        self.sent.append((room, message))

    async def _handle_message(self, message):
        pass


def test_secret_login_replaces_the_login_server_flow():
    client = FakeClient()
    remote.attach_secret_login(client, SECRET)
    asyncio.run(client.log_in(["", "challstr", "4", "c0ffee"]))
    assert client.sent == [("", f"/trn PokeChamp,0,{remote.login_proof(SECRET, 'c0ffee', 'pokechamp')}")]
    assert SECRET not in json.dumps(client.sent)


def test_a_refused_name_is_reported_with_the_servers_reason():
    seen = []

    async def original(message):
        seen.append(message)

    client = FakeClient()
    client._handle_message = original
    remote.attach_secret_login(client, SECRET)
    asyncio.run(client._handle_message("|updateuser| PokeChamp|1|"))
    assert client.login_error is None and seen == ["|updateuser| PokeChamp|1|"]
    asyncio.run(client._handle_message("|nametaken|PokeChamp|The secret for this name is missing or wrong.\n|other"))
    assert client.login_error == "The secret for this name is missing or wrong." and len(seen) == 1

    class Never:
        def is_set(self):
            return False

    player = SimpleNamespace(username="PokeChamp", ps_client=SimpleNamespace(logged_in=Never(), login_error=client.login_error))
    with pytest.raises(remote.LoginRejected, match="secret for this name is missing or wrong"):
        asyncio.run(remote._wait_for_login(player, 30))


def test_the_name_is_folded_like_showdown_does():
    client = FakeClient()
    client.username = "Poke Champ"
    remote.attach_secret_login(client, SECRET)
    asyncio.run(client.log_in(["", "challstr", "4", "c0ffee"]))
    assert client.sent[0][1].endswith(remote.login_proof(SECRET, "c0ffee", "pokechamp"))


def test_the_server_url_must_be_a_websocket():
    assert remote.server_configuration_for("wss://arena.example/showdown/websocket").websocket_url == (
        "wss://arena.example/showdown/websocket")
    with pytest.raises(ValueError):
        remote.server_configuration_for("https://arena.example")


def adapter(fallback_used):
    sent = []

    class Player:
        class ps_client:
            @staticmethod
            async def send_message(message, room=""):
                sent.append((room, message))

    class Adapter:
        agent = SimpleNamespace(fallback_used=fallback_used)
        player = Player

        async def handle_choose_move(self, battle):
            return f"order:{battle.battle_tag}"

    return Adapter(), sent


def test_the_server_is_told_once_per_battle_when_the_agent_played_its_fallback():
    wrapped, sent = adapter(True)
    remote.report_fallback(wrapped)
    first, second = SimpleNamespace(battle_tag="battle-a-1"), SimpleNamespace(battle_tag="battle-a-2")
    assert asyncio.run(wrapped.handle_choose_move(first)) == "order:battle-a-1"
    asyncio.run(wrapped.handle_choose_move(first))
    asyncio.run(wrapped.handle_choose_move(second))
    assert sent == [("battle-a-1", "/arenafallback"), ("battle-a-2", "/arenafallback")]


def test_nothing_is_reported_for_an_agent_without_a_fallback():
    wrapped, sent = adapter(False)
    remote.report_fallback(wrapped)
    asyncio.run(wrapped.handle_choose_move(SimpleNamespace(battle_tag="battle-a-1")))
    del wrapped.agent.fallback_used  # an agent that is not an LLMAgent has no such attribute
    asyncio.run(wrapped.handle_choose_move(SimpleNamespace(battle_tag="battle-a-2")))
    assert sent == []


def test_waiting_for_login_gives_up_with_a_useful_message():
    class Event:
        def is_set(self):
            return False

    player = SimpleNamespace(username="PokeChamp", ps_client=SimpleNamespace(logged_in=Event(), _listening_coroutine=None))
    with pytest.raises(remote.LoginRejected, match="secret"):
        asyncio.run(remote._wait_for_login(player, 0.3))

    done = SimpleNamespace(done=lambda: True)
    player.ps_client._listening_coroutine = done
    with pytest.raises(ConnectionError):
        asyncio.run(remote._wait_for_login(player, 5))


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("ARENA_SECRET_POKECHAMP", "ARENA_URL"):
        monkeypatch.delenv(name, raising=False)


def run_main(monkeypatch, argv, serve):
    monkeypatch.setattr(remote, "load_agent_from_path", lambda spec: SimpleNamespace(name=spec))
    remote.main(argv, serve=serve)


def test_main_reads_the_secret_from_the_env_file(clean_env, monkeypatch, tmp_path):
    env_file = tmp_path / ".env.local"
    env_file.write_text(f"ARENA_SECRET_POKECHAMP={SECRET}\n")
    calls = []

    async def serve(agent, username, secret, url, formats, timeout, max_battles):
        calls.append((agent.name, username, secret, url, formats, timeout, max_battles))

    run_main(monkeypatch, ["--agent", "my/agent.py", "--username", "PokeChamp", "--env-file", str(env_file)], serve)
    assert calls == [("my/agent.py", "PokeChamp", SECRET, remote.DEFAULT_URL, None, remote.DEFAULT_TIMEOUT_SECONDS, None)]


def test_main_takes_url_and_formats_from_the_command_line(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_SECRET_POKECHAMP", SECRET)
    monkeypatch.setenv("ARENA_URL", "ws://from-env/showdown/websocket")
    calls = []

    async def serve(agent, username, secret, url, formats, timeout, max_battles):
        calls.append((url, formats, timeout, max_battles))

    missing = str(tmp_path / "none")
    run_main(monkeypatch, ["--agent", "a", "--username", "PokeChamp", "--env-file", missing], serve)
    run_main(monkeypatch, ["--agent", "a", "--username", "PokeChamp", "--env-file", missing, "--url", "ws://x/showdown/websocket",
                           "--formats", "gen9randombattle, gen9randombattlelongtimer", "--timeout", "30", "--max-battles", "2"], serve)
    assert calls == [
        ("ws://from-env/showdown/websocket", None, remote.DEFAULT_TIMEOUT_SECONDS, None),
        ("ws://x/showdown/websocket", ("gen9randombattle", "gen9randombattlelongtimer"), 30.0, 2),
    ]


def test_main_without_a_secret_says_where_to_put_it(clean_env, monkeypatch, tmp_path):
    async def serve(*args):
        raise AssertionError("must not connect without a secret")

    with pytest.raises(SystemExit) as stopped:
        run_main(monkeypatch, ["--agent", "a", "--username", "PokeChamp", "--env-file", str(tmp_path / "none")], serve)
    assert "ARENA_SECRET_POKECHAMP" in str(stopped.value)


def test_main_stops_on_a_rejected_login_and_retries_a_lost_connection(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_SECRET_POKECHAMP", SECRET)
    sleeps = []
    monkeypatch.setattr(remote.time, "sleep", sleeps.append)
    outcomes = [ConnectionError("lost"), ConnectionError("lost"), None]

    async def flaky(*args):
        outcome = outcomes.pop(0)
        if outcome:
            raise outcome

    argv = ["--agent", "a", "--username", "PokeChamp", "--env-file", str(tmp_path / "none")]
    run_main(monkeypatch, argv, flaky)
    assert outcomes == [] and sleeps == [2.0, 4.0]

    async def rejected(*args):
        raise remote.LoginRejected("wrong secret")

    with pytest.raises(SystemExit) as stopped:
        run_main(monkeypatch, argv, rejected)
    assert str(stopped.value) == "wrong secret"
    assert sleeps == [2.0, 4.0]


def test_main_rejects_a_bad_username(clean_env, monkeypatch):
    with pytest.raises(SystemExit):
        run_main(monkeypatch, ["--agent", "a", "--username", "Not Valid!"], None)


def test_the_roster_is_what_the_server_and_the_page_list():
    names = [agent.name for agent in REMOTE_AGENTS]
    assert names == ["PokeChamp"]
    env = {}
    for line in (ROOT / "deploy" / "arena.env").read_text().splitlines():
        match = re.match(r'^(\w+)="?([^"#]*)"?', line)
        if match and not line.startswith("#"):
            env[match.group(1)] = match.group(2).strip()
    assert env["ARENA_REMOTE_AGENTS"].split() == names
    html = (ROOT / "deploy" / "site" / "index.html").read_text()
    for agent in REMOTE_AGENTS:
        assert f"name: '{agent.name}'" in html
        assert f"copies: {{ normal: ['{agent.name}'], long: ['{agent.name}Long'], ou: [] }}" in html
        for text in (agent.league, agent.model, agent.credit, agent.credit_url, agent.paper_url):
            assert text.replace("'", "\\'") in html, text
        assert agent.secret_variable == secret_variable(agent.name) == "ARENA_SECRET_" + agent.name.upper()
        assert find_remote_agent(agent.name.lower()) is agent
        assert agent.formats[0] == "gen9randombattlelongtimer"
        assert "main: 'long', leagueName:" in html
    assert find_remote_agent("Mewtwo") is None


def test_no_secret_is_committed():
    for relative in ("deploy/arena.env", ".env.example"):
        for line in (ROOT / relative).read_text().splitlines():
            if line.startswith("ARENA_SECRET_"):
                assert line.split("=", 1)[1].strip() == "", relative
    service = (ROOT / "deploy" / "showdown.service").read_text()
    assert "EnvironmentFile=-/etc/arena/secrets.env" in service
    install = (ROOT / "deploy" / "install.sh").read_text()
    assert "install -d -m 700 -o root -g root /etc/arena" in install
    assert "arena-remote.js" in install


def test_the_server_script_uses_the_same_formats_as_the_bots():
    from arena.bots import DEFAULT_FORMAT, LONG_TIMER_FORMAT

    script = (ROOT / "deploy" / "arena-remote.js").read_text()
    assert f"NORMAL_FORMAT = '{DEFAULT_FORMAT}'" in script
    assert f"LONG_TIMER_FORMAT = '{LONG_TIMER_FORMAT}'" in script
