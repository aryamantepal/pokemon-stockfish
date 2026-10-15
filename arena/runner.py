"""Battle Arena Runner: Executes matches, tracks ELO/winrates, and enforces turn budgets."""

from __future__ import annotations

import copy
import datetime
import importlib.util
import logging
import random
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from tabulate import tabulate

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState
from arena.replay import BOSS_AVATARS, write_replay
from arena.sim import AgentForfeit, BattleSimulator, MatchResult

logger = logging.getLogger(__name__)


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
    challenger_forfeits: int = 0
    benchmark_timeouts: int = 0
    benchmark_forfeits: int = 0
    # Showdown only: illegal choices (replaced by a random legal move), agent exceptions,
    # and battles abandoned after battle_timeout_seconds
    challenger_invalid_actions: int = 0
    challenger_errors: int = 0
    benchmark_invalid_actions: int = 0
    benchmark_errors: int = 0
    stalled_battles: int = 0

    @property
    def challenger_win_rate(self) -> float:
        if self.total_matches == 0:
            return 0.0
        return (self.challenger_wins / self.total_matches) * 100.0


class TimedAgentWrapper(BaseAgent):
    """Wraps an agent to enforce a hard per-action deadline and record decision latencies.

    Each agent call runs on a daemon thread. If it misses the deadline the harness
    stops waiting and plays a random legal move (AGENTS.md timeout policy); after
    ``max_consecutive_timeouts`` misses in a row the agent forfeits the battle.
    ``reset()`` is setup, not a move, so it gets the longer ``reset_timeout_seconds``.

    Python threads cannot be killed, so a runaway call keeps running in the
    background. The next call first waits (within its own deadline) for the old
    one to finish; if it is still running, that turn also counts as a timeout.
    """

    def __init__(
        self,
        agent: BaseAgent,
        timeout_seconds: float = 0.500,
        max_consecutive_timeouts: int = 3,
        reset_timeout_seconds: float = 10.0,
        seed: Optional[int] = None,
    ):
        super().__init__(name=agent.name)
        self.agent = agent
        self.timeout_seconds = timeout_seconds
        self.max_consecutive_timeouts = max_consecutive_timeouts
        self.reset_timeout_seconds = reset_timeout_seconds
        self.rng = random.Random(seed)
        self.latencies_ms: List[float] = []
        self.timeout_count: int = 0
        self.error_count: int = 0
        self.forfeit_count: int = 0
        self.consecutive_timeouts: int = 0
        self._inflight: Optional[threading.Thread] = None
        self._inflight_started: float = 0.0

    def _call_with_deadline(self, fn: Callable[..., Any], *args: Any, timeout: float) -> Tuple[bool, Any]:
        """Runs fn(*args), waiting at most ``timeout`` seconds in total. Returns (finished, result).

        Any still-running earlier call shares this deadline: we wait for it first and
        only start fn if it finishes in time, so an agent never runs two calls at once.
        """
        deadline = time.perf_counter() + timeout
        if self._inflight is not None:
            self._inflight.join(max(0.0, deadline - time.perf_counter()))
            if self._inflight.is_alive():
                return False, None
            self._inflight = None

        box: dict = {}

        def target() -> None:
            try:
                box["result"] = fn(*args)
            except Exception as e:
                box["error"] = e

        thread = threading.Thread(target=target, name=f"agent-{self.name}", daemon=True)
        self._inflight = thread
        self._inflight_started = time.perf_counter()
        thread.start()
        thread.join(max(0.0, deadline - time.perf_counter()))
        if thread.is_alive():
            return False, None

        self._inflight = None
        if "error" in box:
            self.error_count += 1
            logger.warning("Agent %s raised an exception: %r", self.name, box["error"])
            return True, None
        return True, box.get("result")

    def _forfeit(self, reason: str) -> None:
        self.forfeit_count += 1
        logger.warning("Agent %s forfeits: %s", self.name, reason)
        raise AgentForfeit(self, reason)

    def reset(self, battle_id: str) -> None:
        self.consecutive_timeouts = 0
        timeout = self.reset_timeout_seconds
        if self._inflight is not None and self._inflight.is_alive():
            # A call that has already outlived the reset budget is treated as hung: don't wait again
            timeout -= time.perf_counter() - self._inflight_started
            if timeout <= 0:
                self._forfeit("still running a call from a previous battle")

        finished, _ = self._call_with_deadline(self.agent.reset, battle_id, timeout=timeout)
        if not finished:
            self._forfeit(f"reset did not finish within {self.reset_timeout_seconds:.1f}s")

    def choose_action(self, state: BattleState) -> Action:
        # Agents get a private copy so they (or an abandoned thread) cannot mutate the live battle
        agent_state = copy.deepcopy(state)

        start = time.perf_counter()
        finished, action = self._call_with_deadline(
            self.agent.choose_action, agent_state, timeout=self.timeout_seconds
        )
        self.latencies_ms.append((time.perf_counter() - start) * 1000.0)

        legal = state.get_legal_actions()

        if not finished:
            self.timeout_count += 1
            self.consecutive_timeouts += 1
            logger.warning(
                "Agent %s exceeded %.0fms budget (%d consecutive). Playing a random legal move.",
                self.name,
                self.timeout_seconds * 1000.0,
                self.consecutive_timeouts,
            )
            if self.consecutive_timeouts >= self.max_consecutive_timeouts:
                self._forfeit(f"{self.consecutive_timeouts} consecutive timeouts")
            return self.rng.choice(legal) if legal else Action.create_move("struggle")

        self.consecutive_timeouts = 0
        if not isinstance(action, Action):
            return self.rng.choice(legal) if legal else Action.create_move("struggle")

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
        challenger_forfeits=challenger.forfeit_count,
    )


