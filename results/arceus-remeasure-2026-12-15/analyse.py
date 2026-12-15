"""Win rates, the paired gap, the fallback-free subset and fallbacks per seat: python analyse.py <dir with the two jsonl>."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.paired import SCORES, compare  # noqa: E402
from arena.stats import wilson_interval  # noqa: E402

ARMS = ("arceus", "arceuscpu")


def load(path: Path) -> dict:
    return {r["battle_id"]: r for r in map(json.loads, filter(str.strip, path.open()))}


def clean(r: dict) -> bool:
    return not (r["challenger_fallbacks"] or r["benchmark_fallbacks"] or r["timeouts"] or r["random_moves"]
                or r["agent_exceptions"] or r["unplayed"])


def rate(rows: list) -> str:
    n, wins = len(rows), sum(r["outcome"] == "win" for r in rows)
    low, high = wilson_interval(wins, n)
    return f"{wins}/{n} ({100 * wins / max(n, 1):.1f}%, {100 * low:.1f} to {100 * high:.1f})"


def paired(a: dict, b: dict, keys: set) -> str:
    p = compare({k: SCORES[a[k]["outcome"]] for k in keys}, {k: SCORES[b[k]["outcome"]] for k in keys})
    return (f"n={p.n}, {100 * p.difference:+.1f} points ({100 * p.low:+.1f} to {100 * p.high:+.1f}), "
            f"discordant {p.a_only}/{p.b_only}, McNemar p={p.p_value:.3g}")


runs = {arm: load(Path(sys.argv[1]) / f"{arm}.jsonl") for arm in ARMS}
for arm, rows in runs.items():
    rs = list(rows.values())
    print(f"{arm}: {rate(rs)}; fallback-free {rate([r for r in rs if clean(r)])}")
    print(f"  outcomes {dict(Counter(r['outcome'] for r in rs))}, timeouts {sum(r['timeouts'] for r in rs)}, "
          f"random moves {sum(r['random_moves'] for r in rs)}, exceptions {sum(r['agent_exceptions'] for r in rs)}, "
          f"unplayed {sum(r['unplayed'] for r in rs)}")
    print(f"  decision mean {sum(r['latency_mean_ms'] for r in rs) / len(rs):.0f} ms, max "
          f"{max(r['latency_max_ms'] for r in rs):.0f} ms; battles with a decision over 500 ms: "
          f"{sum(r['latency_max_ms'] > 500 for r in rs)}")
    for seat in ("challenger", "benchmark"):
        why = Counter()
        for r in rs:
            why.update(r[f"{seat}_fallback_reasons"])
        print(f"  {seat} fallbacks: {sum(why.values())} in {sum(r[f'{seat}_fallbacks'] > 0 for r in rs)} battles {dict(why)}")
a, b = (runs[arm] for arm in ARMS)
both = set(a) & set(b)
print(f"arceus minus arceuscpu: {paired(a, b, both)}")
print(f"  fallback-free in both: {paired(a, b, {k for k in both if clean(a[k]) and clean(b[k])})}")
