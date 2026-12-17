"""Summary of the rollout-leaf test (#140): ArceusRollout vs Arceus against Mewtwo on the same seeds.

    PYTHONPATH=. python results/leaf-rollout/summarize.py results/leaf-rollout/treatment-with-replays.jsonl
"""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.paired import compare, read_scores  # noqa: E402
from arena.stats import wilson_interval  # noqa: E402

S = Path(__file__).parent
A, B = Path(sys.argv[1]), S / "control.jsonl"


def records(path):
    return {r["battle_id"]: r for r in map(json.loads, filter(str.strip, open(path)))}


ra, rb = records(A), records(B)
paired = compare(read_scores(A), read_scores(B))
shared = sorted(set(ra) & set(rb))
out = {"paired_battles": paired.n, "only_in_one_run": sorted(set(ra) ^ set(rb))}
for name, recs in (("arceus_rollout", ra), ("arceus", rb)):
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
        "latency_over_5s_battles": sum(1 for r in rs if r["latency_max_ms"] > 5000),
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
# Without the battles where Mewtwo fell back to the fast sim in either run
nofb = [k for k in shared if not ra[k]["benchmark_fallbacks"] and not rb[k]["benchmark_fallbacks"]]
if nofb:
    c = compare({k: read_scores(A)[k] for k in nofb}, {k: read_scores(B)[k] for k in nofb})
    out["paired_no_mewtwo_fallback"] = {"n": c.n, "score_a": c.score_a, "score_b": c.score_b, "a_minus_b": c.difference,
                                        "ci95": [c.low, c.high], "a_only": c.a_only, "b_only": c.b_only,
                                        "mcnemar_p": c.p_value}
# The battles before and after the pause, which ran at very different loads
for name, part in (("battles_1_to_120", range(1, 121)), ("battles_121_to_500", range(121, 501))):
    keys = [k for k in shared if int(k.rsplit("-", 1)[1]) in part]
    if keys:
        c = compare({k: read_scores(A)[k] for k in keys}, {k: read_scores(B)[k] for k in keys})
        out[name] = {"n": c.n, "score_a": c.score_a, "score_b": c.score_b, "a_minus_b": c.difference, "ci95": [c.low, c.high],
                     "a_only": c.a_only, "b_only": c.b_only, "mcnemar_p": c.p_value,
                     "mewtwo_fallback_battles_a": sum(1 for k in keys if ra[k]["benchmark_fallbacks"]),
                     "mewtwo_fallback_battles_b": sum(1 for k in keys if rb[k]["benchmark_fallbacks"]),
                     "latency_mean_ms_a": sum(ra[k]["latency_mean_ms"] for k in keys) / len(keys),
                     "latency_max_ms_a": max(ra[k]["latency_max_ms"] for k in keys)}
for name, file in (("part1", "loadavg.txt"), ("part2", "loadavg-part2.txt"), ("control", "control-loadavg.txt")):
    if (S / file).exists():
        one = [float(line.split("{")[1].split()[0]) for line in open(S / file) if "{" in line]
        out[f"load_1min_{name}"] = {"samples": len(one), "mean": sum(one) / len(one), "min": min(one), "max": max(one),
                                    "share_above_8": sum(1 for x in one if x > 8) / len(one)}
print(json.dumps(out, indent=1))
