"""Battles per hour of the server path and the local runner at several worker counts.

    python results/fast-runner-2026-11-26/speed.py --server localhost:18123

Each run is one `python -m arena.run` command, timed from launch to exit (so it includes starting the worker
processes and Node), and appends one JSON line to speed.jsonl: the pair, engine, workers, battles, wall seconds,
battles per hour, the challenger's timeouts and random moves, the lookahead fast-sim fallbacks counted in the
run's log, and the load average before the run. Run it with nothing else of yours on the machine.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PY = sys.executable

# (challenger, benchmark, clock seconds, label)
PAIRS = {
    "v1-vs-v0": ("v1-search", "v0-heuristic", 0.5),
    "arceus-vs-v1": ("v2-pokechamp", "v1-search", 10.0),
}
# battles to play for each worker count (more workers need more battles to reach a steady state)
BATTLES = {
    "v1-vs-v0": {0: 30, 1: 30, 2: 40, 4: 60, 6: 90, 8: 120, 10: 150},
    "arceus-vs-v1": {0: 10, 1: 10, 2: 16, 4: 24, 6: 36, 8: 48, 10: 60},
}


def run(pair: str, workers: int, server: str, out: Path) -> dict:
    challenger, benchmark, clock = PAIRS[pair]
    n = BATTLES[pair][workers]
    engine = "showdown" if workers == 0 else "local"
    stem = f"speed-{pair}-{'server' if workers == 0 else f'local{workers}'}"
    jsonl, log = HERE / f"{stem}.jsonl", HERE / f"{stem}.out"
    cmd = [PY, "-m", "arena.run", "--challenger", challenger, "--benchmark", benchmark, "--engine", engine,
           "--matches", str(n), "--timeout", str(clock), "--results-jsonl", str(jsonl)]
    cmd += ["--server", server] if workers == 0 else ["--workers", str(workers)]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "LANGFUSE_HOST": "", "LANGFUSE_BASE_URL": ""}
    load = os.getloadavg()
    started = time.monotonic()
    with open(log, "w") as f:
        code = subprocess.run(cmd, cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT).returncode
    wall = time.monotonic() - started
    rows = [json.loads(l) for l in jsonl.read_text().splitlines() if l.strip()] if jsonl.exists() else []
    text = log.read_text(errors="replace")
    result = {
        "pair": pair, "engine": engine, "workers": workers or 1, "battles": len(rows), "wall_s": round(wall, 1),
        "battles_per_hour": round(len(rows) / wall * 3600, 1), "exit": code,
        "timeouts": sum(r["timeouts"] for r in rows), "random_moves": sum(r["random_moves"] for r in rows),
        "fallbacks": text.count("using the fast sim"), "wins": sum(r["outcome"] == "win" for r in rows),
        "mean_decision_ms": round(sum(r["latency_mean_ms"] for r in rows) / max(1, len(rows)), 1),
        "max_decision_ms": max((r["latency_max_ms"] for r in rows), default=0),
        "load_before": [round(x, 2) for x in load], "cmd": " ".join(cmd[1:]),
    }
    with open(out, "a") as f:
        f.write(json.dumps(result) + "\n")
    print(json.dumps(result), flush=True)
    return result


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--server", default="localhost:18123")
    p.add_argument("--pairs", nargs="*", default=list(PAIRS))
    p.add_argument("--workers", nargs="*", type=int, default=[0, 1, 2, 4, 8], help="0 is the server path")
    p.add_argument("--out", default=str(HERE / "speed.jsonl"))
    args = p.parse_args()
    for pair in args.pairs:
        for workers in args.workers:
            run(pair, workers, args.server, Path(args.out))


if __name__ == "__main__":
    main()
