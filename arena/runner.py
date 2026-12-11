"""Battle Arena Runner: executes matches, tracks win rates, and enforces turn budgets."""

from __future__ import annotations

import copy
import importlib.util
import json
import logging
import random
import sys
import threading
import time
from dataclasses import astuple, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from tabulate import tabulate

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent, LookaheadFallbackError
from pkmn_engine.state import BattleState
from arena.replay import write_replay
from arena.sim import AgentForfeit, BattleSimulator, MatchResult

logger = logging.getLogger(__name__)


def new_battle_clock() -> Dict[str, Any]:
    """One battle's record of the clock: missed deadlines, moves that weren't the agent's own
    choice (missed deadlines, exceptions, no or illegal action), the slowest decision, and
    whether the agent forfeited. Also the exceptions the agent raised, and its decision count and
    total latency (for a per-battle mean)."""
    return {
        "timeouts": 0, "random_moves": 0, "max_decision_ms": 0.0, "forfeited": False,
        "errors": 0, "decisions": 0, "latency_total_ms": 0.0,
    }


@dataclass
class SwitchingStats:
    turns: int = 0  # turns played, counted from turn 1
    voluntary_switches: int = 0  # a switch chosen at the start of a turn, not after a faint or a pivot move
    ko_before_moving: int = 0  # stayed in and fainted to a move before getting to act

    def __add__(self, other: "SwitchingStats") -> "SwitchingStats":
        return SwitchingStats(
            self.turns + other.turns,
            self.voluntary_switches + other.voluntary_switches,
            self.ko_before_moving + other.ko_before_moving,
        )


@dataclass
class FailedMoveStats:
    moves: int = 0  # moves the challenger used
    first_turn_moves: int = 0  # Fake Out, First Impression or Mat Block used after the first turn out
    protects: int = 0  # Protect-like moves that failed
    curses: int = 0  # Curse that changed no stat (every boost already at its limit)

    def __add__(self, other: "FailedMoveStats") -> "FailedMoveStats":
        return FailedMoveStats(*(a + b for a, b in zip(astuple(self), astuple(other))))

    @property
    def failed(self) -> int:
        return self.first_turn_moves + self.protects + self.curses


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
    # Showdown only: turn each challenger battle Terastallized (None if it never did)
    tera_turns: Optional[List[Optional[int]]] = None
    # Showdown only: how the challenger's turns went (see ``challenger_switching``)
    switching: Optional["SwitchingStats"] = None
    failed_moves: Optional["FailedMoveStats"] = None
    # From the per-battle records: battles where an LLM challenger played its fallback (None when the
    # challenger is not an LLM agent), battles with an agent exception, and the wins among the
    # clean battles (neither of those)
    llm_fallback_battles: Optional[int] = None
    exception_battles: int = 0
    unplayed_battles: int = 0  # the challenger never chose an action; left out of the clean win rate
    clean_matches: Optional[int] = None
    clean_wins: int = 0
    # Decisions each seat made on the fast sim instead of its lookahead engine, by reason (from the records)
    challenger_fallback_reasons: Dict[str, int] = field(default_factory=dict)
    benchmark_fallback_reasons: Dict[str, int] = field(default_factory=dict)

    @property
    def challenger_win_rate(self) -> float:
        if self.total_matches == 0:
            return 0.0
        return (self.challenger_wins / self.total_matches) * 100.0

    @property
    def clean_win_rate(self) -> float:
        """Win rate over the battles with no LLM fallback and no agent exception."""
        if not self.clean_matches:
            return 0.0
        return self.clean_wins / self.clean_matches * 100.0


