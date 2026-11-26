"""Challenger accounts: the store the Showdown process writes, and what the bots and the maintainer do with it.

The store, the /arenaregister command and the login checks live in deploy/arena-accounts.js,
deploy/arena-guard.js and deploy/showdown-config.js, and Node runs their checks. The Python side
(arena/accounts.py) reads the same file, so a test writes it with the Node code and reads it back
here.
"""

import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from arena.accounts import (
    LEAGUES,
    attach_token_login,
    delete_account,
    league_for,
    load_accounts,
    main,
    set_league,
)
from arena.serve import describe_result, result_record

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is required for deploy/arena-accounts.js")


def run_node(script: str, *args: str) -> str:
    done = subprocess.run([NODE, "-e", script, *args], cwd=ROOT, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def register(path: Path, name: str, league: str) -> str:
    """Registers ``name`` with the server's own code and returns the token it showed."""
    script = (
        "const {createAccounts} = require('./deploy/arena-accounts');"
        "const r = createAccounts({file: process.argv[1]}).register(process.argv[2], process.argv[3]);"
        "if (!r.ok) throw new Error(r.reason); process.stdout.write(r.token);"
    )
    return run_node(script, str(path), name, league)


def test_node_checks_pass():
    done = subprocess.run([NODE, str(ROOT / "tests" / "arena_accounts_check.js")], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_python_reads_what_the_server_wrote(tmp_path):
    path = tmp_path / "accounts.json"
    token = register(path, "Ash Ketchum", "human")
    register(path, "RookBot", "llm")
    accounts = load_accounts(path)
    assert sorted(accounts) == ["ashketchum", "rookbot"]
    assert accounts["ashketchum"]["name"] == "Ash Ketchum"
    assert token not in path.read_text()
    assert league_for(path, "ash ketchum") == "human"
    assert league_for(path, "ROOKBOT") == "llm"
    assert league_for(path, "Misty") is None
    assert league_for(None, "Ash Ketchum") is None
    assert league_for(tmp_path / "nothing.json", "Ash Ketchum") is None


def test_a_broken_store_is_empty_and_a_bad_row_is_skipped(tmp_path):
    path = tmp_path / "accounts.json"
    path.write_text("{not json")
    assert load_accounts(path) == {}
    path.write_text(json.dumps({"version": 2, "accounts": {"ash": {}}}))
    assert load_accounts(path) == {}
    good = {"name": "Ada", "league": "cpu", "tokenHash": "a" * 64, "created": ""}
    path.write_text(json.dumps({"version": 1, "accounts": {
        "ada": good, "BadId": good, "nolg": {**good, "league": "x"}, "nohash": {**good, "tokenHash": "abc"}, "nul": None}}))
    assert list(load_accounts(path)) == ["ada"]


def test_delete_and_set_league_keep_the_file_readable_by_the_server(tmp_path):
    path = tmp_path / "accounts.json"
    token = register(path, "Ada", "cpu")
    register(path, "Bea", "human")

    assert set_league(path, "ada", "llm") is True
    assert league_for(path, "Ada") == "llm"
    assert set_league(path, "Nobody", "llm") is False
    with pytest.raises(ValueError):
        set_league(path, "Ada", "wizard")

    assert delete_account(path, "Ada") is True
    assert delete_account(path, "Ada") is False
    assert list(load_accounts(path)) == ["bea"]
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert [p.name for p in tmp_path.iterdir()] == ["accounts.json"]

    # The server reads the rewritten file: Ada's token is gone, and the name can be registered again
    script = (
        "const {createAccounts} = require('./deploy/arena-accounts');"
        "const a = createAccounts({file: process.argv[1]});"
        "process.stdout.write(JSON.stringify([a.verify('Ada', 'arenatoken:' + process.argv[2]), a.has('Bea'), a.register('Ada', 'cpu').ok]));"
    )
    assert json.loads(run_node(script, str(path), token)) == [False, True, True]


def test_the_command_line_lists_deletes_and_changes(tmp_path, capsys):
    path = tmp_path / "accounts.json"
    register(path, "Ada", "cpu")
    main(["--file", str(path), "list"])
    out = capsys.readouterr()
    assert re.fullmatch(r"Ada\tcpu\t\d{4}-\d\d-\d\dT[\d:]+\+00:00\n", out.out) and "1 accounts" in out.err
    assert "tokenHash" not in out.out

    main(["--file", str(path), "set-league", "ada", "llm"])
    assert league_for(path, "Ada") == "llm"
    main(["--file", str(path), "delete", "Ada"])
    assert load_accounts(path) == {}
    for argv in (["delete", "Ada"], ["set-league", "Ada", "cpu"]):
        with pytest.raises(SystemExit) as stopped:
            main(["--file", str(path), *argv])
        assert "no account" in str(stopped.value)
    with pytest.raises(SystemExit):
        main(["list"])  # no file given


def test_result_lines_carry_the_league_only_when_there_is_one():
    battle = SimpleNamespace(won=False, lost=True, opponent_username="Ada", turn=11, battle_tag="battle-1")
    assert "league" not in result_record(battle, "Arceus")
    assert result_record(battle, "Arceus", league="human")["league"] == "human"
    assert result_record(battle, "Arceus", league=None).keys() == result_record(battle, "Arceus").keys()
    assert "human" not in describe_result(result_record(battle, "Arceus", league="human"))
    assert LEAGUES == ("human", "cpu", "llm")


def test_python_and_node_agree_on_the_leagues_and_the_prefix():
    script = (
        "const a = require('./deploy/arena-accounts');"
        "process.stdout.write(JSON.stringify({leagues: a.LEAGUES, prefix: a.TOKEN_PREFIX, version: a.STORE_VERSION}));"
    )
    from arena.accounts import STORE_VERSION, TOKEN_PREFIX

    assert json.loads(run_node(script)) == {"leagues": list(LEAGUES), "prefix": TOKEN_PREFIX, "version": STORE_VERSION}


def test_token_login_sends_the_token_in_trn(monkeypatch):
    sent = []

    class Client:
        username = "RookBot"
        loop = asyncio.new_event_loop()

        async def send_message(self, message):
            sent.append(message)

        async def listen(self):
            sent.append("listening")

    client = Client()
    started = []
    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", lambda coro, loop: (started.append(loop), coro.close()))
    attach_token_login(SimpleNamespace(ps_client=client), "secret-token")
    asyncio.run(client.log_in(["", "challstr", "4", "abc"]))
    assert sent == ["/trn RookBot,0,arenatoken:secret-token"]
    assert started == [client.loop]  # listening starts on the client's own loop, after the login is set
    client.loop.close()


def test_deploy_files_use_one_accounts_file_and_install_the_script():
    env = dict(re.findall(r"^(ARENA_[A-Z_]+)=(.*)$", (ROOT / "deploy" / "arena.env").read_text(), flags=re.M))
    unit = (ROOT / "deploy" / "arena-bot@.service").read_text()
    assert f"--accounts {env['ARENA_ACCOUNTS_FILE']}" in unit
    # Out of /srv/arena, which Caddy serves, and in a directory the arena user owns (install.sh)
    assert not env["ARENA_ACCOUNTS_FILE"].startswith("/srv/")
    assert "/var/lib/arena" in (ROOT / "deploy" / "install.sh").read_text()
    assert env["ARENA_ACCOUNTS_FILE"].startswith("/var/lib/arena/")
    assert "arena-accounts.js" in (ROOT / "deploy" / "install.sh").read_text()
    caddy = (ROOT / "deploy" / "Caddyfile").read_text()
    assert "accounts" not in caddy and "/var/lib" not in caddy
