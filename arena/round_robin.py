"""Round-robin benchmark of the reference bots on a Pokémon Showdown server.

    python -m arena.round_robin --matches 100
    python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt

Every pair plays ``--matches`` battles; results print as Markdown (and are written to ``--out``).
"""

from __future__ import annotations

import argparse
import itertools
import time
from typing import Dict, List, Optional, Tuple

from arena.runner import ArenaStatistics, load_agent_from_path, load_team, run_showdown_tournament

DEFAULT_AGENTS = ["random", "max-power", "v0-heuristic", "v1-search"]


def format_results(
    names: List[str],
    pairs: Dict[Tuple[str, str], ArenaStatistics],
    header: str,
) -> str:
    """Renders a win-rate matrix (row agent vs column agent) and per-agent totals as Markdown."""
    lines = [header, "", "Win rate of the row agent against the column agent (games won / played).", ""]
    lines.append("| | " + " | ".join(names) + " |")
    lines.append("|---" * (len(names) + 1) + "|")
    for a in names:
        cells = []
        for b in names:
            if a == b:
                cells.append("—")
                continue
            stats = pairs.get((a, b))
            if stats is not None:
                won, played = stats.challenger_wins, stats.total_matches
            else:
                stats = pairs[(b, a)]
                won, played = stats.benchmark_wins, stats.total_matches
            cells.append(f"{100.0 * won / max(1, played):.0f}% ({won}/{played})")
        lines.append(f"| **{a}** | " + " | ".join(cells) + " |")

    lines += ["", "| Agent | Games | Wins | Win rate | Timeouts | Forfeits |", "|---|---|---|---|---|---|"]
    for a in names:
        games = wins = 0
        for (c, b), stats in pairs.items():
            if a == c:
                games += stats.total_matches
                wins += stats.challenger_wins
            elif a == b:
                games += stats.total_matches
                wins += stats.benchmark_wins
        timeouts = sum(s.challenger_timeouts for (c, _), s in pairs.items() if c == a)
        timeouts += sum(s.benchmark_timeouts for (_, b), s in pairs.items() if b == a)
        forfeits = sum(s.challenger_forfeits for (c, _), s in pairs.items() if c == a)
        forfeits += sum(s.benchmark_forfeits for (_, b), s in pairs.items() if b == a)
        lines.append(f"| {a} | {games} | {wins} | {100.0 * wins / max(1, games):.1f}% | {timeouts} | {forfeits} |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Round-robin of reference bots on a Pokémon Showdown server.")
    parser.add_argument("--agents", nargs="+", default=DEFAULT_AGENTS, help="Agent names or paths.")
    parser.add_argument("--matches", type=int, default=100, help="Battles per pair. Default: 100.")
    parser.add_argument("--format", default="gen9randombattle", help="Battle format. Default: gen9randombattle.")
    parser.add_argument("--team", default=None, help="Team file for both sides (fixed-team formats).")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port. Default: localhost:8000.")
    parser.add_argument("--out", default=None, help="Also write the Markdown results to this file.")
    args = parser.parse_args(argv)

    host, _, port = args.server.rpartition(":")
    team = load_team(args.team)
    agents = {name: load_agent_from_path(name) for name in args.agents}
    names = list(agents)

    pairs: Dict[Tuple[str, str], ArenaStatistics] = {}
    started = time.perf_counter()
    for a, b in itertools.combinations(names, 2):
        print(f"▶ {a} vs {b} ({args.matches} battles)...", flush=True)
        pairs[(a, b)] = run_showdown_tournament(
            challenger=agents[a],
            benchmark=agents[b],
            matches=args.matches,
            battle_format=args.format,
            server_host=host or "localhost",
            server_port=int(port),
            challenger_team=team,
            benchmark_team=team,
        )
        s = pairs[(a, b)]
        print(f"  {a} {s.challenger_wins} - {s.benchmark_wins} {b} (draws {s.draws}, avg {s.avg_turns:.1f} turns)", flush=True)

    minutes = (time.perf_counter() - started) / 60.0
    header = f"### Showdown round-robin: {args.format}, {args.matches} battles per pair ({minutes:.0f} min)"
    report = format_results(names, pairs, header)
    print("\n" + report)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(report)


if __name__ == "__main__":
    main()
