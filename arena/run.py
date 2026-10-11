"""CLI entrypoint for running benchmark battles: python -m arena.run."""

import argparse
import sys
from arena.runner import load_agent_from_path, print_scorecard, run_tournament


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Pokémon Stockfish benchmark arena matches between two agents."
    )
    parser.add_argument(
        "--challenger",
        type=str,
        required=True,
        help="Path to challenger agent file (e.g. agents/v0_heuristic/agent.py) or name ('v0-heuristic', 'random').",
    )
    parser.add_argument(
        "--benchmark",
        type=str,
        default="random",
        help="Benchmark agent to test against ('random', 'v0-heuristic', or path to agent). Default: 'random'.",
    )
    parser.add_argument(
        "--matches",
        type=int,
        default=10,
        help="Number of matches to execute. Default: 10.",
    )
    parser.add_argument(
        "--format",
        type=str,
        default="gen9randombattle",
        help="Battle format (default: 'gen9randombattle').",
    )
    parser.add_argument(
        "--engine",
        type=str,
        choices=["fast-sim", "showdown"],
        default="fast-sim",
        help="Simulation backend ('fast-sim' for built-in fast simulator, 'showdown' for live Showdown server). Default: 'fast-sim'.",
    )

    args = parser.parse_args()

    print(f"🚀 Initializing arena: Challenger '{args.challenger}' vs Benchmark '{args.benchmark}'")
    print(f"🎮 Format: {args.format} | Engine: {args.engine} | Matches: {args.matches}")

    try:
        challenger_agent = load_agent_from_path(args.challenger)
        benchmark_agent = load_agent_from_path(args.benchmark)
    except Exception as e:
        print(f"❌ Error loading agent: {e}", file=sys.stderr)
        sys.exit(1)

    if args.engine == "showdown":
        from arena.runner import run_showdown_tournament
        stats = run_showdown_tournament(
            challenger=challenger_agent,
            benchmark=benchmark_agent,
            matches=args.matches,
            battle_format=args.format,
        )
    else:
        stats = run_tournament(
            challenger=challenger_agent,
            benchmark=benchmark_agent,
            matches=args.matches,
            battle_format=args.format,
        )

    print_scorecard(stats)



if __name__ == "__main__":
    main()
