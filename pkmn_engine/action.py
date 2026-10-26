from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ActionType(str, Enum):
    MOVE = "move"
    SWITCH = "switch"


@dataclass(frozen=True)
class Action:
    """A player decision: a move or a switch."""

    type: ActionType
    choice: str  # Move name (e.g. 'earthquake') or target Pokémon identifier/slot (e.g. 'pikachu' or '1')
    terastallize: bool = False

    @classmethod
    def create_move(cls, move_name: str, terastallize: bool = False) -> Action:
        clean_name = move_name.strip().lower().replace(" ", "")
        return cls(type=ActionType.MOVE, choice=clean_name, terastallize=terastallize)

    @classmethod
    def create_switch(cls, pokemon_identifier: str | int) -> Action:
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
