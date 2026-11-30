"""Benchmarks for the search agents' hot paths, with fixed seeds and fixed positions.

    python scripts/bench.py run --runs 7 --out results/perf-2026-11-29/after-1.json
    python scripts/bench.py run --only det_step,evaluate_state --runs 5
    python scripts/bench.py report base-*.json --vs new-*.json

Every benchmark does the same work on every run (positions from ``tests/golden/perf_positions.json``, seeds fixed,
search agents given sample counts instead of time budgets). Each repeat records wall time, this process's CPU time
and the CPU time of its Node children (read with ``ps``, since ``getrusage`` only counts children that have exited),
and the load average when it started. The report gives median and interquartile range per metric, and, given a
second set of files, the speed-up of the median. Run both sides interleaved (A, B, A, B) when the machine is shared.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LANGFUSE_HOST", "")

import perf_golden  # noqa: E402
from pkmn_engine.deterministic import DeterministicEngine  # noqa: E402
from pkmn_engine.state import clone_state  # noqa: E402

MAX_SAMPLES = 4  # per sampling round count for SearchBot decisions in the fixed-work benchmarks


# --- measuring -------------------------------------------------------------------------------------


def _cpu_seconds(text: str) -> float:
    """``ps`` TIME (``[[h:]m:]s.cc``) as seconds."""
    total = 0.0
    for part in text.strip().split(":"):
        total = total * 60 + float(part)
    return total


def children_cpu() -> float:
    """CPU seconds used so far by this process's live descendants (the Node simulators)."""
    table = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,time="], capture_output=True, text=True).stdout.split("\n")
    rows = {}
    for line in table:
        parts = line.split()
        if len(parts) == 3:
            rows[int(parts[0])] = (int(parts[1]), parts[2])
    mine = {os.getpid()}
    grew = True
    while grew:
        grew = False
        for pid, (ppid, _) in rows.items():
            if ppid in mine and pid not in mine:
                mine.add(pid)
                grew = True
    mine.discard(os.getpid())
    return sum(_cpu_seconds(rows[pid][1]) for pid in mine)


def measure(fn: Callable[[], Any], work: float, unit: str) -> Dict[str, Any]:
    """Runs ``fn`` once. ``work`` is how many ``unit``s it does (for the per-second rate)."""
    load = os.getloadavg()[0]
    c0, t0, n0 = time.process_time(), time.perf_counter(), children_cpu()
    result = fn()
    wall, cpu, node = time.perf_counter() - t0, time.process_time() - c0, children_cpu() - n0
    return {"wall_s": wall, "cpu_s": cpu, "node_cpu_s": node, "work": work, "unit": unit, "load1": load, "extra": result}


# --- the workloads ---------------------------------------------------------------------------------


class Counting:
    """Wraps an engine and counts the steps asked of it (not timed: used for a separate pass)."""

    def __init__(self, engine):
        self._engine = engine
        self.steps = 0
        self.calls = 0

    def __getattr__(self, name):
        attr = getattr(self._engine, name)
        if name == "step":
            def step(*a, **k):
                self.steps += 1
                self.calls += 1
                return attr(*a, **k)
            return step
        if name == "step_many":
            def step_many(s1, s2, pairs, **k):
                self.steps += len(pairs)
                self.calls += 1
                return attr(s1, s2, pairs, **k)
            return step_many
        return attr


