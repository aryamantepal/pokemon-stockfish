"""When each battle with a Mewtwo fallback was played, and whether other load from this repo ran then.

The result lines carry no timestamps. battle-times.txt logs, every 5 s from 08:04:40Z, how many result lines each arm
has; with one worker, line k is battle k, so battle k ran between the times lines k-1 and k appeared. The value arm's
battles 1-51 finished before the log started, so each is only known to lie between the arm's start (07:51:53Z) and
08:04:37Z. Windows of other load from this repo, from the orchestrator and session-2's report:
  tests:  session-2's full test suite, about 07:55-08:04Z
  dryrun: session-2's 10-battle Arceus v Arceus dry run, about 08:04Z for 208 s
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

S = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent


def ts(hms):
    return datetime.fromisoformat(f"2026-12-12T{hms}+00:00").timestamp()


def hms(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%H:%M:%SZ")


WINDOWS = {"tests": (ts("07:55:00"), ts("08:04:00")), "dryrun": (ts("08:04:00"), ts("08:07:30"))}
UNLOGGED = {"arceus-value": (51, ts("08:04:37"))}  # battles 1..51 finished at or before 08:04:37Z


def finish_times(key):
    """Battle number -> the first logged time the arm's line count reached it."""
    out = {}
    for line in open(S / "battle-times.txt"):
        clock, *counts = line.split()
        for k in range(1, int(dict(c.split("=") for c in counts)[key]) + 1):
            out.setdefault(k, ts(clock))
    return out


report = {}
for stem, key in (("arceus-value", "value"), ("arceus-plain", "plain")):
    start = datetime.fromisoformat((S / f"{stem}-start.txt").read_text().strip().replace("Z", "+00:00")).timestamp()
    done = finish_times(key)
    upto, unlogged_end = UNLOGGED.get(stem, (0, None))
    load = [(ts(x[0]), float(x[2])) for x in map(str.split, open(S / f"{stem}-loadavg.txt")) if x]
    rows = []
    for r in map(json.loads, filter(str.strip, open(S / f"{stem}.jsonl"))):
        k = int(r["battle_id"].rsplit("-", 1)[1])
        if not r["benchmark_fallbacks"]:
            continue
        if k <= upto:
            lo, hi, exact = start, unlogged_end, False
        else:
            lo, hi, exact = (start if k == 1 else done[k - 1]), done[k], True
            if k - 1 == upto:
                lo = unlogged_end  # battle 51 finished at or before this
        samples = [v for t, v in load if lo - 15 <= t <= hi]  # samples are 15 s apart; take the one before too
        rows.append({"battle": k, "fallbacks": r["benchmark_fallbacks"], "reasons": r["benchmark_fallback_reasons"],
                     "played_between": [hms(lo), hms(hi)], "exact": exact,
                     "overlaps": [w for w, (a, b) in WINDOWS.items() if lo < b and hi > a],
                     "load1_mean": round(sum(samples) / len(samples), 2) if samples else None})
    report[stem] = rows
print(json.dumps(report, indent=1))
