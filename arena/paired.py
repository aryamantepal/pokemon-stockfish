"""Compare two runs that played the same seeds: ``python -m arena.paired A.jsonl B.jsonl``.

With ``--engine local`` and the same ``--seed``, battle ``i`` of each run gets the same teams on each side and starts
from the same simulator seed (``arena/local.py``), so two challengers can be compared battle by battle against one
benchmark, which takes the luck of the teams out of the difference. Give each run's ``--results-jsonl``; battles are
paired by ``battle_id`` (a battle that one run dropped is left out of both).

It reports each run's score (a win is 1, a draw 0.5) with a Wilson 95% interval, the paired difference A minus B with a
95% interval from the spread of the per-battle differences, and McNemar's exact two-sided p-value on the battles one
run won and the other lost. Runs with different seeds are not paired: use ``arena.stats.difference_interval`` for those.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from arena.stats import Z95, wilson_interval

SCORES = {"win": 1.0, "draw": 0.5, "loss": 0.0}


@dataclass
class Paired:
    n: int
    score_a: float
    score_b: float
    a_only: int  # battles A won and B lost
    b_only: int  # battles B won and A lost
    difference: float  # mean of A's score minus B's, per battle
    low: float  # 95% interval of the difference
    high: float
    p_value: float  # McNemar's exact test on a_only and b_only


def read_scores(path: Path) -> Dict[str, float]:
    """Battle id to the challenger's score, from a ``--results-jsonl`` file."""
    out: Dict[str, float] = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                row = json.loads(line)
                out[str(row["battle_id"])] = SCORES[row["outcome"]]
    return out


def mcnemar_p(a_only: int, b_only: int) -> float:
    """Two-sided exact p-value that A-only and B-only wins are equally likely."""
    n = a_only + b_only
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(a_only, b_only) + 1)) / (1 << n)  # int / int stays exact for any n
    return min(1.0, 2 * tail)


def compare(a: Dict[str, float], b: Dict[str, float]) -> Paired:
    keys = sorted(set(a) & set(b))
    n = len(keys)
    if n == 0:
        raise ValueError("the runs share no battle ids: were they played with the same --seed and --engine local?")
    diffs = [a[k] - b[k] for k in keys]
    mean = sum(diffs) / n
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1)) if n > 1 else 0.0
    half = Z95 * sd / math.sqrt(n)
    a_only = sum(1 for k in keys if a[k] == 1.0 and b[k] == 0.0)
    b_only = sum(1 for k in keys if b[k] == 1.0 and a[k] == 0.0)
    return Paired(n, sum(a[k] for k in keys), sum(b[k] for k in keys), a_only, b_only, mean, mean - half, mean + half,
                  mcnemar_p(a_only, b_only))


def _rate(score: float, n: int) -> str:
    low, high = wilson_interval(round(score), n)
    return f"{score:g}/{n} ({100 * score / n:.1f}%, 95% {100 * low:.1f}% to {100 * high:.1f}%)"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Paired comparison of two runs played with the same seeds.")
    p.add_argument("a", type=Path, help="--results-jsonl of run A")
    p.add_argument("b", type=Path, help="--results-jsonl of run B")
    args = p.parse_args(argv)
    a, b = read_scores(args.a), read_scores(args.b)
    r = compare(a, b)
    dropped: List[str] = sorted(set(a) ^ set(b))
    print(f"{r.n} paired battles" + (f" ({len(dropped)} in only one run, left out)" if dropped else ""))
    print(f"A {args.a}: {_rate(r.score_a, r.n)}")
    print(f"B {args.b}: {_rate(r.score_b, r.n)}")
    print(f"A minus B: {100 * r.difference:+.1f} points, 95% {100 * r.low:+.1f} to {100 * r.high:+.1f}; "
          f"A won and B lost {r.a_only}, the reverse {r.b_only}, McNemar p = {r.p_value:.3g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
