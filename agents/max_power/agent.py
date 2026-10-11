"""MaxPowerBot: Baseline agent that greedily selects the highest base power move."""

from __future__ import annotations

from typing import Optional

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState


class MaxPowerBot(BaseAgent):
    """Simple baseline agent selecting moves with the highest base power."""

    def __init__(self, name: str = "MaxPowerBot"):
        super().__init__(name=name)

    def choose_action(self, state: BattleState) -> Action:
        legal_actions = state.get_legal_actions()
        if not legal_actions:
            return Action.create_move("struggle")

        # Handle forced switch
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            switch_actions = [a for a in legal_actions if a.is_switch]
            return switch_actions[0] if switch_actions else legal_actions[0]

        active = state.active_pokemon
        move_actions = [a for a in legal_actions if a.is_move]

        if not move_actions:
            return legal_actions[0]

        best_action: Optional[Action] = None
        best_power = -1
        best_accuracy = -1.0

        for action in move_actions:
            move_info = next((m for m in active.moves if m.id == action.choice), None)
            power = move_info.base_power if move_info else 0
            accuracy = move_info.accuracy if move_info else 1.0

            if power > best_power or (power == best_power and accuracy > best_accuracy):
                best_power = power
                best_accuracy = accuracy
                best_action = action

        return best_action if best_action else move_actions[0]