class Workloads:
    def __init__(self) -> None:
        from agents.v1_search.agent import SearchBot

        self.positions = perf_golden.load_positions()
        self.bot = SearchBot(engine=DeterministicEngine(seed=1))
        self.opps = [self.bot._opponent_view(s) for s in self.positions]
        engine = DeterministicEngine(seed=7)
        self.det_calls = []  # (state, opp, a, b)
        self.eval_pairs = []  # post-step (state1, state2) pairs
        for state, opp in zip(self.positions, self.opps):
            replies = SearchBot._replies(engine, opp)
            for a in state.get_legal_actions():
                for b in replies:
                    self.det_calls.append((state, opp, a, b))
        for state, opp, a, b in self.det_calls[::3]:
            r = engine.step(state, opp, a, b)
            self.eval_pairs.append((r.state1, r.state2))

    def det_step(self) -> Tuple[Callable, float, str]:
        engine = DeterministicEngine(seed=7)
        calls = self.det_calls

        def fn():
            step = engine.step
            for _ in range(10):
                for state, opp, a, b in calls:
                    step(state, opp, a, b)
        return fn, len(calls) * 10, "steps"

    def clone(self) -> Tuple[Callable, float, str]:
        states = self.positions * 20

        def fn():
            for s in states:
                clone_state(s)
        return fn, len(states), "clones"

    def evaluate_state(self) -> Tuple[Callable, float, str]:
        pairs, bot = self.eval_pairs, self.bot

        def fn():
            ev = bot.evaluate_state
            for _ in range(10):
                for s1, s2 in pairs:
                    ev(s1, s2)
        return fn, len(pairs) * 10, "evals"

    def showdown_step_many(self, workers: int = 1) -> Tuple[Callable, float, str]:
        from agents.pokechamp import search
        from agents.v1_search.agent import SearchBot
        from pkmn_engine.showdown_sim import ShowdownSimEngine

        engine = ShowdownSimEngine(seed=42, workers=workers)
        self._engines.append(engine)
        jobs = []
        for k, state in enumerate(self.positions):
            opp = search.opponent_view(state, engine)
            replies = SearchBot._replies(engine, opp)
            jobs.append((state, opp, [(a, b) for a in state.get_legal_actions() for b in replies], 1000 + k))
        engine.step_many(*jobs[0][:3], seed=1)  # Node start-up and the first require() are not the steady state
        total = sum(len(j[2]) for j in jobs)

        def fn():
            for state, opp, pairs, seed in jobs:
                engine.step_many(state, opp, pairs, seed=seed)
        return fn, total, "steps"

    def _warm(self, engine) -> None:
        """One round on a Node engine, so Node's start-up and first-use compilation are not in the timed region."""
        from agents.pokechamp import search
        from agents.v1_search.agent import SearchBot

        state = self.positions[3]
        opp = search.opponent_view(state, engine)
        pairs = [(a, b) for a in state.get_legal_actions()[:4] for b in SearchBot._replies(engine, opp)[:4]]
        for k in range(3):
            engine.step_many(state, opp, pairs, seed=k + 1)

    def searchbot(self, engine_kind: str) -> Tuple[Callable, float, str]:
        """One decision per position, fixed samples (no time budget): ms per decision and steps per decision."""
        import agents.v1_search.agent as v1
        from agents.v1_search.agent import SearchBot
        from pkmn_engine.showdown_sim import ShowdownSimEngine

        engine = ShowdownSimEngine(seed=42) if engine_kind == "showdown" else DeterministicEngine(seed=42)
        if engine_kind == "showdown":
            self._engines.append(engine)
            self._warm(engine)
        v1.ROUND_CAP_S = float("inf")
        counted = Counting(engine)
        bot = SearchBot(engine=counted, budget_ms=1e7, max_samples=MAX_SAMPLES)
        # SearchBot reads .engine and asks hasattr(engine, "step_many"): the proxy passes both through
        positions = self.positions

        def fn():
            for state in positions:
                bot.choose_action(state)
            return {"steps": counted.steps, "engine_calls": counted.calls}
        return fn, len(positions), "decisions"

    def arceus(self, engine_kind: str) -> Tuple[Callable, float, str]:
        from agents.arceus.agent import Arceus
        from pkmn_engine.showdown_sim import ShowdownSimEngine

        engine = ShowdownSimEngine(seed=42, workers=1) if engine_kind == "showdown" else DeterministicEngine(seed=42)
        if engine_kind == "showdown":
            self._engines.append(engine)
            self._warm(engine)
        counted = Counting(engine)
        agent = Arceus()
        agent._engine = counted
        positions = self.positions[:8]

        def fn():
            for state in positions:
                agent.choose_action(state)
            return {"steps": counted.steps, "engine_calls": counted.calls}
        return fn, len(positions), "decisions"

    def sim_battles(self) -> Tuple[Callable, float, str]:
        """Mewtwo (fast-sim engine, fixed samples) vs Alakazam on the fast battle simulator."""
        from agents.v0_heuristic.agent import HeuristicBot
        from agents.v1_search.agent import SearchBot
        from arena.sim import BattleSimulator

        def fn():
            for seed in range(6):
                searcher = SearchBot(engine=DeterministicEngine(seed=42), budget_ms=1e7, max_samples=MAX_SAMPLES)
                BattleSimulator(seed=seed).run_battle(searcher, HeuristicBot())
        return fn, 6, "battles"

    def local_battles(self) -> Tuple[Callable, float, str]:
        """Mewtwo (Showdown engine, fixed samples) vs Alakazam through arena.local on Showdown's own simulator."""
        import agents.v1_search.agent as v1
        from agents.v0_heuristic.agent import HeuristicBot
        from agents.v1_search.agent import SearchBot
        from arena.local import BattleHost, play_battle
        from arena.runner import TimedAgentWrapper
        from concurrent.futures import ThreadPoolExecutor

        v1.ROUND_CAP_S = float("inf")
        host, pool = BattleHost(), ThreadPoolExecutor(max_workers=2)
        mewtwo = SearchBot(budget_ms=1e7, max_samples=MAX_SAMPLES)
        self._engines.append(host)
        self._engines.append(mewtwo)
        ta, tb = TimedAgentWrapper(mewtwo, 600.0, reset_timeout_seconds=600.0, seed=1), TimedAgentWrapper(HeuristicBot(), 600.0, seed=2)

        def fn():
            for index in range(4):
                play_battle(host, ta, tb, index=index, seed=21, pool=pool)
        return fn, 4, "battles"

    _engines: List[Any] = []

    def close(self) -> None:
        for e in self._engines:
            try:
                e.close()
            except Exception:
                pass
        self._engines.clear()


