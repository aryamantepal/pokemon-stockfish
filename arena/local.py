"""The local runner: real Showdown battles with no server and no websocket (``--engine local``).

Each worker is a Python process with its own copy of both agents and one Node process
(``arena/local_host.js``) that runs Showdown's own ``BattleStream``. The simulator emits, per side, the
lines that side's websocket would have carried: its protocol log with `|split|` resolved and its
``|request|``. Python feeds those lines to a poke-env ``Battle``, one per side, in the order and with
the dispatch poke-env's ``Player`` uses, and builds the agent's ``BattleState`` with the same
``BattleState.from_poke_env`` the server path uses. So an agent sees what it would see on a server:
the opponent's unrevealed Pokémon, moves and items never reach a side's ``Battle``, because they are
not in that side's lines.

The clock and forfeit policy are ``TimedAgentWrapper``'s, shared with the server path. Both agents
decide at the same time, as the two adapters do on a server. Each worker runs each agent, inside its clock, in a process
of its own (``arena/agent_process.py``), so one agent's Python work cannot hold the GIL while the other's clock runs.
Workers play one battle at a time, so each decision has its agent's process to itself. How much CPU the other
workers take from it is up to the caller: the clock counts wall time (see ``results/fast-runner-2026-11-26/``).
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import random
import subprocess
import time
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

from arena.agent_process import AgentProcess
from arena.runner import (
    ArenaStatistics, FailedMoveStats, ResultsWriter, SwitchingStats, TimedAgentWrapper, _summarize_records,
    battle_fallbacks, battle_record, challenger_failed_moves, challenger_switching, challenger_tera_turn,
    is_fixed_team_format, load_agent_from_path,
)
from arena.sim import AgentForfeit
from pkmn_engine.agent import LookaheadFallbackError, PokeEnvAgentAdapter
from pkmn_engine.oracle import OracleBattleState
from pkmn_engine.showdown_sim import SHOWDOWN_DIR, available
from pkmn_engine.state import IGNORE_OWN_TERA_ENV, BattleState

if TYPE_CHECKING:
    from arena.decision_log import DecisionLog

logger = logging.getLogger(__name__)

Clocked = Union[TimedAgentWrapper, AgentProcess]  # an agent behind its clock, in this process or in its own


def last_search(timed: Clocked) -> Optional[Dict[str, Any]]:
    """The clocked agent's ``last_search`` after its latest decision: an ``AgentProcess`` keeps the copy its child sent
    back, a ``TimedAgentWrapper`` reads its agent's. None for an agent that keeps none."""
    if isinstance(timed, AgentProcess):
        return timed.last_search
    search: Optional[Dict[str, Any]] = getattr(timed.agent, "last_search", None)
    return search

HOST = Path(__file__).with_name("local_host.js")
NAMES = ("ChallengerBot", "BenchmarkBot")  # the two Showdown usernames; sides alternate between p1 and p2
MESSAGES_TO_IGNORE = {"t:", "expire", "uhtmlchange", "tempnotify", "tempnotifyoff"}  # poke-env's Player ignores these
MAX_CHOICE_RETRIES = 5  # choices Showdown may reject for one request before the side plays its default


class HostError(RuntimeError):
    """The Node battle host failed or died."""