class TimedAgentWrapper(BaseAgent):
    """Wraps an agent to enforce a hard per-action deadline and record decision latencies.

    Each agent call runs on a daemon thread. If it misses the deadline the harness
    stops waiting and plays a random legal move (AGENTS.md timeout policy); after
    ``max_consecutive_timeouts`` misses in a row the agent forfeits the battle.
    ``reset()`` is setup, not a move, so it gets the longer ``reset_timeout_seconds``.

    Python threads cannot be killed, so a runaway call keeps running in the
    background. The next call first waits (within its own deadline) for the old
    one to finish; if it is still running, that turn also counts as a timeout.

    ``battle_clocks`` keeps each battle's ``new_battle_clock`` record, by battle id;
    ``pop_battle_clock`` takes one out once the battle is recorded.
    """

    def __init__(
        self,
        agent: BaseAgent,
        timeout_seconds: float = 0.500,
        max_consecutive_timeouts: int = 3,
        reset_timeout_seconds: float = 10.0,
        seed: Optional[int] = None,
        seat: str = "agent",
    ):
        super().__init__(name=agent.name)
        self.agent = agent
        self.seat = seat  # "challenger" or "benchmark", named in a strict-mode error
        self._fallbacks_seen: Dict[str, int] = dict(getattr(agent, "fallbacks", None) or {})
        self._strict_error: Optional[LookaheadFallbackError] = None
        self.timeout_seconds = timeout_seconds
        self.max_consecutive_timeouts = max_consecutive_timeouts
        self.reset_timeout_seconds = reset_timeout_seconds
        self.rng = random.Random(seed)
        self.latencies_ms: List[float] = []
        self.timeout_count: int = 0
        self.error_count: int = 0
        self.forfeit_count: int = 0
        self.consecutive_timeouts: int = 0
        self.battle_clocks: Dict[str, Dict[str, Any]] = {}
        self._inflight: Optional[threading.Thread] = None
        self._inflight_started: float = 0.0

    def _call_with_deadline(self, fn: Callable[..., Any], *args: Any, timeout: float) -> Tuple[bool, Any]:
        """Runs fn(*args), waiting at most ``timeout`` seconds in total. Returns (finished, result).

        Any still-running earlier call shares this deadline: we wait for it first and
        only start fn if it finishes in time, so an agent never runs two calls at once.
        """
        late, self._strict_error = self._strict_error, None
        if late is not None:  # a strict error from an earlier call that had missed its deadline
            raise late
        deadline = time.perf_counter() + timeout
        inflight = self._inflight  # read once: another battle's handler may clear it meanwhile
        if inflight is not None:
            inflight.join(max(0.0, deadline - time.perf_counter()))
            if inflight.is_alive():
                return False, None
            self._inflight = None

        box: dict = {}

        def target() -> None:
            try:
                box["result"] = fn(*args)
            except LookaheadFallbackError as e:  # --no-fallback: stops the run, it is not an agent exception
                self._strict_error = box["strict"] = e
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
        if "strict" in box:
            self._strict_error = None
            raise box["strict"]
        if "error" in box:
            self.error_count += 1
            logger.warning("Agent %s raised an exception: %r", self.name, box["error"])
            return True, None
        return True, box.get("result")

    def set_strict_fallbacks(self, strict: bool) -> None:
        """With ``strict``, any fast-sim fallback of the wrapped agent raises ``LookaheadFallbackError`` and stops the run."""
        self.agent.strict_fallbacks = strict

    def check_strict(self, battle_id: str) -> None:
        """Raises a strict fallback error that came too late for its decision (the call had already missed its deadline)."""
        error, self._strict_error = self._strict_error, None
        if error is not None:
            error.where = f"{self.seat} seat, battle {battle_id}"
            raise error

    def take_fallbacks(self) -> Dict[str, int]:
        """The wrapped agent's fast-sim fallbacks by reason since the last call (or since this wrapper was made)."""
        now = dict(getattr(self.agent, "fallbacks", None) or {})
        delta = {r: n - self._fallbacks_seen.get(r, 0) for r, n in now.items() if n > self._fallbacks_seen.get(r, 0)}
        self._fallbacks_seen = now
        return delta

    def _forfeit(self, battle_id: str, reason: str) -> None:
        self.forfeit_count += 1
        self._clock(battle_id)["forfeited"] = True
        logger.warning("Agent %s forfeits %s: %s", self.name, battle_id, reason)
        raise AgentForfeit(self, reason)

    def reset(self, battle_id: str) -> None:
        self.consecutive_timeouts = 0
        timeout = self.reset_timeout_seconds
        inflight = self._inflight
        if inflight is not None and inflight.is_alive():
            # A call that has already outlived the reset budget is treated as hung: don't wait again
            timeout -= time.perf_counter() - self._inflight_started
            if timeout <= 0:
                self._forfeit(battle_id, "still running a call from a previous battle")

        errors_before = self.error_count
        try:
            finished, _ = self._call_with_deadline(self.agent.reset, battle_id, timeout=timeout)
        except LookaheadFallbackError as e:
            e.where = f"{self.seat} seat, battle {battle_id}, reset"
            raise
        self._clock(battle_id)["errors"] += self.error_count - errors_before
        if not finished:
            self._forfeit(battle_id, f"reset did not finish within {self.reset_timeout_seconds:.1f}s")

    def choose_action(self, state: BattleState) -> Action:
        # Agents get a private copy so they (or an abandoned thread) cannot mutate the live battle
        agent_state = copy.deepcopy(state)

        errors_before = self.error_count
        start = time.perf_counter()
        try:
            finished, action = self._call_with_deadline(
                self.agent.choose_action, agent_state, timeout=self.timeout_seconds
            )
        except LookaheadFallbackError as e:
            e.where = f"{self.seat} seat, battle {state.battle_id}, turn {state.turn_number}"
            raise
        latency_ms = (time.perf_counter() - start) * 1000.0
        self.latencies_ms.append(latency_ms)
        clock = self._clock(state.battle_id)
        clock["max_decision_ms"] = max(clock["max_decision_ms"], latency_ms)
        clock["decisions"] += 1
        clock["latency_total_ms"] += latency_ms
        clock["errors"] += self.error_count - errors_before

        legal = state.get_legal_actions()

        if not finished:
            self.timeout_count += 1
            self.consecutive_timeouts += 1
            clock["timeouts"] += 1
            clock["random_moves"] += 1
            logger.warning(
                "Agent %s exceeded %.0fms budget in %s, turn %d (%d consecutive). Playing a random legal move.",
                self.name,
                self.timeout_seconds * 1000.0,
                state.battle_id,
                state.turn_number,
                self.consecutive_timeouts,
            )
            if self.consecutive_timeouts >= self.max_consecutive_timeouts:
                self._forfeit(state.battle_id, f"{self.consecutive_timeouts} consecutive timeouts")
            return self.rng.choice(legal) if legal else Action.create_move("struggle")

        self.consecutive_timeouts = 0
        if not isinstance(action, Action):
            clock["random_moves"] += 1
            logger.warning(
                "Agent %s returned no action in %s, turn %d. Playing a random legal move.",
                self.name, state.battle_id, state.turn_number,
            )
            return self.rng.choice(legal) if legal else Action.create_move("struggle")

        return action

    def _clock(self, battle_id: str) -> Dict[str, Any]:
        return self.battle_clocks.setdefault(battle_id, new_battle_clock())

    def note_random_move(self, battle_id: str) -> None:
        """Counts a move played in place of the agent's choice outside this wrapper (an illegal action)."""
        self._clock(battle_id)["random_moves"] += 1

    def pop_battle_clock(self, battle_id: str) -> Dict[str, Any]:
        """A battle's ``new_battle_clock`` record, forgotten afterwards."""
        return self.battle_clocks.pop(battle_id, None) or new_battle_clock()


