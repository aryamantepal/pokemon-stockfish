"""Compare per-battle JSONL files of the same agent pair played through different runners.

    python results/fast-runner-2026-11-26/compare.py server=fid-b-server.jsonl local1=fid-b-local1.jsonl ...

The first file is the reference. Each other file is compared with it: win rate (Wilson 95% interval and a pooled
two-proportion z-test), turns per battle (Welch z-test, normal approximation), and the clock counters. A file can
be followed by ``:log`` (``label=file.jsonl:file.out``): the log is searched for the lookahead fallbacks to the fast
sim (the "using the fast sim" warnings), which is how the server path reports them. The local runner also writes
them into the JSONL.
"""

from __future__ import annotations

import json
import math
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arena.stats import two_proportion_z, wilson_interval  # noqa: E402


def load(spec: str):
    label, _, rest = spec.partition("=")
    path, _, log = rest.partition(":")
    rows = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
    fallbacks = None
    if log:
        fallbacks = sum("using the fast sim" in l for l in Path(log).read_text(errors="replace").splitlines())
    elif rows and "challenger_fallbacks" in rows[0]:
        fallbacks = sum(r["challenger_fallbacks"] + r["benchmark_fallbacks"] for r in rows)
    return label, rows, fallbacks


def welch(a, b):
    se = math.sqrt(statistics.variance(a) / len(a) + statistics.variance(b) / len(b))
    z = (statistics.mean(a) - statistics.mean(b)) / se
    return z, math.erfc(abs(z) / math.sqrt(2))


def main(specs):
    runs = [load(s) for s in specs]
    ref = runs[0]
    print("| run | battles | challenger wins | win rate (Wilson 95%) | vs reference z, p | turns per battle (mean, SD) | "
          "vs reference z, p | mean / max decision ms | timeouts | random moves | exceptions | fast-sim fallbacks |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for label, rows, fallbacks in runs:
        n = len(rows)
        wins = sum(r["outcome"] == "win" for r in rows)
        lo, hi = wilson_interval(wins, n)
        turns = [r["turns"] for r in rows]
        if rows is ref[1]:
            zw, zt = "(reference)", "(reference)"
        else:
            z, p = two_proportion_z(wins, n, sum(r["outcome"] == "win" for r in ref[1]), len(ref[1]))
            zw = f"{z:+.2f}, {p:.2f}"
            z, p = welch(turns, [r["turns"] for r in ref[1]])
            zt = f"{z:+.2f}, {p:.2f}"
        mean_ms = statistics.mean(r["latency_mean_ms"] for r in rows)
        max_ms = max(r["latency_max_ms"] for r in rows)
        print(f"| {label} | {n} | {wins} | {wins / n * 100:.1f}% ({lo * 100:.1f}-{hi * 100:.1f}%) | {zw} | "
              f"{statistics.mean(turns):.1f}, {statistics.stdev(turns):.1f} | {zt} | {mean_ms:,.1f} / {max_ms:,.0f} | "
              f"{sum(r['timeouts'] for r in rows)} | {sum(r['random_moves'] for r in rows)} | "
              f"{sum(r['agent_exceptions'] for r in rows)} | {'n/a' if fallbacks is None else fallbacks} |")


if __name__ == "__main__":
    main(sys.argv[1:])
