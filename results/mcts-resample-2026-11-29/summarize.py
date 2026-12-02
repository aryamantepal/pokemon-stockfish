"""Summarise run folders: ``python results/mcts-resample-2026-11-29/summarize.py DIR [DIR ...]`` or
``... --diff DIR_A DIR_B`` for the two-proportion difference A minus B. A run stopped and topped up is ``DIR1,DIR2``.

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


def parts(arg) -> list:
    """A run can be several folders (a run that was stopped and topped up): ``DIR_A,DIR_B``."""
    return [Path(p) for p in str(arg).split(",")]


def read_all(folders, name: str) -> str:
    return "".join((f / name).read_text() for f in folders if (f / name).exists())


def load(arg):
    rows = [json.loads(line) for line in read_all(parts(arg), "battles.jsonl").splitlines()]
    played = [r for r in rows if not r["unplayed"]]
    return rows, played, sum(r["outcome"] == "win" for r in played)


def summarize(arg) -> str:
    folders = parts(arg)
    rows, played, wins = load(arg)
    n = len(played)
    low, high = wilson_interval(wins, n)
    out = [f"{'+'.join(f.name for f in folders)}: {wins}/{n} = {100 * wins / n:.1f}% (Wilson 95% {100 * low:.1f}% to {100 * high:.1f}%)"]
    text = read_all(folders, "run.out")
    ours = len(re.findall(r"Agent MCTSNoLLM exceeded", text))
    theirs = len(re.findall(r"Agent (?!MCTSNoLLM)\w+ exceeded", text))
    theirs_battles = len(set(re.findall(r"Agent (?!MCTSNoLLM)\w+ exceeded \d+ms budget in (\S+),", text)))
    out.append(f"  rows {len(rows)}, unplayed {len(rows) - n}, challenger timeouts {ours}, opponent timeouts {theirs} in {theirs_battles} battles, "
               f"agent exceptions {sum(r['agent_exceptions'] for r in rows)}, fast-sim fallbacks challenger/benchmark "
               f"{sum(r['challenger_fallbacks'] for r in rows)}/{sum(r['benchmark_fallbacks'] for r in rows)}")
    out.append(f"  mean decision {sum(r['latency_mean_ms'] for r in rows) / len(rows):.0f} ms, max {max(r['latency_max_ms'] for r in rows):.0f} ms, "
               f"mean turns {sum(r['turns'] for r in rows) / len(rows):.1f}")
    d = [json.loads(line) for line in read_all(folders, "decisions.jsonl").splitlines()]
    if d:
        its = [x["iterations"] for x in d]
        reps = [x["root_replies"] for x in d if "root_replies" in x]
        out.append(f"  search decisions {len(d)}, iterations mean {statistics.mean(its):.0f}, median {statistics.median(its):.0f}, "
                   f"max search time {max(x['ms'] for x in d):.0f} ms, slowest iteration max {max(x['slowest_iteration_ms'] for x in d):.0f} ms"
                   + (f", root replies median {statistics.median(reps):.0f} mean {statistics.mean(reps):.1f}" if reps else ""))
    loads = [float(x) for x in read_all(folders, "load.txt").split()]
    if loads:
        out.append(f"  load average (1 min) mean {statistics.mean(loads):.1f}, max {max(loads):.1f} over {len(loads)} samples")
    return "\n".join(out)


def diff(a, b) -> str:
    _, pa, wa = load(a)
    _, pb, wb = load(b)
    low, high = difference_interval(wa, len(pa), wb, len(pb))
    z, p = two_proportion_z(wa, len(pa), wb, len(pb))
    return (f"{a} minus {b}: {100 * (wa / len(pa) - wb / len(pb)):+.1f} points "
            f"(Newcombe 95% {100 * low:+.1f} to {100 * high:+.1f}; z = {z:.2f}, p = {p:.2f})")


if __name__ == "__main__":
    if sys.argv[1] == "--diff":
        print(diff(sys.argv[2], sys.argv[3]))
    else:
        for arg in sys.argv[1:]:
            print(summarize(arg))
