"""CLI entrypoint for running benchmark battles: python -m arena.run."""

import argparse
import logging
import sys
from typing import Optional
from arena.runner import (
    MissingFallbackFields, is_fixed_team_format, load_agent_from_path, print_scorecard, run_tournament,
)
from pkmn_engine.agent import LookaheadFallbackError


def battle_timeout(explicit: Optional[float], decision_timeout: float) -> float:
    """``--battle-timeout`` if given, else 600 s or 40 decisions at the decision clock, whichever is longer."""
    return explicit if explicit is not None else max(600.0, 40 * decision_timeout)


def _configure_logging() -> None:
    """Show SearchBot's simulator choice and Terastallization decisions; keep other logs quiet."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    search_log = logging.getLogger("agents.v1_search.agent")
    search_log.setLevel(logging.INFO)
    if not search_log.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(message)s"))
        search_log.addHandler(handler)
        search_log.propagate = False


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
        "--first-battle",
        type=int,
        default=1,
        help="With --engine local, the number of the first battle to play (1 by default): with the same --seed, "
             "battles keep the numbers, sides and seeds they have in a run from 1, so an interrupted run can be "
             "finished in a fresh process.",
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
        choices=["fast-sim", "showdown", "local"],
        default="fast-sim",
        help="Simulation backend: 'fast-sim' (built-in fast simulator), 'showdown' (a live Showdown server) or "
        "'local' (Showdown's own simulator in-process, no server, parallel with --workers). Default: 'fast-sim'.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="--engine local only: battles played at once, one Python process (and one Node process) each. "
        "Default: half the cores. More workers share the CPU, which slows each decision against the clock.",
    )

    parser.add_argument(
        "--team",
        type=str,
        default=None,
        help="Showdown team file (export format) for both sides in fixed-team formats like gen9ou (--engine showdown).",
    )
    parser.add_argument(
        "--challenger-team",
        type=str,
        default=None,
        help="Team file for the challenger only (overrides --team).",
    )
    parser.add_argument(
        "--benchmark-team",
        type=str,
        default=None,
        help="Team file for the benchmark only (overrides --team).",
    )
    parser.add_argument(
        "--server",
        type=str,
        default="localhost:8000",
        help="Pokémon Showdown server host:port for --engine showdown. Default: localhost:8000.",
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=0.5,
        help="Seconds per decision: 0.5 for the CPU League (default); the LLM League allows up to 300.",
    )
    parser.add_argument(
        "--battle-timeout",
        type=float,
        default=None,
        help="Seconds one Showdown battle may take before the series stops. "
        "Default: 600, or 40 decisions at --timeout when that is longer (an LLM agent at 20 s a turn needs it).",
    )
    parser.add_argument(
        "--replay-dir",
        type=str,
        default=None,
        help="Save each fast-sim match as a Pokémon Showdown replay (.html) in this directory.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="RNG seed for reproducible fast-sim battles (damage rolls, accuracy, speed ties). Default: random.",
    )

    parser.add_argument(
        "--results-jsonl",
        type=str,
        default=None,
        help="Write one JSON line per battle (outcome, turns, latency, timeouts, random moves, agent exceptions, "
        "and for an LLM challenger its fallback, calls, tokens and cost) to this file. Replaced at the start of a run.",
    )

    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="Stop the run with an error the first time a lookahead agent (either seat) decides on the fast sim "
        "instead of its own engine (too slow, engine failed or dead, no opponent Pokémon to play, or Showdown "
        "not installed). Without it, fallbacks are counted per seat and reason in the records and the scorecard.",
    )
    parser.add_argument(
        "--log-decisions",
        type=str,
        default=None,
        metavar="DIR",
        help="--engine local only: write every decision of --log-sides (state, legal actions, choice, then the "
        "battle's outcome) to gzip'd JSON-lines shards in DIR, for training a policy (arena/decision_log.py). Off by default.",
    )
    parser.add_argument(
        "--log-sides",
        choices=["challenger", "benchmark", "both"],
        default="challenger",
        help="Whose decisions --log-decisions records. Default: challenger.",
    )
    parser.add_argument(
        "--oracle-teams",
        action="store_true",
        help="--engine local only: show the challenger the opponent's true team in every state (pkmn_engine/oracle.py), "
        "for ceiling tests with agents/arceus_oracle. Only an agent that reads it changes. Off by default.",
    )

    args = parser.parse_args()
    _configure_logging()

    if args.replay_dir and args.engine != "fast-sim":
        parser.error("--replay-dir is only supported with --engine fast-sim")
    if args.workers is not None and args.engine != "local":
        parser.error("--workers is only supported with --engine local")
    if args.workers is not None and args.workers < 1:
        parser.error("--workers must be at least 1")
    if args.first_battle != 1 and args.engine != "local":
        parser.error("--first-battle is only supported with --engine local")
    if args.first_battle < 1:
        parser.error("--first-battle must be at least 1")
    if args.oracle_teams and args.engine != "local":
        parser.error("--oracle-teams is only supported with --engine local")
    if args.log_decisions and args.engine != "local":
        parser.error("--log-decisions is only supported with --engine local")
    if args.engine == "fast-sim" and is_fixed_team_format(args.format):
        parser.error(f"{args.format} needs your own teams, which the fast sim cannot play: use --engine showdown")
    team_args = (args.team, args.challenger_team, args.benchmark_team)
    if any(team_args) and args.engine == "fast-sim":
        parser.error("--team/--challenger-team/--benchmark-team are only supported with --engine showdown or local")
    if args.engine in ("showdown", "local"):
        from arena.server import parse_server_address
        if is_fixed_team_format(args.format) and not (
            (args.challenger_team or args.team) and (args.benchmark_team or args.team)
        ):
            parser.error(f"{args.format} needs a team for both sides: pass --team (or --challenger-team and --benchmark-team)")
        if args.engine == "showdown":
            try:
                parse_server_address(args.server)
            except ValueError as e:
                parser.error(str(e))

    print(f"🚀 Initializing arena: Challenger '{args.challenger}' vs Benchmark '{args.benchmark}'")
    print(f"🎮 Format: {args.format} | Engine: {args.engine} | Matches: {args.matches}")

    try:
        challenger_agent = load_agent_from_path(args.challenger)
        benchmark_agent = load_agent_from_path(args.benchmark)
    except Exception as e:
        print(f"❌ Error loading agent: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        if args.engine == "local":
            from arena.local import default_workers, run_local_tournament
            from arena.runner import load_team
            workers = args.workers or default_workers()
            print(f"Workers: {min(workers, args.matches)}")
            stats = run_local_tournament(
                challenger=args.challenger,
                benchmark=args.benchmark,
                matches=args.matches,
                battle_format=args.format,
                workers=workers,
                timeout_seconds=args.timeout,
                battle_timeout_seconds=battle_timeout(args.battle_timeout, args.timeout),
                seed=args.seed,
                challenger_team=load_team(args.challenger_team or args.team),
                benchmark_team=load_team(args.benchmark_team or args.team),
                results_jsonl=args.results_jsonl,
                decision_log=args.log_decisions,
                log_sides=("challenger", "benchmark") if args.log_sides == "both" else (args.log_sides,),
                strict_fallbacks=args.no_fallback,
                first_battle=args.first_battle,
                oracle_challenger=args.oracle_teams,
            )
        elif args.engine == "showdown":
            from arena.runner import load_team, run_showdown_tournament
            from arena.server import parse_server_address
            host, port = parse_server_address(args.server)
            stats = run_showdown_tournament(
                challenger=challenger_agent,
                benchmark=benchmark_agent,
                matches=args.matches,
                battle_format=args.format,
                server_host=host,
                server_port=port,
                timeout_seconds=args.timeout,
                battle_timeout_seconds=battle_timeout(args.battle_timeout, args.timeout),
                challenger_team=load_team(args.challenger_team or args.team),
                benchmark_team=load_team(args.benchmark_team or args.team),
                results_jsonl=args.results_jsonl,
                strict_fallbacks=args.no_fallback,
            )
        else:
            stats = run_tournament(
                challenger=challenger_agent,
                benchmark=benchmark_agent,
                matches=args.matches,
                battle_format=args.format,
                replay_dir=args.replay_dir,
                seed=args.seed,
                timeout_seconds=args.timeout,
                results_jsonl=args.results_jsonl,
                strict_fallbacks=args.no_fallback,
            )
    except LookaheadFallbackError as e:
        print(f"❌ --no-fallback: {e}", file=sys.stderr)
        sys.exit(2)
    except MissingFallbackFields as e:
        print(f"❌ Bug in the runner: {e}", file=sys.stderr)
        sys.exit(3)

    print_scorecard(stats)
    if args.results_jsonl:
        print(f"Per-battle results written to {args.results_jsonl}")
    if args.log_decisions:
        print(f"Decisions of the {args.log_sides} side(s) written to {args.log_decisions}/")
    if args.replay_dir:
        print(f"🎬 Showdown replays saved to {args.replay_dir}/ (open any .html file in a browser)")


if __name__ == "__main__":
    main()
