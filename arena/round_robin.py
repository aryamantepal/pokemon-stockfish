"""Round-robin benchmark of the reference bots on a Pokémon Showdown server.

    python -m arena.round_robin --matches 100
    python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt

Every pair plays ``--matches`` battles; results print as Markdown (and are written to ``--out``).
"""

from __future__ import annotations

import argparse
import itertools
import sys
import time
from typing import Dict, List, Optional, Tuple

from pkmn_engine.agent import LookaheadFallbackError
from arena.runner import (
    ArenaStatistics,
    MissingFallbackFields,
    format_fallbacks,
    is_fixed_team_format,
    load_agent_from_path,
    load_team,
    run_showdown_tournament,
)
from arena.server import parse_server_address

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

    lines += [
        "",
        "| Agent | Games | Wins | Win rate | Timeouts | Forfeits | Illegal actions | Agent errors | Fast-sim fallbacks |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for a in names:
        def total(field: str) -> int:
            # Sum a per-side counter over every pair the agent played, on whichever side it was
            return sum(
                getattr(s, f"challenger_{field}") if c == a else getattr(s, f"benchmark_{field}")
                for (c, b), s in pairs.items()
                if a in (c, b)
            )

        games = sum(s.total_matches for (c, b), s in pairs.items() if a in (c, b))
        wins = total("wins")
        fallbacks: Dict[str, int] = {}  # by reason, from the seats this agent's own instance played
        for (c, b), s in pairs.items():
            for reason, n in (s.challenger_fallback_reasons if c == a else s.benchmark_fallback_reasons if b == a else {}).items():
                fallbacks[reason] = fallbacks.get(reason, 0) + n
        lines.append(
            f"| {a} | {games} | {wins} | {100.0 * wins / max(1, games):.1f}% | {total('timeouts')} "
            f"| {total('forfeits')} | {total('invalid_actions')} | {total('errors')} | {format_fallbacks(fallbacks)} |"
        )

    stalled = sum(s.stalled_battles for s in pairs.values())
    if stalled:
        lines += ["", f"⚠️ {stalled} battle(s) stalled; their series stopped early (see games played)."]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Round-robin of reference bots on a Pokémon Showdown server.")
    parser.add_argument("--agents", nargs="+", default=DEFAULT_AGENTS, help="Agent names or paths.")
    parser.add_argument("--matches", type=int, default=100, help="Battles per pair. Default: 100.")
    parser.add_argument("--format", default="gen9randombattle", help="Battle format. Default: gen9randombattle.")
    parser.add_argument("--team", default=None, help="Team file for both sides (fixed-team formats).")
    parser.add_argument("--server", default="localhost:8000", help="Showdown host:port. Default: localhost:8000.")
    parser.add_argument("--timeout", type=float, default=0.5,
                        help="Seconds per decision: 0.5 for the CPU League (default); the LLM League allows up to 300.")
    parser.add_argument("--out", default=None, help="Also write the Markdown results to this file.")
    parser.add_argument("--no-fallback", action="store_true",
                        help="Stop with an error the first time a lookahead agent decides on the fast sim instead of its own engine.")
    args = parser.parse_args(argv)

    if is_fixed_team_format(args.format) and not args.team:
        parser.error(f"{args.format} needs --team")
    try:
        host, port = parse_server_address(args.server)
    except ValueError as e:
        parser.error(str(e))
    team = load_team(args.team)
    agents = {name: load_agent_from_path(name) for name in args.agents}
    names = list(agents)

    pairs: Dict[Tuple[str, str], ArenaStatistics] = {}
    started = time.perf_counter()
    for a, b in itertools.combinations(names, 2):
        print(f"▶ {a} vs {b} ({args.matches} battles)...", flush=True)
        try:
            pairs[(a, b)] = run_showdown_tournament(
                challenger=agents[a],
                benchmark=agents[b],
                matches=args.matches,
                battle_format=args.format,
                server_host=host,
                server_port=port,
                timeout_seconds=args.timeout,
                challenger_team=team,
                benchmark_team=team,
                strict_fallbacks=args.no_fallback,
            )
        except LookaheadFallbackError as e:
            print(f"--no-fallback: {e}", file=sys.stderr)
            sys.exit(2)
        except MissingFallbackFields as e:
            print(f"Bug in the runner: {e}", file=sys.stderr)
            sys.exit(3)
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
