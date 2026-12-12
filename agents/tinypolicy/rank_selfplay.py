"""Value net v1's self-play data (#198): fresh Arceus battles, each decision logged with Arceus's root search.

    python -m agents.tinypolicy.rank_selfplay --battles 10 --workers 1 --seed 198400 --out data/rank-selfplay

Plays ``--battles`` real Showdown battles on the local runner (``arena.local``, no server) between
``agents/arceus_traced`` (Arceus at its fixed setting, keeping each decision's root search) and ``--opponent``:
``arceus`` (the default: the traced Arceus again, so both sides carry search values) or ``mewtwo`` (``v1-search``,
whose lines have no ``search``). The clock is ``--timeout`` (10 s, Arceus's hosted clock) for both seats.

v0 trained on logs from before the Mewtwo timing fix (#196) and could not split a mirror match's fallbacks by seat.
This runs on the current code, and every line of the decision log carries both seats' fallbacks for its battle.

Writes, in ``--out`` (the layout ``value_data.py`` and ``rank_data.py`` read):

- ``<run>/``: the decision shards (``arena/decision_log.py``); each line has ``fallbacks``, and Arceus's own moves a
  ``search`` (``agents.pokechamp_nollm.agent.search_record``);
- ``<run>.results.jsonl``: the per-battle records, with each seat's fallbacks by reason;
- ``<run>.battles.jsonl``: one line per battle: ``tag`` (``clean`` when neither seat fell back to the fast sim, else
  ``fallback``), each seat's fallbacks by reason, and the decisions logged per side, with a search, and on the fast sim;
- ``<run>.summary.json``: the command, wall time, battles per hour, decisions, fallbacks, timeouts, the load average
  sampled every 15 s, and what a run of N hours on 1 or K workers would make at the measured rate.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from arena.decision_log import SHARD_SUFFIX, new_run_id, read_decisions

TRACED = "agents/arceus_traced/agent.py"
OPPONENTS = {"arceus": TRACED, "mewtwo": "v1-search"}
TIMEOUT_S = 10.0  # arena.bots.DECISION_TIMEOUTS["Arceus"]
LOAD_EVERY_S = 15.0
SEATS = ("challenger", "benchmark")
ESTIMATE_HOURS = (1, 4, 8)
ESTIMATE_WORKERS = (1, 2, 4)


class LoadSampler:
    """The 1-minute load average every ``every`` seconds on a daemon thread, while the run goes."""

    def __init__(self, every: float = LOAD_EVERY_S):
        self.every = every
        self.samples: List[Tuple[float, float]] = []  # (seconds since start, 1-minute load average)
        self._stop = threading.Event()
        self._start = time.monotonic()
        self._thread = threading.Thread(target=self._run, name="load-sampler", daemon=True)

    def _run(self) -> None:
        while True:
            self.samples.append((round(time.monotonic() - self._start, 1), round(os.getloadavg()[0], 2)))
            if self._stop.wait(self.every):
                return

    def __enter__(self) -> LoadSampler:
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop.set()
        self._thread.join()

    def summary(self) -> Dict[str, Any]:
        loads = [v for _, v in self.samples]
        return {"every_s": self.every, "samples": len(loads), "cores": os.cpu_count(),
                "mean": round(sum(loads) / len(loads), 2) if loads else None,
                "min": min(loads, default=None), "max": max(loads, default=None)}


# --- Tagging -----------------------------------------------------------------------------------------------------


def seat_reasons(record: Mapping[str, Any], seat: str) -> Dict[str, int]:
    """One seat's fast-sim fallbacks in a battle by reason, from its per-battle record."""
    reasons = record.get(f"{seat}_fallback_reasons")
    if reasons is None:
        raise ValueError(f"{record.get('battle_id')}: the record has no {seat}_fallback_reasons (written before #196?)")
    return {str(r): int(n) for r, n in reasons.items()}


def tag_record(record: Mapping[str, Any]) -> Dict[str, Any]:
    """A battle's tag and per-seat fallbacks: ``clean`` when neither seat decided anything on the fast sim."""
    reasons = {seat: seat_reasons(record, seat) for seat in SEATS}
    counts = {seat: sum(r.values()) for seat, r in reasons.items()}
    return {"tag": "fallback" if any(counts.values()) else "clean",
            "fallbacks": counts, "fallback_reasons": reasons}


