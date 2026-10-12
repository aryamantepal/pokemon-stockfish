"""Battle Arena Runner: Executes matches, tracks ELO/winrates, and enforces turn budgets."""

from __future__ import annotations

import importlib.util
import copy
import datetime
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from tabulate import tabulate

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState
from arena.replay import BOSS_AVATARS, write_replay
from arena.sim import BattleSimulator, MatchResult


@dataclass
class ArenaStatistics:
    challenger_name: str
    benchmark_name: str
    total_matches: int
    challenger_wins: int
    benchmark_wins: int
    draws: int
    avg_turns: float
    avg_challenger_latency_ms: float
    challenger_timeouts: int

    @property
    def challenger_win_rate(self) -> float:
        if self.total_matches == 0:
            return 0.0
        return (self.challenger_wins / self.total_matches) * 100.0


class TimedAgentWrapper(BaseAgent):
    """Wraps an agent to enforce 500ms timeout budget and record decision latencies."""

    def __init__(self, agent: BaseAgent, timeout_seconds: float = 0.500):
        super().__init__(name=agent.name)
        self.agent = agent
        self.timeout_seconds = timeout_seconds
        self.latencies_ms: List[float] = []
        self.timeout_count: int = 0

    def reset(self, battle_id: str) -> None:
        self.agent.reset(battle_id)

    def choose_action(self, state: BattleState) -> Action:
        start = time.perf_counter()
        action = None
        try:
            action = self.agent.choose_action(state)
        except Exception:
            pass
        elapsed = time.perf_counter() - start
        ms = elapsed * 1000.0
        self.latencies_ms.append(ms)

        if elapsed > self.timeout_seconds:
            self.timeout_count += 1
            # Fall back to first legal action or struggle
            legal = state.get_legal_actions()
            return legal[0] if legal else Action.create_move("struggle")

        if action is None:
            legal = state.get_legal_actions()
            return legal[0] if legal else Action.create_move("struggle")

        return action


def load_agent_from_path(agent_path_or_keyword: str) -> BaseAgent:
    """Loads an agent instance given a file path or keyword ('random', 'v0-heuristic')."""
    keyword = agent_path_or_keyword.strip().lower()

    if keyword in ("random", "randombot"):
        from agents.random.agent import RandomBot
        return RandomBot()

    if keyword in ("max-power", "max_power", "maxpower", "maxpowerbot"):
        from agents.max_power.agent import MaxPowerBot
        return MaxPowerBot()

    if keyword in ("v0-heuristic", "v0_heuristic", "heuristic", "heuristicbot"):
        from agents.v0_heuristic.agent import HeuristicBot
        return HeuristicBot()

    if keyword in ("v1-search", "v1_search", "search", "searchbot"):
        from agents.v1_search.agent import SearchBot
        return SearchBot()



    path = Path(agent_path_or_keyword).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Agent file not found at: {path}")

    module_name = f"agent_module_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from: {path}")

    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)

    # Search for subclass of BaseAgent
    for attr_name in dir(mod):
        attr = getattr(mod, attr_name)
        if isinstance(attr, type) and issubclass(attr, BaseAgent) and attr is not BaseAgent:
            return attr()

    raise ValueError(f"No BaseAgent subclass found in {path}")


def _summarize(
    challenger: TimedAgentWrapper,
    benchmark_name: str,
    results: List[MatchResult],
) -> ArenaStatistics:
    challenger_wins = sum(1 for r in results if r.winner == challenger.name)
    draws = sum(1 for r in results if r.winner == "draw")
    latencies = challenger.latencies_ms
    return ArenaStatistics(
        challenger_name=challenger.name,
        benchmark_name=benchmark_name,
        total_matches=len(results),
        challenger_wins=challenger_wins,
        benchmark_wins=len(results) - challenger_wins - draws,
        draws=draws,
        avg_turns=sum(r.turns for r in results) / max(1, len(results)),
        avg_challenger_latency_ms=sum(latencies) / len(latencies) if latencies else 0.0,
        challenger_timeouts=challenger.timeout_count,
    )


def run_tournament(
    challenger: BaseAgent,
    benchmark: BaseAgent,
    matches: int = 10,
    battle_format: str = "gen9randombattle",
    replay_dir: Optional[str] = None,
) -> ArenaStatistics:
    """Runs a series of matches between challenger and benchmark agents.

    If ``replay_dir`` is set, every match is also saved there as a Pokémon Showdown replay.
    """
    sim = BattleSimulator(max_turns=100)
    timed_challenger = TimedAgentWrapper(challenger, timeout_seconds=0.500)
    timed_benchmark = TimedAgentWrapper(benchmark, timeout_seconds=0.500)

    results: List[MatchResult] = []
    for i in range(matches):
        # Alternate sides (player 1 / player 2) to prevent side-advantage bias
        p1, p2 = (timed_challenger, timed_benchmark) if i % 2 == 0 else (timed_benchmark, timed_challenger)
        res = sim.run_battle(p1, p2, battle_id=f"battle-{i+1}")
        results.append(res)
        if replay_dir:
            write_replay(replay_dir, f"battle-{i+1}", res.protocol, p1.name, p2.name)

    return _summarize(timed_challenger, benchmark.name, results)


