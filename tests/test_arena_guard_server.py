"""Reserved names and per-IP limits on a local Showdown server.

Skipped unless scripts/setup_showdown.sh has installed .showdown. The server is
the one the Arena hosts: our config, --no-security, and a forwarded client IP
the way Caddy passes CF-Connecting-IP.
"""

import base64
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from arena.remote import login_proof

ROOT = Path(__file__).resolve().parents[1]
SHOWDOWN = ROOT / ".showdown"
ARENA_CONFIG_MARK = "Showdown config for the hosted Arena"  # first line of deploy/showdown-config.js

# Tight caps so the test can cross them. The defaults that fit real play are
# checked in tests/arena_guard_check.js.
SECRET = "0123456789abcdef" * 4
RESULTS_DIR = Path(tempfile.gettempdir()) / f"arena-guard-results-{os.getpid()}"
ACCOUNTS_FILE = Path(tempfile.gettempdir()) / f"arena-guard-accounts-{os.getpid()}.json"

SERVER_ENV = {
    "ARENA_BOTS": "Mewtwo",
    "ARENA_REMOTE_AGENTS": "PokeChamp",
    "ARENA_SECRET_POKECHAMP": SECRET,
    "ARENA_RESULTS_DIR": str(RESULTS_DIR),
    "ARENA_ACCOUNTS_FILE": str(ACCOUNTS_FILE),
    "ARENA_MAX_REGISTRATIONS": "3",
    "ARENA_PRESENCE_SEC": "1",
    "ARENA_RESERVED_NAMES": "aryamantepal",
    "ARENA_MAX_CONNECTIONS": "2",
    "ARENA_MAX_NEW_CONNECTIONS": "30",
    "ARENA_CONNECTION_WINDOW_SEC": "600",
    "ARENA_MAX_CHALLENGES": "2",
    "ARENA_CHALLENGE_WINDOW_SEC": "600",
}


class ShowdownClient:
    """Minimal websocket client. Sets X-Forwarded-For so Showdown sees a chosen IP."""

    def __init__(self, port, forwarded_for=None):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buf = b""
        self.ready_done = False
        self.challenge = None
        self._handshake(forwarded_for)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _handshake(self, forwarded_for):
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [
            "GET /showdown/websocket HTTP/1.1",
            "Host: 127.0.0.1",
            "Upgrade: websocket",
            "Connection: Upgrade",
            "Sec-WebSocket-Key: " + key,
            "Sec-WebSocket-Version: 13",
        ]
        if forwarded_for:
            lines.append("X-Forwarded-For: " + forwarded_for)
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        data = b""
        self.sock.settimeout(10)
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("websocket handshake closed: " + data.decode(errors="replace"))
            data += chunk
        head, rest = data.split(b"\r\n\r\n", 1)
        status = head.split(b"\r\n", 1)[0].decode()
        if " 101 " not in status:
            raise ConnectionError(status + "\n" + head.decode(errors="replace")[:800])
        self.buf = rest

    def _read(self, n, deadline):
        while len(self.buf) < n:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("timed out reading from Showdown")
            self.sock.settimeout(remaining)
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, opcode, payload):
        mask = os.urandom(4)
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self.sock.sendall(bytes(header) + mask + masked)

    def send(self, text):
        self._send_frame(1, text.encode())

    def recv_text(self, deadline):
        while True:
            hdr = self._read(2, deadline)
            opcode = hdr[0] & 0x0F
            masked = hdr[1] & 0x80
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read(2, deadline))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read(8, deadline))[0]
            mask = self._read(4, deadline) if masked else None
            data = self._read(length, deadline)
            if mask:
                data = bytes(byte ^ mask[i % 4] for i, byte in enumerate(data))
            if opcode == 9:
                self._send_frame(10, data)
                continue
            if opcode == 8:
                raise ConnectionError("websocket closed: " + data.decode(errors="replace"))
            if opcode in (0, 1):
                return data.decode(errors="replace")

    def collect(self, timeout, until=None, first=False):
        """Read until `until` (a marker, or a tuple of markers, any of which ends it) is found, the socket closes, or
        the timeout passes. ``first`` returns after the first message that arrives, for callers that test what came
        and ask again, so they don't sit out the whole timeout."""
        markers = (until,) if isinstance(until, str) else until
        deadline = time.time() + timeout
        text = ""
        closed = False
        while markers is None or not any(m in text for m in markers):
            if time.time() >= deadline:
                break
            try:
                text += self.recv_text(deadline)
            except TimeoutError:
                break
            except (ConnectionError, OSError):
                closed = True
                break
            if first:
                break
        return text, closed


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _tail(path, n=80):
    if not path.exists():
        return ""
    lines = path.read_text(errors="replace").splitlines()
    return "\n".join(lines[-n:])