def load_agent_from_path(agent_path_or_keyword: str) -> BaseAgent:
    """Loads an agent instance given a file path or keyword ('random', 'v0-heuristic', or an LLM League player such as
    'llm:deepseek/deepseek-chat' and its dry-run copy 'llm-mock:deepseek/deepseek-chat')."""
    keyword = agent_path_or_keyword.strip().lower()

    if keyword in ("random", "randombot", "magikarp"):
        from agents.random.agent import RandomBot
        return RandomBot()

    if keyword in ("max-power", "max_power", "maxpower", "maxpowerbot", "rampardos"):
        from agents.max_power.agent import MaxPowerBot
        return MaxPowerBot()

    if keyword in ("v0-heuristic", "v0_heuristic", "heuristic", "heuristicbot", "alakazam"):
        from agents.v0_heuristic.agent import HeuristicBot
        return HeuristicBot()

    if keyword in ("v1-search", "v1_search", "search", "searchbot", "mewtwo"):
        from agents.v1_search.agent import SearchBot
        return SearchBot()

    if keyword in ("v2-pokechamp", "v2_pokechamp", "arceus"):
        from agents.arceus.agent import Arceus
        return Arceus()

    if keyword in ("v2-pokechamp-cpu", "v2_pokechamp_cpu", "arceus-cpu", "arceuscpu"):
        from agents.arceus_cpu.agent import ArceusCPU
        return ArceusCPU()

    if keyword.startswith(("llm:", "llm-mock:")):  # an LLM League player: llm:deepseek/deepseek-chat
        from agents.llm_player.agent import LLMPlayer, parse_spec
        kind, _, player = agent_path_or_keyword.strip().partition(":")
        provider, model = parse_spec(player)
        return LLMPlayer(provider, model, mock=kind.lower() == "llm-mock")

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

    # Use the first BaseAgent subclass, preferring one defined in this file over one it imports
    found = [a for a in vars(mod).values() if isinstance(a, type) and issubclass(a, BaseAgent) and a is not BaseAgent]
    own = [a for a in found if a.__module__ == module_name]
    if not found:
        raise ValueError(f"No BaseAgent subclass found in {path}")
    return (own or found)[0]()