BENCHES = {
    # name: (workloads method, args, default repeats)
    "det_step": ("det_step", (), 7),
    "clone_state": ("clone", (), 7),
    "evaluate_state": ("evaluate_state", (), 7),
    "showdown_step_many": ("showdown_step_many", (), 5),
    "searchbot_det": ("searchbot", ("det",), 5),
    "searchbot_showdown": ("searchbot", ("showdown",), 5),
    "arceus_det": ("arceus", ("det",), 3),
    "arceus_showdown": ("arceus", ("showdown",), 3),
    "sim_battles": ("sim_battles", (), 3),
    "local_battles": ("local_battles", (), 3),
}


def run(args: argparse.Namespace) -> None:
    names = args.only.split(",") if args.only else list(BENCHES)
    work = Workloads()
    out: Dict[str, Any] = {"label": args.label, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "python": sys.version.split()[0],
                           "cpus": os.cpu_count(), "load_at_start": os.getloadavg(), "benches": {}}
    for name in names:
        method, margs, default_runs = BENCHES[name]
        runs = args.runs or default_runs
        samples = []
        try:
            for _ in range(runs):
                fn, n, unit = getattr(work, method)(*margs)
                samples.append(measure(fn, n, unit))
                work.close()
        except Exception as e:  # a benchmark that can't run (no Showdown) is reported, not fatal
            out["benches"][name] = {"error": repr(e), "samples": samples}
            print(f"{name}: FAILED {e!r}", file=sys.stderr)
            work.close()
            continue
        out["benches"][name] = {"samples": samples}
        s = samples[len(samples) // 2]
        print(f"{name}: {s['work'] / s['wall_s']:.1f} {s['unit']}/s wall (one run, load {s['load1']:.1f})", file=sys.stderr)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(out, indent=1) + "\n")


# --- reporting -------------------------------------------------------------------------------------


def quartiles(xs: List[float]) -> Tuple[float, float, float]:
    xs = sorted(xs)
    if len(xs) < 2:
        return xs[0], xs[0], xs[0]
    q = statistics.quantiles(xs, n=4, method="inclusive")
    return q[0], statistics.median(xs), q[2]


