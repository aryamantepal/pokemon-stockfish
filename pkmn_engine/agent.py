from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Optional

from pkmn_engine.action import Action, ActionType
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    """Abstract base class for all Pokémon Stockfish agents.

    Conforms to AGENTS.md Core Agent Interface.
    """

    def __init__(self, name: str):
        self.name = name

    def reset(self, battle_id: str) -> None:
        """Called at the start of a new battle to reset internal state or beliefs."""
        pass

    @abstractmethod
    def choose_action(self, state: BattleState) -> Action:
        """Evaluate the game state and return an Action within the allotted time (default: 500ms)."""
        pass


# Backward compatibility alias for README quickstart
Agent = BaseAgent


class PokeEnvAgentAdapter:
    """Runs a BaseAgent as a poke-env Player on a Pokémon Showdown server.

    Applies the same policy as the fast sim's ``TimedAgentWrapper``: a hard per-action
    deadline (a miss plays a random legal move), forfeit after
    ``max_consecutive_timeouts`` misses in a row, and ``reset()`` once per battle.
    Agent calls run on a worker thread so a slow agent never blocks the websocket loop.
    """

    def __init__(
        self,
        agent: BaseAgent,
        timeout_seconds: float = 0.500,
        max_consecutive_timeouts: int = 3,
        reset_timeout_seconds: float = 10.0,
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
        self._forfeited: set[str] = set()
        self._started: set[str] = set()

        try:
            from poke_env.player import Player
        except ImportError:
            self.player = None
            return

        class _InternalPlayer(Player):
            def __init__(self, outer: PokeEnvAgentAdapter, **kwargs: Any):
                super().__init__(**kwargs)
                self.outer = outer

            async def choose_move(self, battle: Any) -> Any:
                return await self.outer.handle_choose_move(battle)

        self.player = _InternalPlayer(self, **player_kwargs)

    @property
    def timeout_seconds(self) -> float:
        return self.timed.timeout_seconds

    @property
    def timeout_count(self) -> int:
        return self.timed.timeout_count

    @property
    def forfeit_count(self) -> int:
        return self.timed.forfeit_count

    @property
    def turn_latencies_ms(self) -> list[float]:
        return self.timed.latencies_ms

    def forfeited(self, battle_tag: str) -> bool:
        return battle_tag in self._forfeited

    async def handle_choose_move(self, battle: Any) -> Any:
        import asyncio

        from arena.sim import AgentForfeit
        from poke_env.player import ForfeitBattleOrder, Player

        try:
            if battle.battle_tag not in self._started:
                self._started.add(battle.battle_tag)
                await asyncio.to_thread(self.timed.reset, battle.battle_tag)
            state = BattleState.from_poke_env(battle)
            action = await asyncio.to_thread(self.timed.choose_action, state)
        except AgentForfeit:
            self._forfeited.add(battle.battle_tag)
            return ForfeitBattleOrder()

        order = self.action_to_order(action, battle)
        if order is None:
            self.invalid_action_count += 1
            logger.warning("Agent %s chose %r, which is not legal here; playing a random move.", self.agent.name, action)
            legal = state.get_legal_actions()
            order = self.action_to_order(self.timed.rng.choice(legal), battle) if legal else None
        return order if order is not None else Player.choose_default_move()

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