def run_tournament(
    challenger: BaseAgent,
    benchmark: BaseAgent,
    matches: int = 10,
    battle_format: str = "gen9randombattle",
    replay_dir: Optional[str] = None,
    seed: Optional[int] = None,
    timeout_seconds: float = 0.500,
    reset_timeout_seconds: float = 10.0,
) -> ArenaStatistics:
    """Runs a series of matches between challenger and benchmark agents.

    If ``replay_dir`` is set, every match is also saved there as a Pokémon Showdown replay.
    With a ``seed``, battle randomness and timeout fallbacks are reproducible
    (agents that use their own unseeded randomness still vary).
    """
    sim = BattleSimulator(max_turns=100, seed=seed)
    # Distinct fallback RNG streams so both sides' random timeout moves aren't correlated
    timed_challenger = TimedAgentWrapper(
        challenger, timeout_seconds, reset_timeout_seconds=reset_timeout_seconds, seed=seed
    )
    timed_benchmark = TimedAgentWrapper(
        benchmark, timeout_seconds, reset_timeout_seconds=reset_timeout_seconds,
        seed=None if seed is None else seed + 1,
    )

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
    seed: Optional[int] = None,
) -> ArenaStatistics:
    """Daily Red: challenger auto-drafts from the day's pool and battles Champion Red's team."""
    from agents.v0_heuristic.agent import HeuristicBot
    from pkmn_engine.daily import auto_draft, generate_daily_draft_pool, get_boss_team

    date_str = date_str or datetime.date.today().isoformat()
    drafted_team = auto_draft(generate_daily_draft_pool(date_str))
    boss_team = get_boss_team("red")

    sim = BattleSimulator(max_turns=100, seed=seed)
    timed_challenger = TimedAgentWrapper(challenger, timeout_seconds=0.500, seed=seed)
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


def showdown_username(agent_name: str, tag: str) -> str:
    """A valid, collision-resistant Showdown username (letters/digits, at most 18 chars)."""
    base = "".join(c for c in agent_name if c.isalnum())[:12] or "Agent"
    return f"{base}{tag}"[:18]


def load_team(path: Optional[str]) -> Optional[str]:
    """Reads a team file in Showdown export (or packed) format."""
    if path is None:
        return None
    return Path(path).read_text(encoding="utf-8")


def is_fixed_team_format(battle_format: str) -> bool:
    """True for formats where players bring their own team (everything but random battles)."""
    return "random" not in battle_format.lower()


