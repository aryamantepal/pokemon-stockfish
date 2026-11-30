"""Summarise one run folder: ``python results/mcts-nollm-2026-11-29/summarize.py DIR [DIR ...]``.

Reads DIR/battles.jsonl (outcomes are from the challenger's side) and DIR/decisions.jsonl (the challenger's search
iterations and time per decision), and prints wins, a Wilson 95% interval, timeouts and fallbacks.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.stats import wilson_interval  # noqa: E402


def summarize(folder: Path) -> str:
    rows = [json.loads(line) for line in open(folder / "battles.jsonl")]
    played = [r for r in rows if not r["unplayed"]]
    wins = sum(r["outcome"] == "win" for r in played)
    n = len(played)
    low, high = wilson_interval(wins, n)
    out = [f"{folder.name}: {wins}/{n} = {100 * wins / n:.1f}% (Wilson 95% {100 * low:.0f}% to {100 * high:.0f}%)",
           f"  unplayed {len(rows) - n}, timeouts {sum(r['timeouts'] for r in rows)}, random moves {sum(r['random_moves'] for r in rows)}, "
           f"agent exceptions {sum(r['agent_exceptions'] for r in rows)}, fast-sim fallbacks challenger/benchmark "
           f"{sum(r['challenger_fallbacks'] for r in rows)}/{sum(r['benchmark_fallbacks'] for r in rows)}",
           f"  mean decision {sum(r['latency_mean_ms'] for r in rows) / len(rows):.0f} ms, max {max(r['latency_max_ms'] for r in rows):.0f} ms, "
           f"mean turns {sum(r['turns'] for r in rows) / len(rows):.1f}"]
    log = folder / "decisions.jsonl"
    if log.exists():
        d = [json.loads(line) for line in open(log)]
        its = sorted(x["iterations"] for x in d)
        out.append(f"  search decisions {len(d)}, iterations mean {sum(its) / len(its):.0f}, median {its[len(its) // 2]}, "
                   f"max search time {max(x['ms'] for x in d):.0f} ms")
    return "\n".join(out)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(summarize(Path(arg)))
