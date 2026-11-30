from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Collection, Optional

from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Base class for all Pokémon Stockfish agents (see AGENTS.md, Core agent interface)."""

    def __init__(self, name: str):
        self.name = name

    def reset(self, battle_id: str) -> None:
        """Called at the start of a new battle to reset internal state or beliefs."""

    @abstractmethod
    def choose_action(self, state: BattleState) -> Action:
        """Return a legal Action within the time budget (500 ms by default)."""


class PokeEnvAgentAdapter:
    """Runs a BaseAgent as a poke-env Player on a Pokémon Showdown server.

    Applies the same policy as the fast sim's ``TimedAgentWrapper``: a hard per-action
    deadline (a miss plays a random legal move), forfeit after
    ``max_consecutive_timeouts`` misses in a row, and ``reset()`` once per battle.
    Agent calls run on a worker thread so a slow agent never blocks the websocket loop.

    ``extra_formats`` are further formats the player accepts challenges in, besides its own
    ``battle_format``. ``player.challenge_formats`` maps a challenger's id to the format of its
    queued challenge, and the caller switches the player to that format (``Player.use_format``)
    before accepting.
    """

    def __init__(
        self,
        agent: BaseAgent,
        timeout_seconds: float = 0.500,
        max_consecutive_timeouts: int = 3,
        reset_timeout_seconds: float = 10.0,
        extra_formats: Collection[str] = (),
        **player_kwargs: Any,
    ):
        from arena.runner import TimedAgentWrapper  # arena.runner imports this module

        self.agent = agent
        self.timed = TimedAgentWrapper(
            agent,
            timeout_seconds=timeout_seconds,
            max_consecutive_timeouts=max_consecutive_timeouts,
            reset_timeout_seconds=reset_timeout_seconds,
        )
        self.invalid_action_count = 0
        self._started: set[str] = set()

        from poke_env.player import Player

        class _InternalPlayer(Player):
            def __init__(self, outer: PokeEnvAgentAdapter, **kwargs: Any):
                super().__init__(**kwargs)
                self.outer = outer
                self.base_format = self._format
                self.accepted_formats = {self._format, *extra_formats}
                self.challenge_formats: dict[str, str] = {}

            def use_format(self, battle_format: str, team: Optional[str]) -> None:
                """Plays the next battle in ``battle_format`` (a poke-env player has one format at a time)."""
                self._format = battle_format
                if team is not None:
                    self.update_team(team)

            async def _queue_challenge(self, challenger: str, battle_format: str) -> None:
                from poke_env.player.player import to_id_str  # type: ignore[attr-defined]

                if battle_format in self.accepted_formats:
                    self.challenge_formats[to_id_str(challenger)] = battle_format
                    await self._challenge_queue.put(challenger)

            async def _handle_challenge_request(self, split_message: list[str]) -> None:
                challenger = split_message[2].strip()
                if challenger != self.username and len(split_message) >= 6:
                    await self._queue_challenge(challenger, split_message[5])

            async def _update_challenges(self, split_message: list[str]) -> None:
                import json

                for challenger, battle_format in json.loads(split_message[2]).get("challengesFrom", {}).items():
                    await self._queue_challenge(challenger, battle_format)

            async def choose_move(self, battle: Any) -> Any:
                return await self.outer.handle_choose_move(battle)

        self.player = _InternalPlayer(self, **player_kwargs)

    @property
    def timeout_count(self) -> int:
        return self.timed.timeout_count

    @property
    def forfeit_count(self) -> int:
        return self.timed.forfeit_count

    @property
    def turn_latencies_ms(self) -> list[float]:
        return self.timed.latencies_ms

    @property
    def error_count(self) -> int:
        return self.timed.error_count

    async def handle_choose_move(self, battle: Any) -> Any:
        import asyncio

        from arena.sim import AgentForfeit
        from poke_env.player import ForfeitBattleOrder

        try:
            if battle.battle_tag not in self._started:
                self._started.add(battle.battle_tag)
                await asyncio.to_thread(self.timed.reset, battle.battle_tag)
            state = BattleState.from_poke_env(battle)
            action = await asyncio.to_thread(self.timed.choose_action, state)
        except AgentForfeit:
            return ForfeitBattleOrder()

        order, invalid = self.resolve_order(self.timed, action, state, battle)
        if invalid:
            self.invalid_action_count += 1
            logger.warning(
                "Agent %s chose %r in %s, turn %d, which is not legal here; playing a random move.",
                self.agent.name, action, battle.battle_tag, battle.turn,
            )
        return order

    @staticmethod
    def resolve_order(timed: Any, action: Action, state: BattleState, battle: Any) -> tuple[Any, bool]:
        """The poke-env order for ``action``, and whether it was illegal. An illegal action is replaced
        by a random legal one (``timed``'s RNG) and counted as a random move; with no legal action
        left the order is Showdown's default."""
        from poke_env.player import Player

        order = PokeEnvAgentAdapter.action_to_order(action, battle)
        if order is not None:
            return order, False
        timed.note_random_move(battle.battle_tag)
        legal = state.get_legal_actions()
        order = PokeEnvAgentAdapter.action_to_order(timed.rng.choice(legal), battle) if legal else None
        return (order if order is not None else Player.choose_default_move()), True

    @staticmethod
    def action_to_order(action: Action, battle: Any) -> Any:
        """Maps an Action to a poke-env order, or None if it isn't legal in this request."""
        from poke_env.player import Player

        if action.is_move:
            for move in battle.available_moves:
                if move.id == action.choice:
                    tera = action.terastallize and bool(getattr(battle, "can_tera", False))
                    return Player.create_order(move, terastallize=tera)
        elif action.is_switch:
            for mon in battle.available_switches:
                if mon.species == action.choice:
                    return Player.create_order(mon)
        return None
