"""Summary of #198 step 3 rerun on #206's runner: ArceusValue vs Arceus against Mewtwo on the same seeds.

Step 3's summarize.py (results/value-net-v0-2026-12-11/step3/) with the same analysis; the arms ran one after the
other here, so the load average, start and end are read per arm.
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.paired import compare, read_scores  # noqa: E402
from arena.stats import wilson_interval  # noqa: E402

S = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
A, B = S / "arceus-value.jsonl", S / "arceus-plain.jsonl"


def records(path):
    return {r["battle_id"]: r for r in map(json.loads, filter(str.strip, open(path)))}


ra, rb = records(A), records(B)
paired = compare(read_scores(A), read_scores(B))
shared = sorted(set(ra) & set(rb))
out = {"paired_battles": paired.n, "only_in_one_run": sorted(set(ra) ^ set(rb))}
for name, recs in (("arceus_value", ra), ("arceus", rb)):
    rs = [recs[k] for k in shared]
    outcomes = Counter(r["outcome"] for r in rs)
    wins = outcomes["win"] + 0.5 * outcomes["draw"]
    lo, hi = wilson_interval(round(wins), len(rs))
    fb = {seat: {"decisions": sum(r[f"{seat}_fallbacks"] for r in rs),
                 "battles": sum(1 for r in rs if r[f"{seat}_fallbacks"]),
                 "reasons": dict(sum((Counter(r[f"{seat}_fallback_reasons"]) for r in rs), Counter()))}
          for seat in ("challenger", "benchmark")}
    out[name] = {
        "outcomes": dict(outcomes), "score": wins, "n": len(rs), "rate": wins / len(rs), "wilson95": [lo, hi],
        "fallbacks": fb,
        "challenger_timeouts": sum(r["timeouts"] for r in rs), "challenger_random_moves": sum(r["random_moves"] for r in rs),
        "agent_exceptions": sum(r["agent_exceptions"] for r in rs), "unplayed": sum(1 for r in rs if r["unplayed"]),
        "latency_mean_ms": sum(r["latency_mean_ms"] for r in rs) / len(rs),
        "latency_max_ms": max(r["latency_max_ms"] for r in rs),
        "mean_turns": sum(r["turns"] for r in rs) / len(rs),
        "clean_battles": sum(1 for r in rs if not r["challenger_fallbacks"] and not r["benchmark_fallbacks"]
                             and not r["timeouts"] and not r["agent_exceptions"] and not r["unplayed"]),
    }
out["paired"] = {"a_minus_b": paired.difference, "ci95": [paired.low, paired.high], "a_only": paired.a_only,
                 "b_only": paired.b_only, "mcnemar_p": paired.p_value}
# The same comparison on the battles with no fallback, timeout or exception in either run
clean = [k for k in shared if all(not r[k][f] for r in (ra, rb)
                                  for f in ("challenger_fallbacks", "benchmark_fallbacks", "timeouts", "agent_exceptions"))]
if clean:
    c = compare({k: read_scores(A)[k] for k in clean}, {k: read_scores(B)[k] for k in clean})
    out["paired_clean"] = {"n": c.n, "score_a": c.score_a, "score_b": c.score_b, "a_minus_b": c.difference,
                           "ci95": [c.low, c.high], "a_only": c.a_only, "b_only": c.b_only, "mcnemar_p": c.p_value}
def load_stats(path):
    loads = [line.split() for line in open(path) if line.strip()]
    one = [float(x[2]) for x in loads]
    five = [float(x[3]) for x in loads]
    return {"samples": len(loads), "every_s": 15, "one_min": {"mean": sum(one) / len(one), "max": max(one),
            "min": min(one)}, "five_min": {"mean": sum(five) / len(five), "max": max(five)}, "cpus": 10}


for name, stem in (("arceus_value", "arceus-value"), ("arceus", "arceus-plain")):
    out[name]["loadavg"] = load_stats(S / f"{stem}-loadavg.txt")
    out[name]["start"] = (S / f"{stem}-start.txt").read_text().strip()
    out[name]["end"] = (S / f"{stem}-end.txt").read_text().strip()
print(json.dumps(out, indent=1))
