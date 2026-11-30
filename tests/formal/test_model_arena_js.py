"""MODEL-CHECKED: the arena-guard limiter and the remote-agent presence protocol (deploy/*.js).

Each model is a small explicit-state machine written here in Python. Every trace of operations up to a
length bound is run through both the model and the real JavaScript (``model_driver.js``, one Node
process for all traces), and each observation must match. The models are also checked on their own
for invariants over their reachable states. Needs Node.
"""

import itertools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import THOROUGH

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
DRIVER = Path(__file__).with_name("model_driver.js")


def drive(kind, config, traces):
    proc = subprocess.run(["node", str(DRIVER)], input=json.dumps({"kind": kind, "config": config, "traces": traces}),
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


# --- the sliding-window limiter and Guard.claimConnection / allowChallenge --------------------------

CFG = dict(maxConnections=2, maxNew=2, maxChallenges=2, window=2)
LOCAL, A, B = "127.0.0.1", "1.1.1.1", "2.2.2.2"
GUARD_OPS = [("claim", A, 0), ("claim", A, 2), ("claim", B, 0), ("claim", LOCAL, 2), ("challenge", A), ("challenge", B), ("tick", 1), ("tick", 2)]


class GuardModel:
    """State: the timestamps (in seconds) of each IP's counted connections and challenges still in a window."""

    def __init__(self, cfg):
        self.cfg, self.now, self.conn, self.chal = cfg, 0, {}, {}

    @staticmethod
    def _allow(book, key, now, window, cap):
        recent = [t for t in book.get(key, []) if t > now - window]
        if len(recent) >= cap:
            book[key] = recent
            return False
        book[key] = recent + [now]
        return True

    def step(self, op):
        c = self.cfg
        if op[0] == "tick":
            self.now += op[1]
            return None
        local = op[1] == LOCAL
        if op[0] == "claim":
            if local:
                return "ok"
            if not self._allow(self.conn, op[1], self.now, c["window"], c["maxNew"]):
                return "rate"
            return "concurrent" if op[2] >= c["maxConnections"] else "ok"
        return True if local else self._allow(self.chal, op[1], self.now, c["window"], c["maxChallenges"])

    def check_invariants(self):
        """No IP has more than the cap of counted hits inside any window ending now."""
        for book, cap in ((self.conn, self.cfg["maxNew"]), (self.chal, self.cfg["maxChallenges"])):
            for stamps in book.values():
                assert len([t for t in stamps if t > self.now - self.cfg["window"]]) <= cap


def run_model(ops):
    m = GuardModel(CFG)
    out = []
    for op in ops:
        out.append(m.step(op))
        m.check_invariants()
    return out


def test_guard_limiter_matches_the_model_on_every_trace():
    depth = 6 if THOROUGH else 5
    traces = [list(t) for n in range(1, depth + 1) for t in itertools.product(GUARD_OPS, repeat=n)]
    real = drive("guard", CFG, traces)
    assert len(real) == len(traces)
    for trace, got in zip(traces, real):
        assert got == run_model(trace), trace


def test_guard_every_remote_attempt_burns_a_rate_slot_even_when_refused_for_concurrency():
    """Pinned from the model: a connection refused as 'concurrent' still counts toward the rate window."""
    trace = [("claim", A, 2), ("claim", A, 0), ("claim", A, 0)]
    assert run_model(trace) == ["concurrent", "ok", "rate"] == drive("guard", CFG, [trace])[0]


# --- remote-agent presence (arena-remote.js) ------------------------------------------------------

FRESH, STALE, PING = 60, 120, 20  # PRESENCE_FRESH_MS, STALE_MS (deploy/arena-remote.js), PING_SECONDS (arena/remote.py)
PRES_OPS = [("connect",), ("disconnect",), ("ping",), ("sweep",), ("tick", 20), ("tick", 65), ("tick", 130)]


class PresenceModel:
    def __init__(self):
        self.now, self.connected, self.seen = 0, False, None

    def step(self, op):
        if op[0] == "tick":
            self.now += op[1]
        elif op[0] == "connect":
            self.connected = True
        elif op[0] == "disconnect":
            self.connected = False
        elif op[0] == "ping":
            self.seen = self.now
        elif op[0] == "sweep" and self.seen is not None and self.now - self.seen >= STALE and self.connected:
            self.connected, self.seen = False, None
        online = self.seen is not None and self.now - self.seen < FRESH and self.connected
        return {"online": online, "connected": self.connected, "seen": self.seen is not None}


def run_presence_model(ops):
    m, out = PresenceModel(), []
    for op in ops:
        obs = m.step(op)
        out.append(obs)
        assert not obs["online"] or (obs["connected"] and obs["seen"])  # online needs a connection and a fresh ping
    return out


def test_presence_matches_the_model_on_every_trace():
    depth = 6 if THOROUGH else 5
    traces = [list(t) for n in range(1, depth + 1) for t in itertools.product(PRES_OPS, repeat=n)]
    real = drive("presence", {}, traces)
    for trace, got in zip(traces, real):
        assert got == run_presence_model(trace), trace


def test_presence_constants_let_an_agent_pinging_on_schedule_stay_online_and_unswept():
    """Every reachable timing of an agent that pings every PING seconds, swept every SWEEP seconds."""
    SWEEP = 15
    assert PING < FRESH < STALE
    for offset in range(SWEEP):  # when the sweep lands relative to the ping, in whole seconds
        m = PresenceModel()
        m.step(("connect",))
        t_ping = t_sweep = 0
        for now in range(0, 600):
            m.now = now
            if now == t_ping:
                m.step(("ping",))
                t_ping += PING
            if now == t_sweep + offset:
                m.step(("sweep",))
                t_sweep += SWEEP
            obs = m.step(("tick", 0))
            if now >= 1 and m.seen is not None:
                assert obs["connected"] and obs["online"], (offset, now)


def test_a_silent_agent_goes_offline_before_it_is_disconnected():
    m = PresenceModel()
    for op in [("connect",), ("ping",), ("tick", FRESH), ("tick", 0)]:
        obs = m.step(op)
    assert not obs["online"] and obs["connected"]  # offline on the page, still connected
    m.step(("tick", STALE - FRESH))
    obs = m.step(("sweep",))
    assert not obs["connected"] and not obs["seen"]  # then dropped, freeing the name
