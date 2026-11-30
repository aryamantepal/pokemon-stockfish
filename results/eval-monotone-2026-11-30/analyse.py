"""Tables for the A/B: ``python results/eval-monotone-2026-11-30/analyse.py <pair-dir> [<pair-dir> ...]``.

Per arm: wins/n with a Wilson 95% interval, timeouts, fast-sim fallbacks (from the log), median engine steps per decision and
the load average over the run. Then new minus old with a Newcombe 95% interval and a two-sided two-proportion z-test p-value.
"""
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from arena.stats import difference_interval, two_proportion_z, wilson_interval  # noqa: E402

FALLBACK = re.compile(r"lookahead engine (too slow|failed), using the fast sim")


def arm(d: Path, name: str) -> dict:
    rows = [json.loads(line) for line in (d / f"{name}.jsonl").read_text().splitlines() if line.strip()]
    played = [r for r in rows if not r.get("unplayed")]
    steps = [json.loads(line)["steps"] for line in (d / f"steps-{name}.jsonl").read_text().splitlines() if line.strip()]
    out = (d / f"{name}.out").read_text(errors="replace")
    return {
        "n": len(played), "wins": sum(r["outcome"] == "win" for r in played), "unplayed": len(rows) - len(played),
        "timeouts": sum(r["timeouts"] for r in played), "exceptions": sum(r["agent_exceptions"] for r in played),
        "fallback_decisions": sum(r.get("challenger_fallbacks", 0) for r in played), "fallback_warnings": len(FALLBACK.findall(out)),
        "decisions": len(steps), "median_steps": statistics.median(steps) if steps else 0, "mean_steps": statistics.mean(steps) if steps else 0,
        "mean_ms": statistics.mean(r["latency_mean_ms"] for r in played) if played else 0,
        "max_ms": max((r["latency_max_ms"] for r in played), default=0),
    }


def loads(d: Path) -> str:
    vals = [float(line.split()[1].rstrip(",")) for line in (d / "load.log").read_text().splitlines() if len(line.split()) > 1]
    return f"{min(vals):.0f} to {max(vals):.0f}, mean {statistics.mean(vals):.0f} ({len(vals)} samples)" if vals else "n/a"


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


for pair in sys.argv[1:]:
    d = Path(pair)
    new, old = arm(d, "new"), arm(d, "old")
    print(f"### {d.name}\n")
    print("| arm | wins / n | win rate (Wilson 95%) | timeouts | fast-sim fallbacks | median steps / decision (mean) | mean / max ms |")
    print("|---|---|---|---|---|---|---|")
    for label, a in (("new", new), ("old", old)):
        lo, hi = wilson_interval(a["wins"], a["n"])
        print(f"| {label} | {a['wins']}/{a['n']} | {pct(a['wins'] / a['n'])} ({pct(lo)} to {pct(hi)}) | {a['timeouts']} | {a['fallback_decisions']} | "
              f"{a['median_steps']:.0f} ({a['mean_steps']:.0f}) | {a['mean_ms']:.0f} / {a['max_ms']:.0f} |")
    lo, hi = difference_interval(new["wins"], new["n"], old["wins"], old["n"])
    z, p = two_proportion_z(new["wins"], new["n"], old["wins"], old["n"])
    diff = new["wins"] / new["n"] - old["wins"] / old["n"]
    print(f"\nnew minus old: {100 * diff:+.1f} points (Newcombe 95%: {100 * lo:+.1f} to {100 * hi:+.1f}), z = {z:.2f}, p = {p:.3f}")
    print(f"unplayed: new {new['unplayed']}, old {old['unplayed']}; exceptions: new {new['exceptions']}, old {old['exceptions']}; "
          f"decisions: new {new['decisions']}, old {old['decisions']}; fallback warnings in log: new {new['fallback_warnings']}, old {old['fallback_warnings']}")
    print(f"load average over the run: {loads(d)}\n")
