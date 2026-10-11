"""RandomBot: Lower-bound baseline agent making random legal moves."""

import random
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState


class RandomBot(BaseAgent):
    def __init__(self, name: str = "RandomBot"):
        super().__init__(name=name)

    def choose_action(self, state: BattleState) -> Action:
        legal_actions = state.get_legal_actions()
        if not legal_actions:
            return Action.create_move("struggle")
        return random.choice(legal_actions)