def run_red_challenge(
    challenger: BaseAgent,
    matches: int = 10,
    date_str: Optional[str] = None,
    replay_dir: Optional[str] = None,
) -> ArenaStatistics:
    """Daily Red: challenger auto-drafts from the day's pool and battles Champion Red's team."""
    from agents.v0_heuristic.agent import HeuristicBot
    from pkmn_engine.daily import auto_draft, generate_daily_draft_pool, get_boss_team

    date_str = date_str or datetime.date.today().isoformat()
    drafted_team = auto_draft(generate_daily_draft_pool(date_str))
    boss_team = get_boss_team("red")

    sim = BattleSimulator(max_turns=100)
    timed_challenger = TimedAgentWrapper(challenger, timeout_seconds=0.500)
    red = HeuristicBot(name="Champion Red")

    results: List[MatchResult] = []
    for i in range(matches):
        battle_id = f"daily-red-{date_str}-{i+1}"
        battle_format = f"[Gen 9] Daily Red {date_str}"
        res = sim.run_battle(
            timed_challenger,
            red,
            team1=copy.deepcopy(drafted_team),
            team2=copy.deepcopy(boss_team),
            battle_id=battle_id,
            p2_avatar=BOSS_AVATARS["red"],
            battle_format=battle_format,
        )
        results.append(res)
        if replay_dir:
            write_replay(
                replay_dir, battle_id, res.protocol, timed_challenger.name, red.name,
                battle_format=battle_format,
            )

    return _summarize(timed_challenger, red.name, results)


def run_showdown_tournament(
    challenger: BaseAgent,
    benchmark: BaseAgent,
    matches: int = 10,
    battle_format: str = "gen9randombattle",
    server_host: str = "localhost",
    server_port: int = 8000,
) -> ArenaStatistics:
    """Runs a series of matches on a Pokémon Showdown server via poke-env."""
    import asyncio
    from arena.server import ShowdownServerManager
    from pkmn_engine.agent import PokeEnvAgentAdapter

    server = ShowdownServerManager(host=server_host, port=server_port)
    server.check_or_raise()

    server_config = server.get_server_configuration()
    challenger_adapter = PokeEnvAgentAdapter(
        agent=challenger,
        server_configuration=server_config,
        battle_format=battle_format,
    )
    benchmark_adapter = PokeEnvAgentAdapter(
        agent=benchmark,
        server_configuration=server_config,
        battle_format=battle_format,
    )

    async def _play_all():
        await challenger_adapter.player.battle_against(benchmark_adapter.player, n_battles=matches)

    asyncio.run(_play_all())

    challenger_wins = challenger_adapter.player.n_won_battles
    benchmark_wins = benchmark_adapter.player.n_won_battles
    draws = matches - (challenger_wins + benchmark_wins)

    avg_latency = (
        sum(challenger_adapter.turn_latencies_ms) / len(challenger_adapter.turn_latencies_ms)
        if challenger_adapter.turn_latencies_ms
        else 0.0
    )

    return ArenaStatistics(
        challenger_name=challenger.name,
        benchmark_name=benchmark.name,
        total_matches=matches,
        challenger_wins=challenger_wins,
        benchmark_wins=benchmark_wins,
        draws=max(0, draws),
        avg_turns=0.0,
        avg_challenger_latency_ms=avg_latency,
        challenger_timeouts=challenger_adapter.timeout_count,
    )



def print_scorecard(stats: ArenaStatistics) -> None:
    """Pretty prints the benchmark results table."""
    table_data = [
        ["Challenger", stats.challenger_name],
        ["Benchmark", stats.benchmark_name],
        ["Matches Played", stats.total_matches],
        ["Challenger Wins", stats.challenger_wins],
        ["Benchmark Wins", stats.benchmark_wins],
        ["Draws", stats.draws],
        ["Challenger Win Rate", f"{stats.challenger_win_rate:.1f}%"],
        ["Avg Turns per Match", f"{stats.avg_turns:.1f}"],
        ["Avg Decision Latency", f"{stats.avg_challenger_latency_ms:.2f} ms"],
        ["Timeout Violations (>500ms)", stats.challenger_timeouts],
    ]

    print("\n" + "=" * 55)
    print("🏆 POKÉMON STOCKFISH BENCHMARK SCORECARD")
    print("=" * 55)
    print(tabulate(table_data, tablefmt="fancy_grid"))
    print("=" * 55 + "\n")