# Every per-battle record carries these (``ResultsWriter`` and ``arena.ab`` refuse one that does not): the fast-sim
# fallbacks of each seat's own agent instance in that battle, in total and by reason (``FALLBACK_REASONS``).
FALLBACK_FIELDS = ("challenger_fallbacks", "benchmark_fallbacks",
                   "challenger_fallback_reasons", "benchmark_fallback_reasons")


class MissingFallbackFields(ValueError):
    """A per-battle record without the fallback fields, so its fast-sim fallbacks would go uncounted."""


def fallback_fields(challenger: Dict[str, int], benchmark: Dict[str, int]) -> Dict[str, Any]:
    """The four ``FALLBACK_FIELDS`` from the two seats' fallbacks by reason."""
    return {
        "challenger_fallbacks": sum(challenger.values()), "benchmark_fallbacks": sum(benchmark.values()),
        "challenger_fallback_reasons": dict(challenger), "benchmark_fallback_reasons": dict(benchmark),
    }


def validate_fallback_fields(record: Dict[str, Any], where: str = "record") -> None:
    """Raises ``MissingFallbackFields`` unless ``record`` has all four ``FALLBACK_FIELDS``, with ints and dicts that agree."""
    missing = [f for f in FALLBACK_FIELDS if f not in record]
    if missing:
        raise MissingFallbackFields(f"{where} has no {', '.join(missing)}")
    for side in ("challenger", "benchmark"):
        total, reasons = record[f"{side}_fallbacks"], record[f"{side}_fallback_reasons"]
        if not isinstance(total, int) or isinstance(total, bool) or not isinstance(reasons, dict) \
                or total != sum(reasons.values()):
            raise MissingFallbackFields(f"{where}: {side}_fallbacks {total!r} does not match {side}_fallback_reasons {reasons!r}")


def battle_fallbacks(challenger: TimedAgentWrapper, benchmark: TimedAgentWrapper, battle_id: str) -> Dict[str, Any]:
    """This battle's ``FALLBACK_FIELDS``, read from each seat's own agent instance. Raises a strict error that came late."""
    challenger.check_strict(battle_id)
    benchmark.check_strict(battle_id)
    return fallback_fields(challenger.take_fallbacks(), benchmark.take_fallbacks())


def sum_reasons(records: List[Dict[str, Any]], side: str) -> Dict[str, int]:
    """One seat's fallbacks by reason, totalled over ``records``."""
    total: Dict[str, int] = {}
    for r in records:
        for reason, n in (r.get(f"{side}_fallback_reasons") or {}).items():
            total[reason] = total.get(reason, 0) + n
    return total


def format_fallbacks(reasons: Dict[str, int]) -> str:
    return ", ".join(f"{r} {n}" for r, n in sorted(reasons.items())) or "0"


