"""Summarise run folders: ``python results/mcts-resample-2026-11-29/summarize.py DIR [DIR ...]`` or
``... --diff DIR_A DIR_B`` for the two-proportion difference A minus B.

A folder holds battles.jsonl (outcomes from the challenger's side), decisions.jsonl (one line per search decision),
run.out (the runner's output, where each missed deadline is a "Agent <name> exceeded" warning) and load.txt (load averages
sampled during the run, if kept).
"""

import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arena.stats import difference_interval, two_proportion_z, wilson_interval  # noqa: E402


def load(folder: Path):
    rows = [json.loads(line) for line in open(folder / "battles.jsonl")]
    played = [r for r in rows if not r["unplayed"]]
    return rows, played, sum(r["outcome"] == "win" for r in played)


def summarize(folder: Path) -> str:
    rows, played, wins = load(folder)
    n = len(played)
    low, high = wilson_interval(wins, n)
    out = [f"{folder.name}: {wins}/{n} = {100 * wins / n:.1f}% (Wilson 95% {100 * low:.1f}% to {100 * high:.1f}%)"]
    text = (folder / "run.out").read_text() if (folder / "run.out").exists() else ""
    ours = len(re.findall(r"Agent MCTSNoLLM exceeded", text))
    theirs = len(re.findall(r"Agent (?!MCTSNoLLM)\w+ exceeded", text))
    theirs_battles = len(set(re.findall(r"Agent (?!MCTSNoLLM)\w+ exceeded \d+ms budget in (\S+),", text)))
    out.append(f"  rows {len(rows)}, unplayed {len(rows) - n}, challenger timeouts {ours}, opponent timeouts {theirs} in {theirs_battles} battles, "
               f"agent exceptions {sum(r['agent_exceptions'] for r in rows)}, fast-sim fallbacks challenger/benchmark "
               f"{sum(r['challenger_fallbacks'] for r in rows)}/{sum(r['benchmark_fallbacks'] for r in rows)}")
    out.append(f"  mean decision {sum(r['latency_mean_ms'] for r in rows) / len(rows):.0f} ms, max {max(r['latency_max_ms'] for r in rows):.0f} ms, "
               f"mean turns {sum(r['turns'] for r in rows) / len(rows):.1f}")
    log = folder / "decisions.jsonl"
    if log.exists():
        d = [json.loads(line) for line in open(log)]
        its = [x["iterations"] for x in d]
        reps = [x["root_replies"] for x in d if "root_replies" in x]
        out.append(f"  search decisions {len(d)}, iterations mean {statistics.mean(its):.0f}, median {statistics.median(its):.0f}, "
                   f"max search time {max(x['ms'] for x in d):.0f} ms, slowest iteration max {max(x['slowest_iteration_ms'] for x in d):.0f} ms"
                   + (f", root replies median {statistics.median(reps):.0f} mean {statistics.mean(reps):.1f}" if reps else ""))
    load_file = folder / "load.txt"
    if load_file.exists():
        loads = [float(x) for x in load_file.read_text().split()]
        out.append(f"  load average (1 min) mean {statistics.mean(loads):.1f}, max {max(loads):.1f} over {len(loads)} samples")
    return "\n".join(out)


def diff(a: Path, b: Path) -> str:
    _, pa, wa = load(a)
    _, pb, wb = load(b)
    low, high = difference_interval(wa, len(pa), wb, len(pb))
    z, p = two_proportion_z(wa, len(pa), wb, len(pb))
    return (f"{a.name} minus {b.name}: {100 * (wa / len(pa) - wb / len(pb)):+.1f} points "
            f"(Newcombe 95% {100 * low:+.1f} to {100 * high:+.1f}; z = {z:.2f}, p = {p:.2f})")


if __name__ == "__main__":
    if sys.argv[1] == "--diff":
        print(diff(Path(sys.argv[2]), Path(sys.argv[3])))
    else:
        for arg in sys.argv[1:]:
            print(summarize(Path(arg)))
