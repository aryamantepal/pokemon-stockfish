"""Win rate of Metamon against each served bot, from the served bots' result files.

    PYTHONPATH=. .venv/bin/python results/metamon-gen9ou-2026-12-16/summarize.py

A Metamon win is a served-bot ``lost``. Ties count for neither side. Every copy's file for a bot is joined.
"""

import glob
import json
from collections import Counter
from pathlib import Path

from arena.stats import wilson_interval

HERE = Path(__file__).parent


def rows(pattern: str) -> list:
    out = []
    for path in sorted(glob.glob(str(HERE / pattern))):
        out += [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    return out


for bot, pattern in (("Mewtwo", "serve-mewtwo*.jsonl"), ("Alakazam", "serve-alakazam*.jsonl")):
    battles = rows(pattern)
    played = [b for b in battles if b["outcome"] in ("won", "lost")]
    wins = sum(b["outcome"] == "lost" for b in played)
    lo, hi = wilson_interval(wins, len(played))
    print(f"Minikazam vs {bot}: {wins}/{len(played)} = {100 * wins / len(played):.1f}% (Wilson 95% {100 * lo:.1f} to {100 * hi:.1f}%), "
          f"ties {len(battles) - len(played)}")
    print(f"  mean turns {sum(b['turns'] for b in battles) / len(battles):.1f}; "
          f"bot timeouts {sum(b['timeouts'] for b in battles)}, random moves {sum(b['random_moves'] for b in battles)}, "
          f"forfeits {sum(b['forfeited'] for b in battles)}, max decision {max(b['max_decision_ms'] for b in battles)} ms")
    by_team = Counter(b["team"] for b in played)
    for team in sorted(by_team):
        sub = [b for b in played if b["team"] == team]
        w = sum(b["outcome"] == "lost" for b in sub)
        print(f"  bot played {team}: Minikazam won {w}/{len(sub)}")