def battle_record(
    battle_id: str, battle_format: str, challenger: TimedAgentWrapper, benchmark_name: str,
    outcome: str, turns: int, clock: Dict[str, Any], fallbacks: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """One battle's line for ``--results-jsonl``: the outcome for the challenger and how it played.

    ``clock`` is the challenger's ``new_battle_clock`` record, and ``fallbacks`` is ``battle_fallbacks`` (a record
    without it cannot be written). When the challenger is an
    ``LLMAgent`` the record also carries ``llm_fallback`` (and the reason) and that battle's
    LLM calls, tokens and cost."""
    decisions = clock["decisions"]
    record: Dict[str, Any] = {
        "battle_id": battle_id,
        "format": battle_format,
        "challenger": challenger.name,
        "benchmark": benchmark_name,
        "outcome": outcome,
        "turns": turns,
        "latency_mean_ms": round(clock["latency_total_ms"] / decisions, 2) if decisions else 0.0,
        "latency_max_ms": round(clock["max_decision_ms"], 2),
        "timeouts": clock["timeouts"],
        "random_moves": clock["random_moves"],
        "agent_exceptions": clock["errors"],
        # The challenger never chose an action: the battle broke before it played (a hung reset, a
        # crashed handler), so the result says nothing about its strength.
        "unplayed": decisions == 0,
    }
    if fallbacks is not None:
        record.update(fallbacks)
    finished = getattr(challenger.agent, "battle_finished", None)
    if finished is not None:  # an agent that keeps notes across battles learns the result here
        finished(battle_id, outcome)
    summary = getattr(challenger.agent, "llm_battle_summary", None)
    if summary is not None:
        record.update(summary(battle_id))
    return record


def _summarize_records(stats: ArenaStatistics, records: List[Dict[str, Any]]) -> ArenaStatistics:
    """Fills the fallback and clean-win fields of ``stats`` from the per-battle records."""
    if any("llm_fallback" in r for r in records):
        stats.llm_fallback_battles = sum(1 for r in records if r.get("llm_fallback"))
    stats.challenger_fallback_reasons = sum_reasons(records, "challenger")
    stats.benchmark_fallback_reasons = sum_reasons(records, "benchmark")
    stats.exception_battles = sum(1 for r in records if r["agent_exceptions"])
    stats.unplayed_battles = sum(1 for r in records if r.get("unplayed"))
    clean = [r for r in records if not r.get("llm_fallback") and not r["agent_exceptions"] and not r.get("unplayed")]
    stats.clean_matches = len(clean)
    stats.clean_wins = sum(1 for r in clean if r["outcome"] == "win")
    return stats


class ResultsWriter:
    """Appends one JSON line per battle to ``path`` (created or emptied when the run starts)."""

    def __init__(self, path: Optional[str]):
        self.path = Path(path) if path else None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text("", encoding="utf-8")

    def write(self, record: Dict[str, Any]) -> None:
        validate_fallback_fields(record, f"the record of {record.get('battle_id', '?')}")
        if self.path is None:
            return
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")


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
        challenger_errors=challenger.error_count,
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
    results_jsonl: Optional[str] = None,
    strict_fallbacks: bool = False,
) -> ArenaStatistics:
    """Runs a series of matches between challenger and benchmark agents.

    ``results_jsonl`` is a file that gets one line per battle (see ``battle_record``). With ``strict_fallbacks``, a
    lookahead agent's fall back to the fast sim raises ``LookaheadFallbackError`` and stops the run.

    If ``replay_dir`` is set, every match is also saved there as a Pokémon Showdown replay.
    With a ``seed``, battle randomness and timeout fallbacks are reproducible
    (agents that use their own unseeded randomness still vary).
    """
    sim = BattleSimulator(max_turns=100, seed=seed)
    # Distinct fallback RNG streams so both sides' random timeout moves aren't correlated
    timed_challenger = TimedAgentWrapper(
        challenger, timeout_seconds, reset_timeout_seconds=reset_timeout_seconds, seed=seed, seat="challenger"
    )
    timed_benchmark = TimedAgentWrapper(
        benchmark, timeout_seconds, reset_timeout_seconds=reset_timeout_seconds,
        seed=None if seed is None else seed + 1, seat="benchmark",
    )
    timed_challenger.set_strict_fallbacks(strict_fallbacks)
    timed_benchmark.set_strict_fallbacks(strict_fallbacks)

    results: List[MatchResult] = []
    records: List[Dict[str, Any]] = []
    writer = ResultsWriter(results_jsonl)
    for i in range(matches):
        # Alternate sides (player 1 / player 2) to prevent side-advantage bias
        p1, p2 = (timed_challenger, timed_benchmark) if i % 2 == 0 else (timed_benchmark, timed_challenger)
        res = sim.run_battle(p1, p2, battle_id=f"battle-{i+1}")
        results.append(res)
        outcome = "win" if res.winner == timed_challenger.name else "draw" if res.winner == "draw" else "loss"
        record = battle_record(f"battle-{i+1}", battle_format, timed_challenger, benchmark.name, outcome, res.turns,
                               timed_challenger.pop_battle_clock(f"battle-{i+1}"),
                               battle_fallbacks(timed_challenger, timed_benchmark, f"battle-{i+1}"))
        records.append(record)
        writer.write(record)
        if replay_dir:
            write_replay(replay_dir, f"battle-{i+1}", res.protocol, p1.name, p2.name)

    return _summarize_records(_summarize(timed_challenger, benchmark.name, results), records)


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
    on_battle: Optional[Callable[[dict], None]] = None,
    results_jsonl: Optional[str] = None,
    strict_fallbacks: bool = False,
) -> ArenaStatistics:
    """Runs ``matches`` battles between two agents on a Pokémon Showdown server via poke-env.

    Showdown is the referee: it resolves every turn with the real rules. Both agents get
    the same hard deadline / forfeit policy as the fast sim. Fixed-team formats (e.g.
    ``gen9ou``) need ``challenger_team`` and ``benchmark_team`` (Showdown export text).
    ``battle_timeout_seconds`` bounds each battle: a battle that exceeds it is counted in
    ``stalled_battles`` and the series stops there, returning the battles completed so far.
    ``results_jsonl`` is a file that gets one line per battle (see ``battle_record``). With ``strict_fallbacks``, a
    lookahead agent's fall back to the fast sim raises ``LookaheadFallbackError`` and stops the series.
    """
    import asyncio
    import uuid

    from poke_env import AccountConfiguration

    from arena.server import server_configuration
    from pkmn_engine.agent import PokeEnvAgentAdapter

    if is_fixed_team_format(battle_format) and not (challenger_team and benchmark_team):
        raise ValueError(f"{battle_format} needs a team for both sides (Showdown export format)")
    server_config = server_configuration(server_host, server_port)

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
    for seat, adapter in zip(("challenger", "benchmark"), adapters):
        adapter.timed.seat = seat
        adapter.timed.set_strict_fallbacks(strict_fallbacks)

    recorded = set()
    records: List[Dict[str, Any]] = []
    writer = ResultsWriter(results_jsonl)

    def record_finished() -> None:
        for adapter in adapters:
            adapter.raise_strict_error()  # a strict fallback forfeited its battle: stop before recording it
        for battle in challenger_adapter.player.battles.values():
            if not battle.finished or battle.battle_tag in recorded:
                continue
            recorded.add(battle.battle_tag)
            clocks = [adapter.timed.pop_battle_clock(battle.battle_tag) for adapter in adapters]
            record = battle_record(
                battle.battle_tag, battle_format, challenger_adapter.timed, benchmark.name,
                "win" if battle.won else "loss" if battle.lost else "draw", battle.turn, clocks[0],
                battle_fallbacks(challenger_adapter.timed, benchmark_adapter.timed, battle.battle_tag),
            )
            records.append(record)
            writer.write(record)
            if on_battle is not None:
                on_battle({
                    "battle_id": battle.battle_tag,
                    "score": 1.0 if battle.won else 0.0 if battle.lost else 0.5,
                    "turns": battle.turn,
                    "clocks": clocks,
                    **{f: record[f] for f in FALLBACK_FIELDS},
                    "protocol": ["|".join(parts) for parts in getattr(battle, "_replay_data", ())],
                })

    async def _play_all() -> int:
        # One battle at a time keeps each agent's latency budget honest (no CPU contention)
        for i in range(matches):
            try:
                await asyncio.wait_for(
                    challenger_adapter.player.battle_against(benchmark_adapter.player, n_battles=1),
                    timeout=battle_timeout_seconds,
                )
                record_finished()
            except asyncio.TimeoutError:
                record_finished()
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
    tera_turns = [challenger_tera_turn(b) for b in battles]
    benchmark_wins = sum(1 for b in battles if b.lost)
    latencies = challenger_adapter.turn_latencies_ms
    return _summarize_records(ArenaStatistics(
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
        tera_turns=tera_turns,
        switching=sum((challenger_switching(b) for b in battles), SwitchingStats()),
        failed_moves=sum((challenger_failed_moves(b) for b in battles), FailedMoveStats()),
    ), records)


