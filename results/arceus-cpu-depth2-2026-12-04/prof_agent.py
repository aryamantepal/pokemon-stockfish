"""ArceusCPU with timers on every part of a decision, for profiling only. It patches the code at fed2578 (before #145's speedups).

Loaded by the local runner as a challenger file. In each worker it patches:
  - arena.local.Seat.decide: BattleState.from_poke_env, the whole decide
  - arena.runner.TimedAgentWrapper.choose_action: deepcopy, the harness's latency
  - SearchBot.choose_action (Mewtwo): its intervals, to see how much it overlaps ours
  - the search: opponent_view, replies, step_many (serialize, Node wait, parse, build results), evaluate, phases
and writes one JSON line per ArceusCPU decision to $PROF_LOG, and pickles each state to $PROF_STATES.
"""

from __future__ import annotations

import copy
import json
import os
import pickle
import threading
import time

import agents.pokechamp.search as search_mod
import agents.pokechamp_nollm.agent as nollm_mod
import arena.local as local_mod
import arena.runner as runner_mod
import pkmn_engine.showdown_sim as sim_mod
from agents.arceus_cpu.agent import ArceusCPU
from agents.v1_search.agent import SearchBot
from pkmn_engine.deterministic import battle_winner, link_views
from pkmn_engine.state import BattleField, BattleState, clone_state

LOG = os.environ.get("PROF_LOG", "")
STATES = os.environ.get("PROF_STATES", "")
now = time.perf_counter

_cur = {"rec": None}
_lock = threading.Lock()
_mewtwo = []  # (start, end) of Mewtwo's decisions, recent ones
_harness = {}  # thread-local-ish: last decide's timings, by thread ident


def rec():
    return _cur["rec"]


def add(key, dt, n=1):
    r = rec()
    if r is None:
        return
    with _lock:
        r[key] = r.get(key, 0.0) + dt * 1000
        r[key + "_n"] = r.get(key + "_n", 0) + n


# --- the simulator --------------------------------------------------------------------------------

_orig_send = sim_mod.ShowdownSimEngine._send


def _send(self, request, k=0):
    if not getattr(self, "_prof", False):
        return _orig_send(self, request, k)
    proc = self.procs[k]
    t0 = now()
    line_out = json.dumps(request) + "\n"
    t1 = now()
    with self._locks[k]:
        t2 = now()
        self._sent_at[k] = time.monotonic()
        try:
            proc.stdin.write(line_out)
            proc.stdin.flush()
            line = proc.stdout.readline()
            t3 = now()
            reply = json.loads(line or '{"error": "the Showdown sim process exited"}')
            t4 = now()
            self._answered[k] = True
        except (OSError, ValueError) as e:
            raise RuntimeError(f"the Showdown sim process failed: {e!r}") from e
        finally:
            self._sent_at[k] = None
    add("send_dumps", t1 - t0)
    add("send_lockwait", t2 - t1)
    add(f"send_node_w{k}", t3 - t2)
    add("send_loads", t4 - t3)
    add("send_bytes_out", len(line_out) / 1000, 0)
    add("send_bytes_in", len(line) / 1000, 0)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply


_orig_step_many = sim_mod.ShowdownSimEngine.step_many