def decision_counts(paths: Sequence[Path]) -> Dict[str, Dict[str, Counter[str]]]:
    """Per battle id and side: decisions logged, not the agent's own move, with a ``search``, searched on the fast
    sim, and with two or more legal actions."""
    out: Dict[str, Dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
    for row in read_decisions(paths):
        c = out[row["battle_id"]][row["side"]]
        c["decisions"] += 1
        c["not_own"] += 0 if row.get("own") else 1
        search = row.get("search")
        c["searched"] += search is not None
        c["searched_fast"] += search is not None and search.get("engine") == "fast"
        c["rankable"] += len(row.get("legal") or []) >= 2
    return out


def tag_battles(records: Sequence[Mapping[str, Any]],
                counts: Mapping[str, Mapping[str, Mapping[str, int]]]) -> List[Dict[str, Any]]:
    """One line per battle record: its tag, each seat's fallbacks, and its decision counts per side."""
    lines = []
    for record in records:
        bid = record["battle_id"]
        sides = counts.get(bid, {})
        lines.append({
            "battle_id": bid, "outcome": record["outcome"], "turns": record["turns"],
            "challenger": record["challenger"], "benchmark": record["benchmark"],
            **tag_record(record),
            "timeouts": record.get("timeouts", 0), "random_moves": record.get("random_moves", 0),
            "agent_exceptions": record.get("agent_exceptions", 0),
            "decisions": {side: dict(sides.get(side, {})) for side in SEATS},
        })
    return lines


# --- The size of a later run -------------------------------------------------------------------------------------


def estimate(battles: int, wall_s: float, workers: int, decisions: int, searched: int, shard_bytes: int,
             hours: Sequence[int] = ESTIMATE_HOURS, worker_counts: Sequence[int] = ESTIMATE_WORKERS) -> Dict[str, Any]:
    """What a run of each length on each worker count would make at this run's rate per worker. Only the run's own
    worker count is measured; the rest assume each worker keeps that rate, which a busier Mac will not."""
    if battles <= 0 or wall_s <= 0:
        return {}
    per_worker = battles / (wall_s / 3600) / workers
    table = []
    for k in worker_counts:
        for h in hours:
            n = math.floor(per_worker * k * h)
            table.append({"workers": k, "hours": h, "battles": n, "decisions": round(n * decisions / battles),
                          "searched_decisions": round(n * searched / battles),
                          "disk_mb": round(n * shard_bytes / battles / 1e6, 1),
                          "measured": k == workers})
    return {"battles_per_hour_per_worker": round(per_worker, 1), "measured_workers": workers, "table": table}


def markdown(summary: Mapping[str, Any]) -> str:
    s = summary
    lines = [
        f"Run {s['run']}: {s['battles_played']} of {s['battles_requested']} battles ({s['matchup']}) in "
        f"{s['wall_s']:.0f} s on {s['workers']} worker(s): {s['battles_per_hour']:.1f} battles/hour.",
        f"Decisions logged: {s['decisions']} ({s['searched_decisions']} with a search, "
        f"{s['searched_fast']} of them on the fast sim; {s['not_own']} not the agent's own move).",
        f"Battles: {s['tags'].get('clean', 0)} clean, {s['tags'].get('fallback', 0)} with a fallback. "
        f"Fallback decisions: challenger {s['fallback_reasons']['challenger'] or 'none'}, "
        f"benchmark {s['fallback_reasons']['benchmark'] or 'none'}.",
        f"Timeouts: challenger {s['timeouts']['challenger']}, benchmark {s['timeouts']['benchmark']}; "
        f"dropped battles: {s['dropped_battles']}. Load average: mean {s['load']['mean']}, max {s['load']['max']} "
        f"on {s['load']['cores']} cores.",
    ]
    est = s.get("estimate") or {}
    if est:
        lines += ["", f"At {est['battles_per_hour_per_worker']} battles/hour per worker (measured on "
                      f"{est['measured_workers']}; other worker counts assume the same rate per worker):", "",
                  "| workers | hours | battles | decisions | with a search | disk (MB) |", "|---|---|---|---|---|---|"]
        lines += [f"| {r['workers']}{'' if r['measured'] else '*'} | {r['hours']} | {r['battles']:,} | "
                  f"{r['decisions']:,} | {r['searched_decisions']:,} | {r['disk_mb']} |" for r in est["table"]]
        lines += ["", "\\* extrapolated, not measured."]
    return "\n".join(lines) + "\n"


# --- The run -----------------------------------------------------------------------------------------------------


def run(battles: int, workers: int, seed: int, out: Path, opponent: str = "arceus", timeout: float = TIMEOUT_S,
        first_battle: int = 1, log_sides: Sequence[str] = SEATS, argv: Optional[Sequence[str]] = None,
        tournament: Any = None) -> Dict[str, Any]:
    """Plays the battles and writes the files the module docstring lists. Returns the summary.

    ``tournament`` stands in for ``arena.local.run_local_tournament`` in tests."""
    if opponent not in OPPONENTS:
        raise ValueError(f"unknown opponent {opponent!r}: use one of {sorted(OPPONENTS)}")
    if tournament is None:
        from arena.local import run_local_tournament as tournament
    from arena.run import battle_timeout

    out.mkdir(parents=True, exist_ok=True)
    run_id = new_run_id()
    log_dir = out / run_id
    results = out / f"{run_id}.results.jsonl"
    started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    t0 = time.monotonic()
    with LoadSampler() as load:
        stats = tournament(
            challenger=TRACED, benchmark=OPPONENTS[opponent], matches=battles, workers=workers,
            timeout_seconds=timeout, battle_timeout_seconds=battle_timeout(None, timeout), seed=seed,
            results_jsonl=str(results), decision_log=str(log_dir), log_sides=tuple(log_sides),
            first_battle=first_battle, run_id=run_id,
        )
    wall = time.monotonic() - t0

    records = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if results.exists() else []
    shards = sorted(log_dir.glob(f"*{SHARD_SUFFIX}")) if log_dir.exists() else []
    counts = decision_counts(shards)
    lines = tag_battles(records, counts)
    (out / f"{run_id}.battles.jsonl").write_text("".join(json.dumps(b) + "\n" for b in lines), encoding="utf-8")

    total: Counter[str] = Counter()
    for sides in counts.values():
        for c in sides.values():
            total.update(c)
    reasons = {seat: dict(sum((Counter(b["fallback_reasons"][seat]) for b in lines), Counter())) for seat in SEATS}
    shard_bytes = sum(p.stat().st_size for p in shards)
    played = len(records)
    summary: Dict[str, Any] = {
        "issue": 198, "run": run_id, "started_utc": started_at,
        "command": " ".join(["python -m agents.tinypolicy.rank_selfplay", *(argv or [])]),
        "matchup": f"Arceus v {'Arceus' if opponent == 'arceus' else 'Mewtwo'}",
        "challenger": TRACED, "benchmark": OPPONENTS[opponent], "seed": seed, "first_battle": first_battle,
        "timeout_s": timeout, "workers": workers, "log_sides": list(log_sides),
        "battles_requested": battles, "battles_played": played, "dropped_battles": stats.stalled_battles,
        "wall_s": round(wall, 1),
        "battles_per_hour": round(played / (wall / 3600), 2) if wall > 0 else 0.0,
        "decisions": total["decisions"], "searched_decisions": total["searched"],
        "searched_fast": total["searched_fast"], "rankable_decisions": total["rankable"],
        "not_own": total["not_own"],
        "tags": dict(Counter(b["tag"] for b in lines)),
        "fallback_reasons": reasons,
        "timeouts": {"challenger": stats.challenger_timeouts, "benchmark": stats.benchmark_timeouts},
        "forfeits": {"challenger": stats.challenger_forfeits, "benchmark": stats.benchmark_forfeits},
        "agent_exceptions": {"challenger": stats.challenger_errors, "benchmark": stats.benchmark_errors},
        "challenger_wins": stats.challenger_wins, "draws": stats.draws,
        "avg_turns": round(stats.avg_turns, 1), "shard_bytes": shard_bytes,
        "load": load.summary(), "load_samples": load.samples,
        "machine": {"platform": platform.platform(), "python": platform.python_version(), "cores": os.cpu_count()},
        "estimate": estimate(played, wall, max(1, min(workers, battles)), total["decisions"], total["searched"],
                             shard_bytes),
    }
    (out / f"{run_id}.summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(description="Self-play battles logged with Arceus's root search, for value net v1 "
                                            "(#198).")
    p.add_argument("--battles", type=int, required=True)
    p.add_argument("--workers", type=int, default=1, help="Battle processes; each also runs Node for both agents.")
    p.add_argument("--seed", type=int, required=True, help="Fixes each battle's teams and rolls (with its number).")
    p.add_argument("--out", required=True, help="Directory for the run's shards, records, battle tags and summary.")
    p.add_argument("--opponent", choices=sorted(OPPONENTS), default="arceus")
    p.add_argument("--timeout", type=float, default=TIMEOUT_S, help="Decision clock in seconds, both seats.")
    p.add_argument("--first-battle", type=int, default=1,
                   help="Number of the first battle: a later run from N+1 plays new battles on the same seed.")
    p.add_argument("--log-sides", choices=("both", "challenger"), default="both")
    args = p.parse_args(argv)
    sides = SEATS if args.log_sides == "both" else ("challenger",)
    summary = run(args.battles, args.workers, args.seed, Path(args.out), args.opponent, args.timeout,
                  args.first_battle, sides, argv)
    print(markdown(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