def challenger_tera_turn(battle: Any) -> Optional[int]:
    """The turn ``battle``'s player Terastallized, from the protocol, or None if they never did.

    ``|turn|N`` arrives before that turn's actions. A Terastallize for our side
    (``|-terastallize|p1a:...``) is charged to the current turn, or to turn 1 if it
    appears before the first turn marker.
    """
    role = getattr(battle, "player_role", None)
    if role not in ("p1", "p2"):
        return None
    turn = 0
    found: Optional[int] = None
    for parts in getattr(battle, "_replay_data", ()):
        if len(parts) >= 3 and parts[1] == "turn":
            try:
                turn = int(parts[2])
            except ValueError:
                continue
        elif found is None and len(parts) >= 3 and parts[1] == "-terastallize" and str(parts[2]).startswith(role):
            found = turn or 1
    return found


def challenger_switching(battle: Any) -> SwitchingStats:
    """Counts, from the protocol, the turns ``battle``'s player stayed in and was KO'd before it moved.

    A turn runs from ``|turn|N`` to the next ``|turn|``. The player's switch before any move
    that turn is a voluntary one; a switch after a faint or a move is forced or a pivot. A faint
    from a move (a ``|-damage|`` line with no ``[from]``) before the player's own first action,
    with no switch that turn, is a KO before moving, which only happens to a slower Pokémon
    (or one facing priority).
    """
    role = getattr(battle, "player_role", None)
    stats = SwitchingStats()
    if role not in ("p1", "p2"):
        return stats
    in_turn = False
    switched = acted = fainted = hit_by_move = False

    def close_turn() -> None:
        if in_turn:
            stats.turns += 1

    for parts in getattr(battle, "_replay_data", ()):
        if len(parts) < 3:
            continue
        kind, who = parts[1], str(parts[2])
        if kind == "turn":
            close_turn()
            in_turn, switched, acted, fainted, hit_by_move = True, False, False, False, False
            continue
        if not in_turn:
            continue
        if not who.startswith(role):
            continue
        if kind == "-damage":
            hit_by_move = not any(str(x).startswith("[from]") for x in parts[3:])
        elif kind in ("switch", "drag"):
            if not acted and not fainted:
                stats.voluntary_switches += kind == "switch"
                switched = True
        elif kind in ("move", "cant"):
            acted = True
        elif kind == "faint":
            if not (acted or switched or fainted) and hit_by_move:
                stats.ko_before_moving += 1
            fainted = True
    close_turn()
    return stats


