"""MODEL-CHECKED: the remote agent's reconnect loop (arena.remote.main) and arena.server.wait_for_showdown.

The reconnect loop is a machine over the outcomes of one ``serve`` call: CONN (connection lost), LOGIN
(login refused), DONE (finished) and INTR (Ctrl-C). Its reachable behaviours are the runs
CONN^n followed by one terminal outcome, so every n up to a bound is run on the real ``main`` and compared
with the model: sleeps double from 2 s up to MAX_BACKOFF_SECONDS, a refused login never retries.
"""

import pytest

import arena.remote as remote
import arena.server as server

CONN, LOGIN, DONE, INTR = "conn", "login", "done", "intr"


def model(n, terminal):
    """(sleeps, exit kind) for n lost connections then a terminal outcome."""
    sleeps, backoff = [], 2.0
    for _ in range(n):
        sleeps.append(backoff)
        backoff = min(backoff * 2, remote.MAX_BACKOFF_SECONDS)
    return sleeps, {LOGIN: "exit", DONE: "return", INTR: "return"}[terminal]


def run_real(n, terminal, monkeypatch):
    outcomes = [CONN] * n + [terminal]
    calls, sleeps = [], []

    async def fake_serve(*args, **kwargs):
        calls.append(1)
        out = outcomes[len(calls) - 1]
        if out == CONN:
            raise ConnectionError("lost")
        if out == LOGIN:
            raise remote.LoginRejected("refused")
        if out == INTR:
            raise KeyboardInterrupt

    monkeypatch.setattr(remote.time, "sleep", sleeps.append)
    monkeypatch.setattr(remote, "load_env_file", lambda *_: None)
    monkeypatch.setattr(remote, "_secret_from_env", lambda *_: "s" * 40)
    monkeypatch.setattr(remote, "load_agent_from_path", lambda *_: object())
    kind = "return"
    try:
        remote.main(["--agent", "x", "--username", "PokeChamp"], serve=fake_serve)
    except SystemExit:
        kind = "exit"
    return sleeps, kind, len(calls)


@pytest.mark.parametrize("terminal", [LOGIN, DONE, INTR])
def test_reconnect_loop_matches_the_model_for_every_run_up_to_12_losses(terminal, monkeypatch):
    for n in range(0, 13):
        sleeps, kind, calls = run_real(n, terminal, monkeypatch)
        assert (sleeps, kind) == model(n, terminal), (n, terminal)
        assert calls == n + 1  # exactly one serve call per outcome: no retry after a terminal one


def test_backoff_is_bounded_and_monotone():
    sleeps, _ = model(40, DONE)
    assert all(2.0 <= a <= remote.MAX_BACKOFF_SECONDS for a in sleeps)
    assert sleeps == sorted(sleeps) and sleeps[-1] == remote.MAX_BACKOFF_SECONDS


# --- wait_for_showdown: every pattern of the server being up or down at each check ---------------------

def test_wait_for_showdown_returns_true_iff_the_server_answers_within_the_wait(monkeypatch):
    """Checked on every up/down pattern of the first 8 checks, with a fake clock of 1 s per check."""
    import itertools

    for pattern in itertools.product([False, True], repeat=8):
        for wait in (0, 1, 3, 6):
            clock = [0.0]
            checks = []
            answers = iter(pattern)

            def up(host, port):
                checks.append(clock[0])
                return next(answers, False)

            monkeypatch.setattr(server, "is_showdown_running", up)
            monkeypatch.setattr(server.time, "monotonic", lambda: clock[0])
            monkeypatch.setattr(server.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
            got = server.wait_for_showdown("h", 1, wait, interval=1.0)
            # check 0 at t=0, check k at t=k (k <= wait); the wait is over once the clock reaches it
            expected = any(pattern[: int(wait) + 1])
            assert got == expected, (pattern, wait)
            assert all(t <= wait for t in checks) and len(checks) <= int(wait) + 1
            assert wait > 0 or len(checks) == 1