def step_many(self, s1, s2, pairs, *, seed=None):
    if not getattr(self, "_prof", False):
        return _orig_step_many(self, s1, s2, pairs, seed=seed)
    t0 = now()
    if not all(any(not m.is_fainted for m in s.team) for s in (s1, s2)):
        return [sim_mod.ShowdownStepResult(state1=clone_state(s1), state2=clone_state(s2), winner=None) for _ in pairs]
    field = s1.field
    base = {
        "seed": self.rng.getrandbits(31) if seed is None else seed & 0x7fffffff,
        "field": {"weather": field.weather, "terrain": field.terrain},
        "sides": [sim_mod._side(s1, field.side_conditions), sim_mod._side(s2, field.opponent_side_conditions)],
    }
    choices = [[sim_mod._choice(s1, a1), sim_mod._choice(s2, a2)] for a1, a2 in pairs]
    t1 = now()
    n = min(len(self.procs), len(choices))
    if n > 1:
        size = -(-len(choices) // n)
        chunks = [choices[k:k + size] for k in range(0, len(choices), size)]
        futures = [self._pool.submit(self._send, {**base, "pairs": chunk}, k) for k, chunk in enumerate(chunks[1:], 1)]
        replies = [self._send({**base, "pairs": chunks[0]}, 0)]
        t1b = now()
        replies += [f.result() for f in futures]
        raw = [r for reply in replies for r in reply.get("results", ())]
    else:
        raw = self._send({**base, "pairs": choices}).get("results", ())
        t1b = now()
    t2 = now()
    if len(raw) != len(pairs):
        raise RuntimeError("the Showdown sim returned the wrong number of results")
    results = []
    tc = ta = tl = 0.0
    for r in raw:
        a = now()
        st1, st2 = clone_state(s1, opponent=False), clone_state(s2, opponent=False)
        b = now()
        sides = r["sides"]
        sim_mod._apply(st1, sides[0], BattleField(r["weather"], r["terrain"], sides[0]["conditions"], sides[1]["conditions"]))
        sim_mod._apply(st2, sides[1], BattleField(r["weather"], r["terrain"], sides[1]["conditions"], sides[0]["conditions"]))
        c = now()
        link_views(st1, st2, copy_unseen=True)
        st1.turn_number = st2.turn_number = max(s1.turn_number, s2.turn_number) + 1
        winner = battle_winner(st1, st2) if r["winner"] else None
        d = now()
        tc += b - a
        ta += c - b
        tl += d - c
        results.append(sim_mod.ShowdownStepResult(state1=st1, state2=st2, winner=winner, first=r["first"],
                                                  defaulted=tuple(r["defaulted"])))
    t3 = now()
    add("step_many", t3 - t0)
    add("step_prep", t1 - t0)
    add("step_wait_first", t1b - t1, 0)
    add("step_wait", t2 - t1, 0)
    add("step_build", t3 - t2, 0)
    add("build_clone", tc, 0)
    add("build_apply", ta, 0)
    add("build_link", tl, 0)
    add("pairs", 0, len(pairs))
    return results


sim_mod.ShowdownSimEngine._send = _send
sim_mod.ShowdownSimEngine.step_many = step_many


def timed(owner, name, key):
    orig = getattr(owner, name)

    def wrapper(*a, **k):
        t = now()
        try:
            return orig(*a, **k)
        finally:
            add(key, now() - t)
    setattr(owner, name, wrapper)
    return orig


_orig_eval = SearchBot.evaluate_state


def evaluate_state(self, a, b):
    if threading.current_thread().name.startswith("ArceusCPU"):
        t = now()
        try:
            return _orig_eval(self, a, b)
        finally:
            add("evaluate", now() - t)
    return _orig_eval(self, a, b)


SearchBot.evaluate_state = evaluate_state
timed(search_mod, "opponent_view", "opponent_view")

_orig_replies = SearchBot._replies


def _replies(engine, opp_state):
    t = now()
    try:
        return _orig_replies(engine, opp_state)
    finally:
        if threading.current_thread().name.startswith("ArceusCPU"):
            add("replies", now() - t)


SearchBot._replies = staticmethod(_replies)

_orig_heur = nollm_mod.HeuristicBot.choose_action


def heur(self, state):
    t = now()
    try:
        return _orig_heur(self, state)
    finally:
        if threading.current_thread().name.startswith(("agent-ArceusCPU", "ArceusCPU")):
            add("heuristic", now() - t)


nollm_mod.HeuristicBot.choose_action = heur

# depth 1 / depth 2 phases: _deepen's root call does depth 1 then the deeper turns
_orig_action_values = search_mod._action_values


def _action_values(engine, state, opp_state, depth, roles, reduce=min, samples=1, keep=None, interruptible=False,
                   report=None):
    if not interruptible and report is not None:
        t = now()
        try:
            return _orig_action_values(engine, state, opp_state, depth, roles, reduce, samples, keep, interruptible,
                                       report)
        finally:
            r = rec()
            if r is not None:
                r["d1_done_ms"] = (now() - r["_t0"]) * 1000
                r["d1_ms"] = (now() - t) * 1000
                r["n_actions"] = len(keep["candidates"]) if keep else None
                r["n_replies"] = len(keep["replies"]) if keep else None
    return _orig_action_values(engine, state, opp_state, depth, roles, reduce, samples, keep, interruptible, report)


search_mod._action_values = _action_values

_orig_minimax = search_mod.minimax


def minimax(*a, **k):
    r = rec()
    if r is not None:
        r["search_start_ms"] = (now() - r["_t0"]) * 1000
        r["_tt0"] = time.thread_time()
    try:
        return _orig_minimax(*a, **k)
    finally:
        if r is not None:
            r["search_end_ms"] = (now() - r["_t0"]) * 1000
            r["search_cpu_ms"] = (time.thread_time() - r["_tt0"]) * 1000


nollm_mod.minimax = minimax

# --- the harness ------------------------------------------------------------------------------------

_orig_decide = local_mod.Seat.decide
_orig_from = BattleState.from_poke_env.__func__


def decide(self):
    t = now()
    try:
        return _orig_decide(self)
    finally:
        if self.timed.name == "ArceusCPU":
            _harness["decide_ms"] = (now() - t) * 1000
            _flush()


def from_poke_env(cls, battle):
    t = now()
    try:
        return _orig_from(cls, battle)
    finally:
        if threading.current_thread().name.startswith("ThreadPoolExecutor"):
            _harness.setdefault("_from", {})[threading.get_ident()] = (now() - t) * 1000


local_mod.Seat.decide = decide
BattleState.from_poke_env = classmethod(from_poke_env)

_orig_choose = runner_mod.TimedAgentWrapper.choose_action


def wrapped_choose(self, state):
    if self.name != "ArceusCPU":
        t = now()
        try:
            with _lock:
                slot = [t, None]
                _mewtwo.append(slot)
                del _mewtwo[:-50]
            return _orig_choose(self, state)
        finally:
            slot[1] = now()
    t = now()
    copy.deepcopy(state)  # same work the wrapper does, timed separately
    tdc = now() - t
    t = now()
    out = _orig_choose(self, state)
    _harness["harness_ms"] = (now() - t) * 1000
    _harness["deepcopy_ms"] = tdc * 1000
    _harness["from_poke_env_ms"] = _harness.get("_from", {}).get(threading.get_ident())
    return out


runner_mod.TimedAgentWrapper.choose_action = wrapped_choose


def _flush():
    r = _cur.get("done")
    if r is None or not LOG:
        return
    _cur["done"] = None
    for k in ("decide_ms", "harness_ms", "deepcopy_ms", "from_poke_env_ms"):
        r[k] = _harness.get(k)
    r["decide_ms"] = _harness.get("decide_ms")
    with open(LOG, "a") as f:
        f.write(json.dumps({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if not k.startswith("_")}) + "\n")


class ProfArceusCPU(ArceusCPU):
    def __init__(self, name: str = "ArceusCPU"):
        super().__init__(name=name)

    def choose_action(self, state):
        t0 = now()
        r = {"_t0": t0, "turn": state.turn_number, "battle": state.battle_id, "load1": os.getloadavg()[0]}
        _cur["rec"] = r
        if STATES:
            with open(STATES, "ab") as f:
                pickle.dump(state, f)
        out = super().choose_action(state)
        t1 = now()
        r["agent_ms"] = (t1 - t0) * 1000
        with _lock:
            overlap = sum(max(0.0, min(e or t1, t1) - max(s, t0)) for s, e in _mewtwo)
        r["mewtwo_overlap_ms"] = overlap * 1000
        if self.decision_log:
            pass
        _cur["done"] = r
        return out

    @property
    def engine(self):
        e = ArceusCPU.engine.fget(self)
        e._prof = True
        return e

    @engine.setter
    def engine(self, value):
        self._engine = value

    def _answer_by_deadline(self, state, budget):
        r = rec()
        t = now()
        out = nollm_mod.PokeChampNoLLM._answer_by_deadline(self, state, budget)
        r["answer"] = out[1]
        r["deadline_wait_end_ms"] = (now() - r["_t0"]) * 1000
        return out

    def _wait(self, done, deadline):
        r = rec()
        r["wait_start_ms"] = (now() - r["_t0"]) * 1000
        super()._wait(done, deadline)