def run_showdown_tournament(
    challenger: BaseAgent,
    benchmark: BaseAgent,
    matches: int = 10,
    battle_format: str = "gen9randombattle",
    server_host: str = "localhost",
    server_port: int = 8000,
    timeout_seconds: float = 0.500,
    challenger_team: Optional[str] = None,
    benchmark_team: Optional[str] = None,
    battle_timeout_seconds: float = 600.0,
) -> ArenaStatistics:
    """Runs ``matches`` battles between two agents on a Pokémon Showdown server via poke-env.

    Showdown is the referee: it resolves every turn with the real rules. Both agents get
    the same hard deadline / forfeit policy as the fast sim. Fixed-team formats (e.g.
    ``gen9ou``) need ``challenger_team`` and ``benchmark_team`` (Showdown export text).
    ``battle_timeout_seconds`` bounds each battle: a battle that exceeds it is counted in
    ``stalled_battles`` and the series stops there, returning the battles completed so far.
    """
    import asyncio
    import uuid

    from poke_env import AccountConfiguration

    from arena.server import ShowdownServerManager
    from pkmn_engine.agent import PokeEnvAgentAdapter

    if is_fixed_team_format(battle_format) and not (challenger_team and benchmark_team):
        raise ValueError(f"{battle_format} needs a team for both sides (Showdown export format)")

    server = ShowdownServerManager(host=server_host, port=server_port)
    server.check_or_raise()
    server_config = server.get_server_configuration()

    tag = uuid.uuid4().hex[:4]
    adapters = []
    for side, (agent, team) in enumerate(((challenger, challenger_team), (benchmark, benchmark_team))):
        adapters.append(
            PokeEnvAgentAdapter(
                agent=agent,
                timeout_seconds=timeout_seconds,
                account_configuration=AccountConfiguration(showdown_username(agent.name, f"{tag}{side}"), None),
                server_configuration=server_config,
                battle_format=battle_format,
                team=team,
                max_concurrent_battles=1,
            )
        )
    challenger_adapter, benchmark_adapter = adapters

    async def _play_all() -> int:
        # One battle at a time keeps each agent's latency budget honest (no CPU contention)
        for i in range(matches):
            try:
                await asyncio.wait_for(
                    challenger_adapter.player.battle_against(benchmark_adapter.player, n_battles=1),
                    timeout=battle_timeout_seconds,
                )
            except asyncio.TimeoutError:
                # The stuck battle still holds both players' battle slots, so stop the series
                logger.error(
                    "Battle %d of %s vs %s exceeded %.0fs; stopping this series after %d battles.",
                    i + 1, challenger.name, benchmark.name, battle_timeout_seconds, i,
                )
                return 1
        return 0

    stalled = asyncio.run(_play_all())

    battles = [b for b in challenger_adapter.player.battles.values() if b.finished]
    challenger_wins = sum(1 for b in battles if b.won)
    benchmark_wins = sum(1 for b in battles if b.lost)
    latencies = challenger_adapter.turn_latencies_ms
    return ArenaStatistics(
        challenger_name=challenger.name,
        benchmark_name=benchmark.name,
        total_matches=len(battles),
        challenger_wins=challenger_wins,
        benchmark_wins=benchmark_wins,
        draws=len(battles) - challenger_wins - benchmark_wins,
        avg_turns=sum(b.turn for b in battles) / max(1, len(battles)),
        avg_challenger_latency_ms=sum(latencies) / len(latencies) if latencies else 0.0,
        challenger_timeouts=challenger_adapter.timeout_count,
        challenger_forfeits=challenger_adapter.forfeit_count,
        benchmark_timeouts=benchmark_adapter.timeout_count,
        benchmark_forfeits=benchmark_adapter.forfeit_count,
        challenger_invalid_actions=challenger_adapter.invalid_action_count,
        challenger_errors=challenger_adapter.error_count,
        benchmark_invalid_actions=benchmark_adapter.invalid_action_count,
        benchmark_errors=benchmark_adapter.error_count,
        stalled_battles=stalled,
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
        ["Forfeits", stats.challenger_forfeits],
        ["Illegal Actions / Agent Errors", f"{stats.challenger_invalid_actions} / {stats.challenger_errors}"],
    ]
    if stats.stalled_battles:
        table_data.append(["Stalled Battles (series stopped)", stats.stalled_battles])

    print("\n" + "=" * 55)
    print("🏆 POKÉMON STOCKFISH BENCHMARK SCORECARD")
    print("=" * 55)
    print(tabulate(table_data, tablefmt="fancy_grid"))
    print("=" * 55 + "\n")
