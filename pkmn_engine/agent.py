from __future__ import annotations

import logging
import random
import time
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
    """Adapts a BaseAgent to run within poke-env's Player interface.

    Enforces the strict 500ms turn execution limit, tracking timeouts and defaulting
    to random legal moves on violation as specified in AGENTS.md.
    """

    def __init__(
        self,
        agent: BaseAgent,
        timeout_seconds: float = 0.500,
        **player_kwargs: Any,
    ):
        self.agent = agent
        self.timeout_seconds = timeout_seconds
        self.timeout_count = 0
        self.turn_latencies_ms: list[float] = []

        try:
            from poke_env.player import Player

            class _InternalPlayer(Player):
                def __init__(self, outer: PokeEnvAgentAdapter, **kwargs: Any):
                    super().__init__(**kwargs)
                    self.outer = outer

                def choose_move(self, battle: Any) -> Any:
                    return self.outer.handle_choose_move(self, battle)

            self.player = _InternalPlayer(self, **player_kwargs)
        except ImportError:
            self.player = None

    def handle_choose_move(self, player_instance: Any, battle: Any) -> Any:
        state = BattleState.from_poke_env(battle)

        # High-resolution timing
        start_time = time.perf_counter()
        action: Optional[Action] = None
        timed_out = False

        try:
            action = self.agent.choose_action(state)
        except Exception as e:
            logger.error("Agent %s raised an exception: %s", self.agent.name, e, exc_info=True)

        elapsed = time.perf_counter() - start_time
        latency_ms = elapsed * 1000.0
        self.turn_latencies_ms.append(latency_ms)

        if elapsed > self.timeout_seconds:
            self.timeout_count += 1
            timed_out = True
            logger.warning(
                "Agent %s exceeded timeout budget (%.1fms > %.1fms). Turn defaulted to random move.",
                self.agent.name,
                latency_ms,
                self.timeout_seconds * 1000.0,
            )

        if timed_out or action is None:
            return player_instance.choose_random_move(battle)

        # Map Action to poke-env Order
        if action.is_move:
            for move in battle.available_moves:
                clean_id = move.id.lower().replace(" ", "")
                if clean_id == action.choice:
                    can_tera = getattr(battle, "can_tera", False)
                    tera = action.terastallize and can_tera
                    return player_instance.create_order(move, terastallize=tera)

            # If specified move is not in available moves, fallback
            if battle.available_moves:
                return player_instance.create_order(battle.available_moves[0])

        elif action.is_switch:
            for mon in battle.available_switches:
                clean_species = mon.species.lower().replace(" ", "")
                if clean_species == action.choice:
                    return player_instance.create_order(mon)

            # If specified switch is not valid, fallback to first available
            if battle.available_switches:
                return player_instance.create_order(battle.available_switches[0])

        # If nothing matched, choose random legal move
        return player_instance.choose_random_move(battle)