@pytest.fixture(scope="module")
def showdown_server():
    if not (SHOWDOWN / "pokemon-showdown").exists():
        pytest.skip("local Showdown is not installed (scripts/setup_showdown.sh)")
    config_dir = SHOWDOWN / "config"
    config_path = config_dir / "config.js"
    guard_path = config_dir / "arena-guard.js"
    remote_path = config_dir / "arena-remote.js"
    accounts_path = config_dir / "arena-accounts.js"
    if not config_path.exists():
        pytest.skip("Showdown config directory is missing")

    # Several sessions share one .showdown. Hold a lock while the Arena config is swapped in, so a second run can't
    # back up the first run's Arena config and then "restore" it, which leaves every later local server crashing.
    lock = open(config_dir / ".arena-guard-test.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    backup = config_dir / "config.js.arena-guard-backup"
    if ARENA_CONFIG_MARK in config_path.read_text(errors="replace"):
        # An earlier run was killed before restoring: put back the stock config instead of keeping the Arena's.
        shutil.copy(config_dir / "config-example.js", config_path)
    had_guard = guard_path.exists()
    had_remote = remote_path.exists()
    had_accounts = accounts_path.exists()
    shutil.copy(config_path, backup)
    shutil.copy(ROOT / "deploy" / "showdown-config.js", config_path)
    shutil.copy(ROOT / "deploy" / "arena-guard.js", guard_path)
    shutil.copy(ROOT / "deploy" / "arena-remote.js", remote_path)
    shutil.copy(ROOT / "deploy" / "arena-accounts.js", accounts_path)

    RESULTS_DIR.mkdir(exist_ok=True)
    port = _free_port()
    log_path = Path("/tmp/arena-guard-showdown.log")
    log = open(log_path, "w")
    env = os.environ.copy()
    env.update(SERVER_ENV)
    proc = subprocess.Popen(
        ["node", "pokemon-showdown", "start", "--no-security", str(port)],
        cwd=SHOWDOWN,
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )

    def stop():
        try:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=5)
        finally:
            log.close()
            shutil.copy(backup, config_path)
            backup.unlink(missing_ok=True)
            if not had_guard and guard_path.exists():
                guard_path.unlink()
            if not had_remote and remote_path.exists():
                remote_path.unlink()
            if not had_accounts and accounts_path.exists():
                accounts_path.unlink()
            ACCOUNTS_FILE.unlink(missing_ok=True)
            shutil.rmtree(RESULTS_DIR, ignore_errors=True)
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    ready = False
    deadline = time.time() + 180
    last_error = ""
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Showdown exited early:\n" + _tail(log_path))
            try:
                client = ShowdownClient(port)
                text, _closed = client.collect(5, until="|challstr|")
                client.close()
                if "|challstr|" in text:
                    ready = True
                    break
                last_error = text
            except (ConnectionError, OSError, TimeoutError) as err:
                last_error = str(err)
                time.sleep(0.4)
        if not ready:
            raise RuntimeError(f"Showdown did not accept a connection ({last_error}):\n" + _tail(log_path))
        log_text = log_path.read_text(errors="replace")
        if "[arena-guard]" not in log_text:
            raise RuntimeError("arena guard did not install:\n" + _tail(log_path))
        yield port
    finally:
        stop()


def _ready(client):
    if client.ready_done:
        return
    text, closed = client.collect(10, until="|challstr|")
    assert not closed and "|challstr|" in text, text
    # |challstr|<key id>|<challenge>
    client.challenge = text.split("|challstr|", 1)[1].split("\n", 1)[0].split("|", 1)[1]
    client.ready_done = True