def pool(files: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    pooled: Dict[str, List[Dict[str, Any]]] = {}
    for f in files:
        for name, b in json.loads(Path(f).read_text())["benches"].items():
            pooled.setdefault(name, []).extend(b.get("samples", []))
    return pooled


def rate(samples: List[Dict[str, Any]], key: str) -> List[float]:
    """Per-run throughput: work per second of wall time, of this process's CPU, or of CPU in this process plus Node."""
    out = []
    for s in samples:
        t = {"wall": s["wall_s"], "cpu": s["cpu_s"], "total_cpu": s["cpu_s"] + s["node_cpu_s"]}[key]
        if t > 0:
            out.append(s["work"] / t)
    return out


def report(args: argparse.Namespace) -> None:
    a = pool(args.files)
    b = pool(args.vs) if args.vs else None
    print("| bench | unit/s (wall) median [IQR] | unit/s (CPU, python+node) median [IQR] | n | load |" + (" speedup wall | speedup CPU |" if b else ""))
    print("|---|---|---|---|---|" + ("---|---|" if b else ""))
    for name, samples in a.items():
        if not samples:
            continue
        unit = samples[0]["unit"]
        row = []
        for side, data in (("a", samples), ("b", b.get(name, []) if b else [])):
            if not data:
                row.append(None)
                continue
            wall, cpu = quartiles(rate(data, "wall")), quartiles(rate(data, "total_cpu"))
            row.append((wall, cpu, len(data), statistics.median(s["load1"] for s in data)))
        if args.vs and row[1] is None:
            continue

        def fmt(q):
            return f"{q[1]:,.1f} [{q[0]:,.1f}-{q[2]:,.1f}]"
        for label, r in (("", row[0]), (" (vs)", row[1])):
            if r is None:
                continue
            line = f"| {name}{label} ({unit}) | {fmt(r[0])} | {fmt(r[1])} | {r[2]} | {r[3]:.1f} |"
            if b and label:
                line += f" {r[0][1] / row[0][0][1]:.2f}x | {r[1][1] / row[0][1][1]:.2f}x |"
            elif b:
                line += " | |"
            print(line)
        extras = [s["extra"] for s in samples if s.get("extra")]
        if extras:
            print(f"|  ↳ {name} work counts | {extras[0]} | | | |" + (" | |" if b else ""))
        if b and b.get(name):
            extras = [s["extra"] for s in b[name] if s.get("extra")]
            if extras:
                print(f"|  ↳ {name} (vs) work counts | {extras[0]} | | | |" + (" | |" if b else ""))


def ab(args: argparse.Namespace) -> None:
    """Runs this checkout and ``--base`` (another checkout holding bench.py) alternately, one repeat each per round,
    so both sides see the same load. Writes ``<outdir>/base-N.json`` and ``new-N.json``; ``report`` pools them."""
    out = Path(args.outdir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sides = [("base", Path(args.base)), ("new", ROOT)]
    for n in range(args.rounds):
        for label, root in (sides if n % 2 == 0 else sides[::-1]):  # alternate who goes first
            cmd = [sys.executable, str(root / "scripts" / "bench.py"), "run", "--runs", "1", "--label", label, "--out", str(out / f"{label}-{n}.json")]
            if args.only:
                cmd += ["--only", args.only]
            subprocess.run(cmd, cwd=root, check=True, stderr=subprocess.DEVNULL)
        print(f"round {n + 1}/{args.rounds} done, load {os.getloadavg()[0]:.1f}", file=sys.stderr)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--runs", type=int, default=0, help="repeats per benchmark (default: per benchmark)")
    r.add_argument("--only", default="", help="comma-separated benchmark names")
    r.add_argument("--out", default="")
    r.add_argument("--label", default="")
    r.set_defaults(fn=run)
    a = sub.add_parser("ab")
    a.add_argument("--base", required=True, help="a checkout of the code to compare against, with scripts/bench.py in it")
    a.add_argument("--rounds", type=int, default=5)
    a.add_argument("--only", default="")
    a.add_argument("--outdir", required=True)
    a.set_defaults(fn=ab)
    rep = sub.add_parser("report")
    rep.add_argument("files", nargs="+")
    rep.add_argument("--vs", nargs="+", help="a second set of result files to compare against the first")
    rep.set_defaults(fn=report)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
