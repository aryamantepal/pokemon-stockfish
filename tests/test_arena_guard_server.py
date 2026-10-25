"""Reserved names and per-IP limits on a local Showdown server.

Skipped unless scripts/setup_showdown.sh has installed .showdown. The server is
the one the Arena hosts: our config, --no-security, and a forwarded client IP
the way Caddy passes CF-Connecting-IP.
"""

import base64
import os
import shutil
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHOWDOWN = ROOT / ".showdown"

# Tight caps so the test can cross them. The defaults that fit real play are
# checked in tests/arena_guard_check.js.
SERVER_ENV = {
    "ARENA_BOTS": "Mewtwo",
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

    def collect(self, timeout, until=None):
        """Read until `until` is found, the socket closes, or the timeout passes."""
        deadline = time.time() + timeout
        text = ""
        closed = False
        while until is None or until not in text:
            if time.time() >= deadline:
                break
            try:
                text += self.recv_text(deadline)
            except TimeoutError:
                break
            except (ConnectionError, OSError):
                closed = True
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
    if not config_path.exists():
        pytest.skip("Showdown config directory is missing")

    backup = config_dir / "config.js.arena-guard-backup"
    had_guard = guard_path.exists()
    shutil.copy(config_path, backup)
    shutil.copy(ROOT / "deploy" / "showdown-config.js", config_path)
    shutil.copy(ROOT / "deploy" / "arena-guard.js", guard_path)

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
    client.ready_done = True


def _logged_in(text, name):
    # The group symbol is a space for an ordinary user: "|updateuser| Name|".
    return f"|updateuser| {name}|" in text or f"|updateuser|{name}|" in text


def _login(client, name, timeout=10):
    _ready(client)
    client.send(f"|/trn {name},0,")
    deadline = time.time() + timeout
    text = ""
    closed = False
    while time.time() < deadline:
        chunk, closed = client.collect(min(1.5, deadline - time.time()))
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
                chunk, closed = client.collect(min(2, deadline - time.time()))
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