def _logged_in(text, name):
    # The group symbol is a space for an ordinary user: "|updateuser| Name|".
    return f"|updateuser| {name}|" in text or f"|updateuser|{name}|" in text


def _login(client, name, timeout=10, token=""):
    _ready(client)
    client.send(f"|/trn {name},0,{token}")
    deadline = time.time() + timeout
    text = ""
    closed = False
    while time.time() < deadline:
        chunk, closed = client.collect(min(1.5, deadline - time.time()), first=True)
        text += chunk
        if "|nametaken|" in text or _logged_in(text, name):
            extra, extra_closed = client.collect(0.6)
            return text + extra, closed or extra_closed
        if closed:
            break
    return text, closed


def test_reserved_names_follow_the_forwarded_ip(showdown_server):
    port = showdown_server
    remote = ShowdownClient(port, forwarded_for="203.0.113.10")
    try:
        for name in ("Mewtwo", "Aryaman Tepal", "Mewtwo2"):
            text, _closed = _login(remote, name)
            assert "reserved" in text, f"{name} was not reserved:\n{text}"
            assert "|nametaken|" in text, text
        text, _closed = _login(remote, "Pikachu")
        assert _logged_in(text, "Pikachu"), text
        assert "reserved" not in text
    finally:
        remote.close()

    local = ShowdownClient(port)  # no X-Forwarded-For: this machine, like a bot
    try:
        text, _closed = _login(local, "Mewtwo")
        assert _logged_in(text, "Mewtwo"), text
        assert "reserved" not in text
    finally:
        local.close()


def test_connection_limit_closes_the_extra_socket(showdown_server):
    port = showdown_server
    ip = "203.0.113.30"
    held = []
    try:
        for _ in range(2):
            client = ShowdownClient(port, forwarded_for=ip)
            text, closed = client.collect(5, until="|challstr|")
            assert not closed and "|challstr|" in text, text
            held.append(client)
        extra = ShowdownClient(port, forwarded_for=ip)
        text, closed = extra.collect(5)
        assert closed or "Too many connections" in text, text
        assert "Too many connections" in text
        extra.close()
    finally:
        for client in held:
            client.close()

    # The server itself is not capped.
    local = []
    try:
        for _ in range(3):
            client = ShowdownClient(port)
            text, closed = client.collect(5, until="|challstr|")
            assert not closed and "|challstr|" in text, text
            local.append(client)
    finally:
        for client in local:
            client.close()


def test_challenge_limit_stops_a_flood_and_not_the_server(showdown_server):
    port = showdown_server
    bot = ShowdownClient(port)
    player = ShowdownClient(port, forwarded_for="203.0.113.40")
    try:
        bot_text, _closed = _login(bot, "Mewtwo")
        assert _logged_in(bot_text, "Mewtwo"), bot_text
        player_text, _closed = _login(player, "Ash")
        assert _logged_in(player_text, "Ash"), player_text

        def challenge(client, target):
            client.send(f"|/challenge {target}, gen9randombattle")
            # The first challenge waits on team validation, which is a subprocess.
            deadline = time.time() + 25
            text = ""
            while time.time() < deadline:
                chunk, closed = client.collect(min(2, deadline - time.time()), first=True)
                text += chunk
                if any(marker in text for marker in ("|popup|", "/challenge ", "wants to battle", "|error|")):
                    extra, _extra_closed = client.collect(0.4)
                    return text + extra
                if closed:
                    break
            return text

        first = challenge(player, "Mewtwo")
        second = challenge(player, "Mewtwo")
        third = challenge(player, "Mewtwo")
        assert "Too many challenges" not in first, first
        assert "Too many challenges" not in second, second
        assert "Too many challenges" in third, third

        local_text = [challenge(bot, "Ash") for _ in range(3)]
        assert all("Too many challenges" not in text for text in local_text), local_text
    finally:
        player.close()
        bot.close()


