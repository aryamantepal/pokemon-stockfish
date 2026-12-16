"""Summary of the #140 leaf-unseen-matchup test: ArceusUnseen (treatment) vs plain Arceus (control) against Mewtwo on seed 216600.

    python results/leaf-unseen-matchup/summarize.py [dir]

Adapted from results/oracle-sets/summarize.py on branch oracle-set-test.
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.paired import compare, read_scores  # noqa: E402
from arena.stats import wilson_interval  # noqa: E402

S = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
A, B = S / "treatment.jsonl", S / "control.jsonl"
FLAGS = ("challenger_fallbacks", "benchmark_fallbacks", "timeouts", "agent_exceptions")


def records(path):
    return {r["battle_id"]: r for r in map(json.loads, filter(str.strip, open(path)))}


def load(path):
    rows = [list(map(float, re.search(r"\{\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)", line).groups())) for line in open(path) if "{" in line]
    one, five = [r[0] for r in rows], [r[1] for r in rows]
    return {"samples": len(rows), "every_s": 60, "one_min": {"mean": sum(one) / len(one), "min": min(one), "max": max(one)},
            "five_min": {"mean": sum(five) / len(five), "max": max(five)}, "cpus": 10}


ra, rb = records(A), records(B)
paired = compare(read_scores(A), read_scores(B))
shared = sorted(set(ra) & set(rb))
out = {"paired_battles": paired.n, "only_in_one_run": sorted(set(ra) ^ set(rb))}
for name, recs in (("treatment", ra), ("control", rb)):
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
        "clean_battles": sum(1 for r in rs if not any(r[f] for f in FLAGS) and not r["unplayed"]),
    }
out["paired"] = {"treatment_minus_control": paired.difference, "ci95": [paired.low, paired.high], "treatment_only": paired.a_only,
                 "control_only": paired.b_only, "mcnemar_p": paired.p_value}
for key, drop in (("paired_clean", FLAGS), ("paired_no_fallback", ("challenger_fallbacks", "benchmark_fallbacks"))):
    keep = [k for k in shared if all(not r[k][f] for r in (ra, rb) for f in drop)]
    if keep:
        c = compare({k: read_scores(A)[k] for k in keep}, {k: read_scores(B)[k] for k in keep})
        out[key] = {"n": c.n, "score_treatment": c.score_a, "score_control": c.score_b, "treatment_minus_control": c.difference,
                    "ci95": [c.low, c.high], "treatment_only": c.a_only, "control_only": c.b_only, "mcnemar_p": c.p_value}
out["loadavg_treatment"] = load(S / "load-samples.txt")
control_load = S / "control-load-samples.txt"
if control_load.exists():
    out["loadavg_control"] = load(control_load)
print(json.dumps(out, indent=1))
