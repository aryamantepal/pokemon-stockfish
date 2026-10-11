from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class ActionType(str, Enum):
    MOVE = "move"
    SWITCH = "switch"


@dataclass(frozen=True)
class Action:
    """Represents a player decision: either executing a move or switching Pokémon.

    Conforms to the Pokémon Stockfish Agent specification in AGENTS.md.
    """

    type: ActionType
    choice: str  # Move name (e.g. 'earthquake') or target Pokémon identifier/slot (e.g. 'pikachu' or '1')
    terastallize: bool = False

    @classmethod
    def create_move(cls, move_name: str, terastallize: bool = False) -> Action:
        """Create a move action."""
        clean_name = move_name.strip().lower().replace(" ", "")
        return cls(type=ActionType.MOVE, choice=clean_name, terastallize=terastallize)

    @classmethod
    def create_switch(cls, pokemon_identifier: str | int) -> Action:
        """Create a switch action."""
        return cls(type=ActionType.SWITCH, choice=str(pokemon_identifier).strip().lower(), terastallize=False)

    @property
    def is_move(self) -> bool:
        return self.type == ActionType.MOVE

    @property
    def is_switch(self) -> bool:
        return self.type == ActionType.SWITCH

    def __repr__(self) -> str:
        tera_flag = " [Tera]" if self.terastallize else ""
        return f"Action({self.type.value.upper()}: {self.choice}{tera_flag})"
