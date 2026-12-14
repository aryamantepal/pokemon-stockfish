"""Wins, Wilson 95% intervals and per-seat fallbacks for the fallback-audit runs, with and without fallback battles.

    python results/fallback-audit-2026-12-10/analyse.py
"""

import json
import math
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
RUNS = ["arceus-vs-mewtwo", "arceuscpu-vs-mewtwo", "tinypolicy-vs-mewtwo", "tinypolicy-vs-mewtwo-retimed",
        "arceuscpu-vs-mewtwo-retimed", "arceus-vs-mewtwo-retimed"]


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def line(label: str, rows) -> str:
    n = len(rows)
    k = sum(1 for r in rows if r["outcome"] == "win")
    lo, hi = wilson(k, n)
    return f"| {label} | {k}/{n} | {100 * k / n:.1f}% | {100 * lo:.1f}% to {100 * hi:.1f}% |" if n else f"| {label} | 0/0 | | |"


def main() -> None:
    print("| run | wins/n | rate | Wilson 95% |")
    print("|---|---|---|---|")
    notes = []
    for run in RUNS:
        path = HERE / f"{run}.jsonl"
        if not path.exists():
            continue
        # Part 2 finished the run in a fresh process after the pause broke it (README); the -postpause-discarded
        # rows are left out.
        paths = [path] + [p for p in [HERE / f"{run}-part2.jsonl"] if p.exists()]
        rows = [json.loads(l) for p in paths for l in p.open() if l.strip()]
        rows = [r for r in rows if not r.get("unplayed")]
        clean = [r for r in rows if r["challenger_fallbacks"] == 0 and r["benchmark_fallbacks"] == 0]
        print(line(f"{run}, all", rows))
        print(line(f"{run}, no fallback battles", clean))
        for seat in ("challenger", "benchmark"):
            reasons = Counter()
            for r in rows:
                reasons.update(r[f"{seat}_fallback_reasons"])
            battles = sum(1 for r in rows if r[f"{seat}_fallbacks"])
            notes.append(f"{run} {seat}: {sum(r[f'{seat}_fallbacks'] for r in rows)} fallbacks in {battles} battles "
                         f"{dict(reasons) or ''}")
    print()
    print("\n".join(notes))


if __name__ == "__main__":
    main()