PROTECT_MOVES = {"Protect", "Detect", "Spiky Shield", "King's Shield", "Baneful Bunker", "Burning Bulwark", "Obstruct", "Silk Trap", "Endure", "Quick Guard", "Wide Guard", "Max Guard"}


def challenger_failed_moves(battle: Any) -> FailedMoveStats:
    """Counts, from the protocol, the challenger's moves that failed because of a counter it could have tracked.

    A first-turn move is reported by Showdown's ``|-hint|`` ("only works on your first turn out"),
    a Protect that failed by ``|-fail|`` right after it, and a Curse that did nothing by the
    lack of any stat change before the next move or turn.
    """
    role = getattr(battle, "player_role", None)
    stats = FailedMoveStats()
    if role not in ("p1", "p2"):
        return stats
    ours = False  # the last move on the protocol was ours
    last = ""
    curse_open = False  # our Curse has not changed a stat yet

    def close_curse() -> None:
        nonlocal curse_open
        stats.curses += curse_open
        curse_open = False

    for parts in getattr(battle, "_replay_data", ()):
        if len(parts) < 3:
            continue
        kind, who = parts[1], str(parts[2])
        if kind in ("move", "cant", "turn", "upkeep", "faint", "switch", "drag"):
            close_curse()
        if kind == "move":
            ours, last = who.startswith(role), str(parts[3]) if len(parts) > 3 else ""
            if ours:
                stats.moves += 1
                curse_open = last == "Curse" and str(parts[4] if len(parts) > 4 else "").startswith(role)  # a Ghost's Curse targets the foe
        elif kind == "-hint" and ours and "first turn out" in who:
            stats.first_turn_moves += 1
        elif kind == "-fail" and ours and who.startswith(role) and last in PROTECT_MOVES:
            stats.protects += 1
        elif kind in ("-boost", "-unboost", "-start") and who.startswith(role):
            curse_open = False
    close_curse()
    return stats


