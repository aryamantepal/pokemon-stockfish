"""Summarizes one arena.run series: python report.py RESULTS.jsonl DECISIONS.log"""
import json
import math
import sys
from collections import Counter

battles = [json.loads(l) for l in open(sys.argv[1])]
decisions = [json.loads(l) for l in open(sys.argv[2])]
n = len(battles)
wins = sum(b["outcome"] == "win" for b in battles)
p = wins / n
z = 1.959963984540054
den = 1 + z * z / n
centre = (p + z * z / (2 * n)) / den
half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
zs = (wins - n / 2) / math.sqrt(n / 4)
pval = math.erfc(abs(zs) / math.sqrt(2))
print(f"battles {n}, wins {wins} ({100 * p:.1f}%), Wilson 95% {100 * (centre - half):.1f}% to {100 * (centre + half):.1f}%, "
      f"z = {zs:+.2f}, p = {pval:.2f}")
print("timeouts", sum(b["timeouts"] for b in battles), "in", sum(b["timeouts"] > 0 for b in battles), "battles;",
      "random moves", sum(b["random_moves"] for b in battles), "; agent exceptions", sum(b["agent_exceptions"] for b in battles),
      "; unplayed", sum(b["unplayed"] for b in battles))
print("fallbacks (challenger, benchmark)", sum(b.get("challenger_fallbacks", 0) for b in battles),
      sum(b.get("benchmark_fallbacks", 0) for b in battles))
print("slowest decision by the harness clock (ms)", max(b["latency_max_ms"] for b in battles),
      "; mean of battle means", round(sum(b["latency_mean_ms"] for b in battles) / n, 1))
ms = sorted(d["ms"] for d in decisions)
m = len(ms)
answers = Counter(d.get("answer") or ("depth2" if d["depth2_completed"] else "depth1") for d in decisions)
pct = lambda q: ms[min(m - 1, int(q * m))]
print(f"decisions {m}: " + ", ".join(f"{k} {v} ({100 * v / m:.1f}%)" for k, v in answers.most_common()))
print(f"agent time median {pct(.5)} / p90 {pct(.9)} / p99 {pct(.99)} / max {ms[-1]} ms; over 400: {sum(x > 400 for x in ms)}, over 500: {sum(x > 500 for x in ms)}")
