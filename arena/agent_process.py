"""An agent and its clock in a process of their own, for the local runner (``arena/local.py``).

The local runner plays both agents of a battle at the same time. On two threads of one Python process they share the
GIL, so one agent's Python work stretches the other's decisions, and the other's clock counts that time. In #198's
step 3, Mewtwo fell back to the fast sim far more often against an Arceus whose leaf score is pure Python than
against plain Arceus on the same seeds. ``AgentProcess`` runs the agent inside a ``TimedAgentWrapper`` in a child
process, so each clock counts only its own agent's work. It answers the calls the local runner makes of a
``TimedAgentWrapper``.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import random
from multiprocessing.connection import Connection
from typing import Any, Dict, Optional, Tuple

from arena.runner import TimedAgentWrapper, load_agent_from_path
from arena.sim import AgentForfeit
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

Reply = Tuple[str, Any, Dict[str, Dict[str, Any]]]  # (status, value, the wrapper's battle_clocks)


class AgentProcessError(RuntimeError):
    """The agent's process died during a call. The next call starts a fresh one."""


class AgentProcess(BaseAgent):
    """A ``TimedAgentWrapper`` around the agent ``agent`` (a keyword or path, as ``load_agent_from_path`` takes),
    running in a child process. Calls block until the child answers; the clock runs in the child.

    ``battle_clocks`` mirrors the child's after every call. ``rng`` picks team order and replaces illegal actions here,
    seeded like the child's, which picks the random moves of missed deadlines. A child that dies is replaced at the next
    call, with a fresh agent. ``close`` stops it; it is a daemon, so it also stops when this process exits.

    ``last_search`` is the child agent's ``last_search`` (``agents/arceus_traced``) as it stood when the child answered
    ``choose_action``, sent back with the move, so ``arena.local`` reads it at the same point as for an agent in this
    process. It is None for an agent that keeps none."""

    def __init__(
        self, agent: str, timeout_seconds: float = 0.500, reset_timeout_seconds: float = 10.0,
        seed: Optional[int] = None, seat: str = "agent",
    ):
        super().__init__(name=agent)  # the agent's own name once the child has loaded it
        self._config = dict(agent=agent, timeout_seconds=timeout_seconds,
                            reset_timeout_seconds=reset_timeout_seconds, seed=seed, seat=seat)
        self.seat = seat
        self.rng = random.Random(seed)
        self.battle_clocks: Dict[str, Dict[str, Any]] = {}
        self.last_search: Optional[Dict[str, Any]] = None
        self._start()

    def _start(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._conn, child = context.Pipe()
        self._proc = context.Process(target=_serve, args=(child, self._config), name=f"agent-{self.seat}", daemon=True)
        self._proc.start()
        child.close()
        self.name = self._receive()
        if self.strict_fallbacks:
            self._call("set_strict_fallbacks", True)

    @property
    def pid(self) -> Optional[int]:
        return self._proc.pid

    def _receive(self) -> Any:
        try:
            status, value, clocks = self._conn.recv()
        except (EOFError, OSError) as e:
            raise AgentProcessError(f"the {self.seat} agent's process died (exit code {self._proc.exitcode})") from e
        self.battle_clocks = clocks
        if status == "forfeit":
            raise AgentForfeit(self, value)
        if status == "error":
            raise value
        return value

    def _call(self, op: str, *args: Any) -> Any:
        if not self._proc.is_alive():
            logger.warning("the %s agent's process had exited (code %s); starting a new one", self.seat,
                           self._proc.exitcode)
            self._start()
        try:
            self._conn.send((op, args))
        except OSError as e:
            raise AgentProcessError(f"the {self.seat} agent's process died: {e!r}") from e
        return self._receive()

    def reset(self, battle_id: str) -> None:
        self._call("reset", battle_id)

    def choose_action(self, state: BattleState) -> Action:
        self.last_search = None  # a call that raises leaves no search from an earlier decision
        action: Action
        action, self.last_search = self._call("choose_action", state)
        return action

    def note_random_move(self, battle_id: str) -> None:
        self._call("note_random_move", battle_id)

    def pop_battle_clock(self, battle_id: str) -> Dict[str, Any]:
        clock: Dict[str, Any] = self._call("pop_battle_clock", battle_id)
        return clock

    def set_strict_fallbacks(self, strict: bool) -> None:
        self.strict_fallbacks = strict
        self._call("set_strict_fallbacks", strict)

    def check_strict(self, battle_id: str) -> None:
        self._call("check_strict", battle_id)

    def take_fallbacks(self) -> Dict[str, int]:
        fallbacks: Dict[str, int] = self._call("take_fallbacks")
        return fallbacks

    def end_battle(self, battle_id: str, outcome: str) -> Dict[str, Any]:
        fields: Dict[str, Any] = self._call("end_battle", battle_id, outcome)
        return fields

    def close(self) -> None:
        if self._proc.is_alive():
            try:
                self._conn.send(("close", ()))
            except OSError:
                pass
            self._proc.join(timeout=5)
        if self._proc.is_alive():
            self._proc.kill()
            self._proc.join()
        self._conn.close()


OPS = ("reset", "choose_action", "note_random_move", "pop_battle_clock", "set_strict_fallbacks", "check_strict",
       "take_fallbacks", "end_battle")


def _send(conn: Connection, reply: Reply) -> None:
    try:
        conn.send(reply)
    except Exception:  # an exception that won't pickle goes back as its repr
        if reply[0] != "error":
            raise
        conn.send(("error", RuntimeError(repr(reply[1])), reply[2]))


def _serve(conn: Connection, config: Dict[str, Any]) -> None:
    """The child: builds the clocked agent, then answers calls until ``close`` or until the parent goes away."""
    os.environ.setdefault("LANGFUSE_HOST", "")  # no tracing events from benchmark runs
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        timed = TimedAgentWrapper(
            load_agent_from_path(config["agent"]), config["timeout_seconds"],
            reset_timeout_seconds=config["reset_timeout_seconds"], seed=config["seed"], seat=config["seat"],
        )
    except Exception as e:
        _send(conn, ("error", e, {}))
        return
    _send(conn, ("ok", timed.name, timed.battle_clocks))
    while True:
        try:
            op, args = conn.recv()
        except (EOFError, OSError):
            return
        if op == "close":
            return
        reply: Reply
        try:
            if op not in OPS:
                raise ValueError(f"unknown call {op!r}")
            value = getattr(timed, op)(*args)
            if op == "choose_action":  # the agent's search goes back with the move (see AgentProcess.last_search)
                value = (value, getattr(timed.agent, "last_search", None))
            reply = ("ok", value, timed.battle_clocks)
        except AgentForfeit as e:
            reply = ("forfeit", str(e).removeprefix(f"{timed.name} forfeited: "), timed.battle_clocks)
        except Exception as e:
            reply = ("error", e, timed.battle_clocks)
        _send(conn, reply)