def format_failed_moves_summary(stats: FailedMoveStats, battles: int) -> str:
    """One line on the challenger's moves that failed for want of a counter."""
    per_battle = lambda n: n / battles if battles else 0.0
    return (
        f"Failed repeats: {stats.failed} ({per_battle(stats.failed):.2f} per battle, {stats.moves} moves): "
        f"first-turn moves {stats.first_turn_moves}, Protect {stats.protects}, Curse with nothing to raise {stats.curses}"
    )


def format_switching_summary(stats: SwitchingStats, battles: int) -> str:
    """One line on the challenger's switching and its KOs before moving."""
    per_battle = lambda n: n / battles if battles else 0.0
    per_100 = stats.ko_before_moving / stats.turns * 100 if stats.turns else 0.0
    return (
        f"Switching: {stats.voluntary_switches} voluntary switches ({per_battle(stats.voluntary_switches):.2f} per battle); "
        f"stayed in and KO'd before moving: {stats.ko_before_moving} ({per_battle(stats.ko_before_moving):.2f} per battle, "
        f"{per_100:.2f} per 100 turns, {stats.turns} turns)"
    )


def format_tera_summary(turns: List[Optional[int]]) -> str:
    """One-block summary of when the challenger Terastallized."""
    used = [t for t in turns if t is not None]
    n = len(turns)
    early = sum(1 for t in used if t <= 2)
    if used:
        ordered = sorted(used)
        mid = len(ordered) // 2
        median: float = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
        median_text = f"{median:g}"
    else:
        median_text = "n/a"
    counts: dict = {}
    for t in used:
        counts[t] = counts.get(t, 0) + 1
    histogram = ", ".join(f"{t}:{counts[t]}" for t in sorted(counts)) or "none"
    return (
        f"Tera: {len(used)}/{n} battles, median turn {median_text}, "
        f"turns 1-2: {early} ({100.0 * early / max(1, n):.1f}%)\n"
        f"Tera turns: {histogram}"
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
        ["Timeout Violations", stats.challenger_timeouts],
        ["Forfeits", stats.challenger_forfeits],
        ["Illegal Actions / Agent Errors", f"{stats.challenger_invalid_actions} / {stats.challenger_errors}"],
    ]
    table_data += [
        ["Fast-sim fallbacks, challenger", format_fallbacks(stats.challenger_fallback_reasons)],
        ["Fast-sim fallbacks, benchmark", format_fallbacks(stats.benchmark_fallback_reasons)],
    ]
    if stats.clean_matches is not None:
        fallbacks = "n/a" if stats.llm_fallback_battles is None else stats.llm_fallback_battles
        table_data += [
            ["LLM fallback battles", fallbacks],
            ["Agent exceptions (battles)", f"{stats.challenger_errors} ({stats.exception_battles})"],
            ["Unplayed battles (no decision made)", stats.unplayed_battles],
            ["Clean Win Rate", f"{stats.clean_win_rate:.1f}% ({stats.clean_wins}/{stats.clean_matches} battles, "
                               "no fallback, exception or unplayed battle)"],
        ]
    if stats.stalled_battles:
        table_data.append(["Stalled Battles (series stopped)", stats.stalled_battles])

    print("\n" + "=" * 55)
    print("🏆 POKÉMON STOCKFISH BENCHMARK SCORECARD")
    print("=" * 55)
    print(tabulate(table_data, tablefmt="fancy_grid"))
    print("=" * 55)
    if stats.tera_turns is not None:
        print(format_tera_summary(stats.tera_turns))
    if stats.switching is not None:
        print(format_switching_summary(stats.switching, stats.total_matches))
    if stats.failed_moves is not None:
        print(format_failed_moves_summary(stats.failed_moves, stats.total_matches))
    print()