def test_disconnected_name_is_free_for_a_different_address(showdown_server):
    """A named user stays in Showdown's table after the socket closes.

    handleRename gives that name to a new unregistered login only when the
    address matches. Closing the socket and coming back from another address
    must succeed. A second connection must still be refused while the first
    is open, and a reserved name must stay reserved after its bot disconnects.
    """
    port = showdown_server
    first_ip = "203.0.113.70"
    second_ip = "198.51.100.70"
    third_ip = "192.0.2.70"

    first = ShowdownClient(port, forwarded_for=first_ip)
    try:
        text, _closed = _login(first, "ReclaimBot")
        assert _logged_in(text, "ReclaimBot"), text
    finally:
        first.close()

    time.sleep(0.4)
    reclaimed = ShowdownClient(port, forwarded_for=second_ip)
    try:
        text, _closed = _login(reclaimed, "ReclaimBot")
        assert _logged_in(text, "ReclaimBot"), text
        assert "|nametaken|" not in text

        # The name is in use again. A live connection keeps it.
        other = ShowdownClient(port, forwarded_for=third_ip)
        try:
            taken, _closed = _login(other, "ReclaimBot")
            assert "|nametaken|" in taken, taken
            assert not _logged_in(taken, "ReclaimBot")
        finally:
            other.close()
    finally:
        reclaimed.close()

    time.sleep(0.4)
    # Same address as the original login, after someone else held it and left.
    again = ShowdownClient(port, forwarded_for=first_ip)
    try:
        text, _closed = _login(again, "ReclaimBot")
        assert _logged_in(text, "ReclaimBot"), text
    finally:
        again.close()


def test_reserved_name_stays_reserved_after_the_bot_disconnects(showdown_server):
    port = showdown_server
    bot = ShowdownClient(port)
    try:
        text, _closed = _login(bot, "Mewtwo")
        assert _logged_in(text, "Mewtwo"), text
    finally:
        bot.close()

    time.sleep(0.4)
    remote = ShowdownClient(port, forwarded_for="203.0.113.71")
    try:
        text, _closed = _login(remote, "Mewtwo")
        assert "reserved" in text, text
        assert not _logged_in(text, "Mewtwo")
    finally:
        remote.close()

    # The bot itself can take the name back as soon as it reconnects.
    bot = ShowdownClient(port)
    try:
        text, _closed = _login(bot, "Mewtwo")
        assert _logged_in(text, "Mewtwo"), text
        assert "reserved" not in text
    finally:
        bot.close()


def _login_as_remote(client, name, secret=SECRET):
    _ready(client)
    return _login(client, name, token=login_proof(secret, client.challenge, name.lower()))