class BattleHost:
    """One Node process hosting one battle at a time. ``close`` (or ``with``) stops Node."""

    def __init__(self, showdown_dir: Path = SHOWDOWN_DIR):
        if not available():
            raise HostError(f"needs node and a built Showdown in {showdown_dir} (scripts/setup_showdown.sh)")
        self.showdown_dir = Path(showdown_dir)
        self.proc = self._spawn()

    def _spawn(self) -> subprocess.Popen:
        return subprocess.Popen(
            ["node", str(HOST), str(self.showdown_dir)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
        )

    def _send(self, request: Dict[str, Any]) -> Dict[str, Any]:
        import json

        try:
            self.proc.stdin.write(json.dumps(request) + "\n")
            self.proc.stdin.flush()
            line = self.proc.stdout.readline()
        except (OSError, ValueError) as e:
            raise HostError(f"the battle host failed: {e!r}") from e
        if not line:
            raise HostError("the battle host exited")
        reply = json.loads(line)
        if "error" in reply:
            raise HostError(reply["error"])
        return reply

    def start(self, battle_format: str, seed: Any, players: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Starts a battle (ending any earlier one) and returns each side's first lines. ``seed`` and each
        player's optional ``seed`` are Showdown PRNG seeds: four 16-bit words (or one int, see local_host.js)."""
        if self.proc.poll() is not None:
            self.proc = self._spawn()
        return self._send({"op": "start", "format": battle_format, "seed": seed, "players": players})

    def choose(self, choices: Dict[str, str]) -> Dict[str, Any]:
        return self._send({"op": "choose", "choices": choices})

    def forfeit(self, side: str) -> Dict[str, Any]:
        return self._send({"op": "forfeit", "side": side})

    def restart(self) -> None:
        """Stops Node and starts a fresh one, for after a battle failed in it."""
        self.close()
        self.proc = self._spawn()

    def close(self) -> None:
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def __enter__(self) -> "BattleHost":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _new_battle(battle_tag: str, username: str) -> Any:
    from poke_env.battle import Battle

    log = logging.getLogger("arena.local.poke_env")
    log.setLevel(logging.ERROR)
    return Battle(battle_tag=battle_tag, username=username, logger=log, gen=9, save_replays=False)


@dataclass
class Seat:
    """One side of a battle: its poke-env ``Battle`` (this side's view only) and its agent's clock."""

    role: str  # "p1" or "p2"
    battle: Any
    timed: Clocked
    needs_choice: bool = False
    started: bool = False  # reset() has been called for this battle
    choices_sent: int = 0  # for this request: more than one means Showdown rejected an earlier one
    invalid_actions: int = 0
    last_choice: Optional[str] = None
    read_own_tera: Optional[bool] = None  # False: leave our Tera types unknown (A/B only); None: the default
    log: Optional[List[Dict[str, Any]]] = None  # this battle's decision rows, when the decision log records this side
    oracle_from: Optional["Seat"] = field(default=None, repr=False)  # --oracle-teams: this agent is shown that seat's true team

    def feed(self, lines: List[str]) -> None:
        """Hands this side's lines to its ``Battle`` the way poke-env's ``Player`` does.

        A rejected choice (``|error|``) means the simulator still waits for this side: it decides again."""
        for line in lines:
            parts = line.split("|")
            if len(parts) == 1:
                continue
            kind = parts[1]
            if kind == "":
                self.battle.parse_message(parts)
            elif kind in MESSAGES_TO_IGNORE:
                continue
            elif kind == "request":
                if parts[2]:
                    import json

                    self.battle.parse_request(json.loads(parts[2]), False)
                    self.needs_choice = not self.battle.wait
                    self.choices_sent = 0
            elif kind == "win":
                self.battle.won_by(parts[2])
                self.needs_choice = False
            elif kind == "tie":
                self.battle.tied()
                self.needs_choice = False
            elif kind == "error":
                logger.info("%s: Showdown rejected %r: %s", self.role, self.last_choice, line)
                self.needs_choice = not self.battle.finished
            elif kind == "bigerror":
                logger.warning("%s: %s", self.role, line)
            else:
                self.battle.parse_message(parts)

    def decide(self) -> Optional[str]:
        """The choice string for the current request, or None to forfeit. Runs on a worker thread."""
        battle = self.battle
        try:
            if not self.started:
                self.started = True
                self.timed.reset(battle.battle_tag)
            if self.choices_sent > MAX_CHOICE_RETRIES:
                return "default"
            if battle.teampreview:
                return self.team_order()
            state = BattleState.from_poke_env(battle, self.read_own_tera)
            if self.oracle_from is not None:  # an oracle experiment (pkmn_engine/oracle.py): the local runner alone does this
                state = OracleBattleState.of(state, BattleState.from_poke_env(self.oracle_from.battle).team)
            random_before = self._random_moves() if self.log is not None else 0
            action = self.timed.choose_action(state)
        except AgentForfeit:
            return None
        order, invalid = PokeEnvAgentAdapter.resolve_order(self.timed, action, state, battle)
        self.invalid_actions += invalid
        if self.log is not None:
            from arena.decision_log import decision_row

            own = self._random_moves() == random_before
            # An agent that keeps its search (agents/arceus_traced) sets last_search in the call that just finished
            # (an AgentProcess brings it back from its child with the move); a missed deadline or an exception leaves
            # own False, and the search is not this move's
            search = last_search(self.timed) if own else None
            self.log.append(decision_row(state, action, own=own, search=search))
        message = order.message
        return message.removeprefix("/choose ")

    def _random_moves(self) -> int:
        """Moves played in place of the agent's choice so far this battle (the clock's count)."""
        return int(self.timed.battle_clocks.get(self.battle.battle_tag, {}).get("random_moves", 0))

    def team_order(self) -> str:
        """A random lead and order at team preview. On a server poke-env's ``Player.random_teampreview`` picks
        it, without asking the agent or starting its clock, so this does the same."""
        members = list(range(1, len(self.battle.team) + 1))
        self.timed.rng.shuffle(members)
        team = list(self.battle.team.values())
        for i in members:
            team[i - 1]._selected_in_teampreview = True
        return "team " + "".join(map(str, members))


@dataclass
class BattleResult:
    battle_id: str
    record: Dict[str, Any]
    challenger_clock: Dict[str, Any]
    benchmark_clock: Dict[str, Any]
    challenger_invalid: int
    benchmark_invalid: int
    tera_turn: Optional[int]
    switching: SwitchingStats
    failed_moves: FailedMoveStats
    stalled: bool = False
    protocol: List[str] = field(default_factory=list)  # the challenger's lines, only when asked for


def play_battle(
    host: BattleHost,
    challenger: Clocked,
    benchmark: Clocked,
    *,
    index: int,
    battle_format: str = "gen9randombattle",
    seed: Optional[int] = None,
    challenger_team: Optional[str] = None,
    benchmark_team: Optional[str] = None,
    battle_timeout_seconds: float = 600.0,
    pool: Optional[ThreadPoolExecutor] = None,
    keep_protocol: bool = False,
    decision_log: Optional["DecisionLog"] = None,
    oracle_challenger: bool = False,
) -> BattleResult:
    """Plays battle number ``index`` (0-based) and returns its result. Each agent's clock is a ``TimedAgentWrapper``
    in this process or an ``AgentProcess``; the runner's workers use ``AgentProcess``.

    The challenger is p1 on even indexes and p2 on odd ones. ``seed`` fixes the simulator's randomness
    (teams, rolls, speed ties); agents with their own unseeded randomness still vary.
    The record's fallbacks are what each seat's own agent logged since the wrappers' last battle.
    ``decision_log`` records each decision of the sides it logs, written when the battle ends (not if it stalls).
    ``oracle_challenger`` shows the challenger the opponent's true team in each state (``OracleBattleState``), for
    ceiling tests (``agents/arceus_oracle``); off, every agent gets a plain ``BattleState``."""
    battle_id = f"battle-{battle_format}-{index + 1}"
    challenger_is_p1 = index % 2 == 0
    timed = (challenger, benchmark) if challenger_is_p1 else (benchmark, challenger)
    teams = (challenger_team, benchmark_team) if challenger_is_p1 else (benchmark_team, challenger_team)
    names = NAMES if challenger_is_p1 else NAMES[::-1]
    seats = {
        role: Seat(role, _new_battle(battle_id, names[i]), timed[i])
        for i, role in enumerate(("p1", "p2"))
    }
    ours = seats["p1" if challenger_is_p1 else "p2"]
    theirs = seats["p2" if challenger_is_p1 else "p1"]
    if oracle_challenger:
        ours.oracle_from = theirs
    if os.environ.get(IGNORE_OWN_TERA_ENV) == "benchmark":  # an A/B holds the opponent at the old behaviour; "1" does it for both
        theirs.read_own_tera = False
    if decision_log is not None:
        ours.log = [] if decision_log.logs("challenger") else None
        theirs.log = [] if decision_log.logs("benchmark") else None
    # Showdown's PRNG state is four 16-bit words. Draw every word, for the battle and for each side's team, from
    # one mixed stream, so that battles with nearby seeds don't share most of their PRNG state.
    mixer = random.Random(random.getrandbits(64) if seed is None else seed * 1_000_003 + index)
    sim_seed = [mixer.getrandbits(16) for _ in range(4)]
    player_seeds = [[mixer.getrandbits(16) for _ in range(4)] for _ in range(2)]

    own_pool = pool is None
    pool = pool or ThreadPoolExecutor(max_workers=2)
    deadline = time.monotonic() + battle_timeout_seconds
    stalled = False
    try:
        reply = host.start(
            battle_format, sim_seed, [{"name": names[i], "team": teams[i], "seed": player_seeds[i]} for i in range(2)],
        )
        while True:
            for role, seat in seats.items():
                seat.feed(reply["msgs"][role])
            if ours.battle.finished or reply["ended"]:
                break
            deciding = [s for s in seats.values() if s.needs_choice]
            if not deciding:
                raise HostError(f"{battle_id}: no side has a request to answer")
            if time.monotonic() > deadline:
                stalled = True
                break
            futures: Dict[Future, Seat] = {pool.submit(s.decide): s for s in deciding}
            choices: Dict[str, str] = {}
            forfeiter: Optional[Seat] = None
            try:
                for future in as_completed(futures):
                    seat = futures[future]
                    choice = future.result()
                    if choice is None:
                        forfeiter = forfeiter or seat
                    else:
                        choices[seat.role] = choice
                        seat.last_choice = choice
                        seat.needs_choice = False
                        seat.choices_sent += 1
            except BaseException:
                wait(futures)  # the other side's decision must not run on into the worker's next battle
                raise
            reply = host.forfeit(forfeiter.role) if forfeiter else host.choose(choices)
    finally:
        if own_pool:
            pool.shutdown(wait=False)

    battle = ours.battle
    outcome = _outcome(battle)
    turns = battle.turn
    fallbacks = battle_fallbacks(challenger, benchmark, battle_id)
    if decision_log is not None and not stalled:
        for side, seat, other in (("challenger", ours, theirs), ("benchmark", theirs, ours)):
            if seat.log:
                decision_log.write_battle(seat.log, {
                    "battle_id": battle_id, "index": index, "seed": seed, "sim_seed": sim_seed,
                    "player_seeds": player_seeds, "format": battle_format, "side": side, "role": seat.role,
                    "agent": seat.timed.name, "opponent": other.timed.name,
                    "outcome": _outcome(seat.battle), "turns": seat.battle.turn,
                    "fallbacks": {s: dict(fallbacks[f"{s}_fallback_reasons"]) for s in ("challenger", "benchmark")},
                })
    ours_clock = challenger.pop_battle_clock(battle_id)
    theirs_clock = benchmark.pop_battle_clock(battle_id)
    record = battle_record(battle_id, battle_format, challenger, benchmark.name, outcome, turns, ours_clock,
                           fallbacks)
    return BattleResult(
        battle_id=battle_id, record=record, challenger_clock=ours_clock, benchmark_clock=theirs_clock,
        challenger_invalid=ours.invalid_actions, benchmark_invalid=theirs.invalid_actions,
        tera_turn=challenger_tera_turn(battle), switching=challenger_switching(battle),
        failed_moves=challenger_failed_moves(battle), stalled=stalled,
        protocol=["|".join(p) for p in battle._replay_data] if keep_protocol else [],
    )


def _outcome(battle: Any) -> str:
    """The finished battle's result for the side whose ``Battle`` this is."""
    return "win" if battle.won else "loss" if battle.lost else "draw"


# --- worker processes -------------------------------------------------------------------------------

_worker: Dict[str, Any] = {}


def _init_worker(config: Dict[str, Any]) -> None:
    """Starts this worker's two agent processes and its battle host (once per worker)."""
    os.environ.setdefault("LANGFUSE_HOST", "")  # no tracing events from benchmark runs
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    timeout, reset_timeout = config["timeout_seconds"], config["reset_timeout_seconds"]
    _worker.update(
        config=config,
        challenger=AgentProcess(
            config["challenger"], timeout, reset_timeout_seconds=reset_timeout, seed=config["seed"], seat="challenger"),
        benchmark=AgentProcess(
            config["benchmark"], timeout, reset_timeout_seconds=reset_timeout,
            seed=None if config["seed"] is None else config["seed"] + 1, seat="benchmark",
        ),
        host=BattleHost(),
        pool=ThreadPoolExecutor(max_workers=2),
        log=None,
    )
    for side in ("challenger", "benchmark"):
        _worker[side].set_strict_fallbacks(config["strict_fallbacks"])
    if config.get("decision_log"):
        from arena.decision_log import DecisionLog

        _worker["log"] = DecisionLog(config["decision_log"], config["run"], config["log_sides"])


def _play_index(index: int) -> Optional[BattleResult]:
    """Plays battle ``index`` on this worker. A battle the runner can't finish (the Node host fails, or a line
    poke-env can't parse) is logged and returns None, and the worker starts a fresh Node for the next one."""
    w, c = _worker, _worker["config"]
    try:
        return play_battle(
            w["host"], w["challenger"], w["benchmark"], index=index, battle_format=c["battle_format"], seed=c["seed"],
            challenger_team=c["challenger_team"], benchmark_team=c["benchmark_team"],
            battle_timeout_seconds=c["battle_timeout_seconds"], pool=w["pool"],
            decision_log=w["log"], oracle_challenger=c["oracle_challenger"],
        )
    except LookaheadFallbackError:
        raise  # --no-fallback: the run stops, the battle is not dropped
    except Exception:
        logger.exception("battle %d failed in the runner and was dropped", index + 1)
        battle_id = f"battle-{c['battle_format']}-{index + 1}"
        w["challenger"].pop_battle_clock(battle_id)
        w["benchmark"].pop_battle_clock(battle_id)
        w["challenger"].take_fallbacks(), w["benchmark"].take_fallbacks()  # a dropped battle's fallbacks are not the next one's
        w["host"].restart()
        return None


def default_workers() -> int:
    """Half the cores: each worker runs a process per agent and Mewtwo and Arceus also start Node, so a full
    pool crowds the 500 ms clock (see the speed table in results/fast-runner-2026-11-26/)."""
    return max(1, (os.cpu_count() or 2) // 2)


def run_local_tournament(
    challenger: str,
    benchmark: str,
    matches: int = 10,
    battle_format: str = "gen9randombattle",
    workers: int = 1,
    timeout_seconds: float = 0.500,
    reset_timeout_seconds: float = 10.0,
    battle_timeout_seconds: float = 600.0,
    seed: Optional[int] = None,
    challenger_team: Optional[str] = None,
    benchmark_team: Optional[str] = None,
    results_jsonl: Optional[str] = None,
    on_result: Optional[Callable[[BattleResult], None]] = None,
    decision_log: Optional[str] = None,
    log_sides: Sequence[str] = ("challenger",),
    strict_fallbacks: bool = False,
    first_battle: int = 1,
    run_id: Optional[str] = None,
    oracle_challenger: bool = False,
) -> ArenaStatistics:
    """Plays ``matches`` battles between two agents (a keyword or path, as ``load_agent_from_path`` takes)
    on ``workers`` processes, each with a process per agent, and returns the same statistics
    ``run_showdown_tournament`` does.

    ``results_jsonl`` gets one line per battle as each finishes, so the order is completion order.
    A battle that outlives ``battle_timeout_seconds``, or fails inside the runner, is counted in
    ``stalled_battles`` and left out, as the server path does; the series goes on. Fixed-team formats need a team for each side (Showdown export text).
    ``decision_log`` is a directory for the decision log of ``log_sides`` (``arena/decision_log.py``); None, the
    default, logs nothing. With ``strict_fallbacks``, a lookahead agent's fall back to the fast sim raises
    ``LookaheadFallbackError`` in the worker and stops the run. ``first_battle`` numbers the first battle (1 by
    default); a battle's number fixes its sides and, with ``seed``, its seeds, so a run from ``first_battle`` N plays
    the same battles as numbers N onwards of a run from 1. ``run_id`` names the decision log's run (default: a new
    ``decision_log.new_run_id``). ``oracle_challenger``: see ``play_battle``."""
    if is_fixed_team_format(battle_format) and not (challenger_team and benchmark_team):
        raise ValueError(f"{battle_format} needs a team for both sides (Showdown export format)")
    if not available():
        raise HostError(f"needs node and a built Showdown in {SHOWDOWN_DIR} (scripts/setup_showdown.sh)")
    config = dict(
        challenger=challenger, benchmark=benchmark, battle_format=battle_format, seed=seed,
        timeout_seconds=timeout_seconds, reset_timeout_seconds=reset_timeout_seconds,
        battle_timeout_seconds=battle_timeout_seconds, challenger_team=challenger_team, benchmark_team=benchmark_team,
        decision_log=decision_log, log_sides=tuple(log_sides), run=None,
        strict_fallbacks=strict_fallbacks, oracle_challenger=oracle_challenger,
    )
    if decision_log:
        from arena.decision_log import new_run_id

        config["run"] = run_id or new_run_id()
    names = (load_agent_from_path(challenger).name, load_agent_from_path(benchmark).name)
    writer = ResultsWriter(results_jsonl)
    results: List[BattleResult] = []
    stalled = 0
    workers = max(1, min(workers, matches))
    executor = ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
        initializer=_init_worker, initargs=(config,),
    )
    try:
        futures = [executor.submit(_play_index, i) for i in range(first_battle - 1, first_battle - 1 + matches)]
        for future in as_completed(futures):
            result = future.result()
            if result is None or result.stalled:
                stalled += 1
                if result is not None:
                    logger.error("%s exceeded %.0fs and was dropped", result.battle_id, battle_timeout_seconds)
                continue
            results.append(result)
            writer.write(result.record)
            if on_result is not None:
                on_result(result)
    except BaseException:
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    executor.shutdown()
    return summarize(names, results, stalled)


def summarize(names: Tuple[str, str], results: List[BattleResult], stalled: int = 0) -> ArenaStatistics:
    """The ``ArenaStatistics`` for a set of finished battles (as ``run_showdown_tournament`` reports them)."""
    wins = sum(1 for r in results if r.record["outcome"] == "win")
    losses = sum(1 for r in results if r.record["outcome"] == "loss")
    decisions = sum(r.challenger_clock["decisions"] for r in results)
    latency = sum(r.challenger_clock["latency_total_ms"] for r in results)
    stats = ArenaStatistics(
        challenger_name=names[0],
        benchmark_name=names[1],
        total_matches=len(results),
        challenger_wins=wins,
        benchmark_wins=losses,
        draws=len(results) - wins - losses,
        avg_turns=sum(r.record["turns"] for r in results) / max(1, len(results)),
        avg_challenger_latency_ms=latency / decisions if decisions else 0.0,
        challenger_timeouts=sum(r.challenger_clock["timeouts"] for r in results),
        challenger_forfeits=sum(r.challenger_clock["forfeited"] for r in results),
        benchmark_timeouts=sum(r.benchmark_clock["timeouts"] for r in results),
        benchmark_forfeits=sum(r.benchmark_clock["forfeited"] for r in results),
        challenger_invalid_actions=sum(r.challenger_invalid for r in results),
        challenger_errors=sum(r.challenger_clock["errors"] for r in results),
        benchmark_invalid_actions=sum(r.benchmark_invalid for r in results),
        benchmark_errors=sum(r.benchmark_clock["errors"] for r in results),
        stalled_battles=stalled,
        tera_turns=[r.tera_turn for r in results],
        switching=sum((r.switching for r in results), SwitchingStats()),
        failed_moves=sum((r.failed_moves for r in results), FailedMoveStats()),
    )
    return _summarize_records(stats, [r.record for r in results])