def test_remote_agent_logs_in_with_its_secret(showdown_server):
    port = showdown_server
    remote = ShowdownClient(port, forwarded_for="203.0.113.80")
    try:
        text, _closed = _login(remote, "PokeChamp")  # no secret
        assert "reserved" in text and not _logged_in(text, "PokeChamp"), text

        text, _closed = _login_as_remote(remote, "PokeChamp", secret="f" * 64)  # wrong secret
        assert "|nametaken|" in text and not _logged_in(text, "PokeChamp"), text

        # A proof recorded on another connection is useless here
        other = ShowdownClient(port, forwarded_for="203.0.113.81")
        try:
            _ready(other)
            stolen = login_proof(SECRET, other.challenge, "pokechamp")
        finally:
            other.close()
        text, _closed = _login(remote, "PokeChamp", token=stolen)
        assert "|nametaken|" in text and not _logged_in(text, "PokeChamp"), text

        # The right secret only opens its own name: a bot's name stays reserved
        text, _closed = _login_as_remote(remote, "Mewtwo")
        assert "|nametaken|" in text and not _logged_in(text, "Mewtwo"), text

        text, _closed = _login_as_remote(remote, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        assert "|nametaken|" not in text
    finally:
        remote.close()

    # The reservation is back once it disconnects: without the secret nobody can take the name
    time.sleep(0.4)
    intruder = ShowdownClient(port, forwarded_for="203.0.113.82")
    try:
        text, _closed = _login(intruder, "PokeChamp")
        assert "reserved" in text and not _logged_in(text, "PokeChamp"), text
    finally:
        intruder.close()

    # This machine needs no secret, like the bots
    local = ShowdownClient(port)
    try:
        text, _closed = _login(local, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
    finally:
        local.close()


def test_remote_login_replaces_a_connection_the_server_has_not_noticed_is_gone(showdown_server):
    port = showdown_server
    first = ShowdownClient(port, forwarded_for="203.0.113.83")
    second = ShowdownClient(port, forwarded_for="198.51.100.83")
    try:
        text, _closed = _login_as_remote(first, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        text, _closed = _login_as_remote(second, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        _text, closed = first.collect(3)
        assert closed, "the older connection should have been dropped"
        # Someone without the secret still can't push it out
        intruder = ShowdownClient(port, forwarded_for="192.0.2.83")
        try:
            text, _closed = _login(intruder, "PokeChamp")
            assert not _logged_in(text, "PokeChamp"), text
        finally:
            intruder.close()
        _text, closed = second.collect(0.5)
        assert not closed
    finally:
        first.close()
        second.close()
    time.sleep(0.4)


def _presence():
    try:
        return json.loads((RESULTS_DIR / "presence.json").read_text())
    except (OSError, ValueError):
        return {}


def _wait_for(predicate, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    return predicate()


def test_presence_follows_the_agent_pinging(showdown_server):
    port = showdown_server
    agent = ShowdownClient(port, forwarded_for="203.0.113.84")
    try:
        text, _closed = _login_as_remote(agent, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        agent.send("|/arenaping")
        assert _wait_for(lambda: _presence().get("online") == ["PokeChamp"]), _presence()
    finally:
        agent.close()
    assert _wait_for(lambda: _presence().get("online") == []), _presence()

    stranger = ShowdownClient(port, forwarded_for="203.0.113.85")
    try:
        _login(stranger, "Ash")
        stranger.send("|/arenaping")
        text, _closed = stranger.collect(2)
        assert "Only a hosted remote agent" in text, text
    finally:
        stranger.close()


def _battle_room(text):
    match = re.search(r">(battle-[a-z0-9]+-\d+)", text)
    return match.group(1) if match else None


def test_the_server_records_a_remote_agents_battle(showdown_server):
    port = showdown_server
    agent = ShowdownClient(port, forwarded_for="203.0.113.86")
    player = ShowdownClient(port, forwarded_for="198.51.100.86")
    try:
        text, _closed = _login_as_remote(agent, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        text, _closed = _login(player, "Ash")
        assert _logged_in(text, "Ash"), text

        player.send("|/challenge PokeChamp, gen9randombattle")
        deadline = time.time() + 30
        seen = ""
        while time.time() < deadline and "Ash" not in seen:
            chunk, _closed = agent.collect(2, until="Ash")
            seen += chunk
        agent.send("|/accept ash")
        room = None
        battle_text = ""
        while time.time() < deadline and room is None:
            battle_text += agent.collect(2, until=">battle-")[0]
            room = _battle_room(battle_text)
        assert room, battle_text

        agent.send(f"{room}|/arenafallback")  # the agent says it played on its fallback
        player.send(f"{room}|/forfeit")
        results = RESULTS_DIR / "PokeChamp.jsonl"
        assert _wait_for(results.exists, 15), "no result was recorded"
        record = json.loads(results.read_text().splitlines()[-1])
        assert record["bot"] == "PokeChamp" and record["opponent"] == "Ash"
        assert record["outcome"] == "won" and record["format"] == "gen9randombattle"
        assert record["battle"] == room and record["recorder"] == "server"
        assert record["fallback"] is True
        assert record["time"].endswith("+00:00")
        assert "league" not in record  # Ash has no account

        # Someone who isn't a remote agent can't mark a battle
        player.send(f"{room}|/arenafallback")
        text, _closed = player.collect(2)
        assert "Only a hosted remote agent" in text, text
    finally:
        agent.close()
        player.close()


TOKEN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")


def _register(client, league, timeout=10):
    """Sends /arenaregister and returns (the server's reply, the token it showed or None)."""
    client.send(f"|/arenaregister {league}")
    text, _closed = client.collect(timeout, until=("|popup|", "|error|", "/error "))  # a refusal is an error reply, not a popup
    extra, _closed = client.collect(0.5)
    text += extra
    found = TOKEN.search(text)
    return text, found.group(0) if found else None


def _login_with_token(client, name, token):
    return _login(client, name, token=f"arenatoken:{token}")


def test_a_registered_name_needs_its_token(showdown_server):
    port = showdown_server
    owner = ShowdownClient(port, forwarded_for="203.0.113.90")
    try:
        text, _closed = _login(owner, "Rook Bot")
        assert _logged_in(text, "Rook Bot"), text
        text, token = _register(owner, "cpu")
        assert token and "Registered Rook Bot as CPU League" in text, text
        assert f"arenatoken:{token}" in text
        stored = json.loads(ACCOUNTS_FILE.read_text())["accounts"]["rookbot"]
        assert stored["league"] == "cpu" and stored["name"] == "Rook Bot"
        assert token not in ACCOUNTS_FILE.read_text()  # only a hash is on disk
        assert oct(ACCOUNTS_FILE.stat().st_mode & 0o777) == "0o600"

        # A second connection, from elsewhere, cannot take the name while the first holds it...
        thief = ShowdownClient(port, forwarded_for="198.51.100.90")
        try:
            text, _closed = _login(thief, "Rook Bot")
            assert "|nametaken|" in text and "is registered" in text and not _logged_in(text, "Rook Bot"), text
            assert token not in text
            text, _closed = _login_with_token(thief, "Rook Bot", "A" * 43)  # a wrong token
            assert "|nametaken|" in text and "No account matches" in text, text
            text, _closed = _login(thief, "Pikachu")  # free names still work on this connection
            assert _logged_in(text, "Pikachu"), text
        finally:
            thief.close()
    finally:
        owner.close()

    # ...nor once it has left, from a new address, and only the token gets it back
    time.sleep(0.4)
    returning = ShowdownClient(port, forwarded_for="192.0.2.90")
    try:
        text, _closed = _login(returning, "Rook Bot")
        assert "|nametaken|" in text and not _logged_in(text, "Rook Bot"), text
        text, _closed = _login_with_token(returning, "Rook Bot", token)
        assert _logged_in(text, "Rook Bot"), text
        assert "|nametaken|" not in text
        # The same account cannot register twice
        text, again = _register(returning, "human")
        assert again is None and "already registered" in text, text
    finally:
        returning.close()

    # The token also takes the name over from an older connection that is still open
    time.sleep(0.4)
    first = ShowdownClient(port, forwarded_for="192.0.2.91")
    second = ShowdownClient(port, forwarded_for="192.0.2.92")
    try:
        text, _closed = _login_with_token(first, "Rook Bot", token)
        assert _logged_in(text, "Rook Bot"), text
        text, _closed = _login_with_token(second, "Rook Bot", token)
        assert _logged_in(text, "Rook Bot"), text
    finally:
        first.close()
        second.close()


def test_registration_follows_the_rules(showdown_server):
    port = showdown_server

    # Reserved names cannot be registered, not even by this machine, which can log in as them
    local = ShowdownClient(port)
    try:
        text, _closed = _login(local, "Mewtwo")
        assert _logged_in(text, "Mewtwo"), text
        text, token = _register(local, "cpu")
        assert token is None and "reserved" in text, text
    finally:
        local.close()

    ip = "203.0.113.91"
    client = ShowdownClient(port, forwarded_for=ip)
    try:
        _ready(client)
        text, token = _register(client, "cpu")  # still a guest
        assert token is None and "Choose a name first" in text, text
        text, _closed = _login(client, "Limit One")
        assert _logged_in(text, "Limit One"), text
        text, token = _register(client, "wizard")
        assert token is None and "/arenaregister human" in text, text
        assert "limitone" not in json.loads(ACCOUNTS_FILE.read_text())["accounts"]

        # 3 accounts per address (ARENA_MAX_REGISTRATIONS above)
        for name in ("Limit One", "Limit Two", "Limit Three"):
            text, _closed = _login(client, name)
            assert _logged_in(text, name), text
            text, token = _register(client, "human")
            assert token, f"{name}: {text}"
        text, _closed = _login(client, "Limit Four")
        assert _logged_in(text, "Limit Four"), text
        text, token = _register(client, "human")
        assert token is None and "Too many registrations" in text, text
    finally:
        client.close()


def test_the_maintainer_deletes_an_account_without_a_restart(showdown_server):
    from arena.accounts import delete_account, league_for

    port = showdown_server
    client = ShowdownClient(port, forwarded_for="203.0.113.92")
    try:
        text, _closed = _login(client, "Lost Token")
        assert _logged_in(text, "Lost Token"), text
        text, token = _register(client, "llm")
        assert token, text
    finally:
        client.close()
    assert league_for(ACCOUNTS_FILE, "Lost Token") == "llm"  # what the bots read

    time.sleep(0.4)
    other = ShowdownClient(port, forwarded_for="198.51.100.92")
    try:
        text, _closed = _login(other, "Lost Token")
        assert "|nametaken|" in text, text
        assert delete_account(ACCOUNTS_FILE, "Lost Token") is True
        text, _closed = _login(other, "Lost Token")
        assert _logged_in(text, "Lost Token"), text
    finally:
        other.close()


def test_a_registered_challengers_league_goes_on_the_remote_agents_result(showdown_server):
    port = showdown_server
    agent = ShowdownClient(port, forwarded_for="203.0.113.93")
    player = ShowdownClient(port, forwarded_for="198.51.100.93")
    try:
        text, _closed = _login_as_remote(agent, "PokeChamp")
        assert _logged_in(text, "PokeChamp"), text
        text, _closed = _login(player, "Ada Lovelace")
        assert _logged_in(text, "Ada Lovelace"), text
        text, token = _register(player, "human")
        assert token, text

        player.send("|/challenge PokeChamp, gen9randombattle")
        deadline = time.time() + 30
        seen = ""
        while time.time() < deadline and "Ada" not in seen:
            chunk, _closed = agent.collect(2, until="Ada")
            seen += chunk
        agent.send("|/accept adalovelace")
        room = None
        battle_text = ""
        while time.time() < deadline and room is None:
            battle_text += agent.collect(2, until=">battle-")[0]
            room = _battle_room(battle_text)
        assert room, battle_text
        player.send(f"{room}|/forfeit")
        results = RESULTS_DIR / "PokeChamp.jsonl"
        assert _wait_for(lambda: results.exists() and any(
            json.loads(line)["battle"] == room for line in results.read_text().splitlines()), 15), "no result was recorded"
        record = next(json.loads(line) for line in results.read_text().splitlines() if json.loads(line)["battle"] == room)
        assert record["opponent"] == "Ada Lovelace" and record["league"] == "human"
    finally:
        agent.close()
        player.close()


def test_a_poke_env_player_logs_in_with_its_token(showdown_server):
    """The helper the docs point agents to: attach_token_login on a poke-env player."""
    import asyncio

    from poke_env import AccountConfiguration, ServerConfiguration
    from poke_env.player import RandomPlayer

    from arena.accounts import attach_token_login

    port = showdown_server
    owner = ShowdownClient(port, forwarded_for="203.0.113.94")
    try:
        text, _closed = _login(owner, "PyAgentBot")
        assert _logged_in(text, "PyAgentBot"), text
        text, token = _register(owner, "cpu")
        assert token, text
    finally:
        owner.close()
    time.sleep(0.4)

    server = ServerConfiguration(
        websocket_url=f"ws://127.0.0.1:{port}/showdown/websocket",
        authentication_url="https://play.pokemonshowdown.com/action.php?",
    )

    async def log_in(secret, wait):
        player = RandomPlayer(
            account_configuration=AccountConfiguration("PyAgentBot", None),
            server_configuration=server,
            battle_format="gen9randombattle",
            start_listening=False,
        )
        attach_token_login(player, secret)
        try:
            await asyncio.wait_for(player.ps_client.logged_in.wait(), timeout=wait)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            await player.ps_client.stop_listening()

    assert asyncio.run(log_in(token, 15)) is True
    time.sleep(0.4)
    assert asyncio.run(log_in("A" * 43, 3)) is False  # a wrong token is refused even from this machine
