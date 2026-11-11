"""Trainer battles: a hosted bot plays a famous trainer's team against a player's own six.

Each lineup in ``pkmn_engine/data/bosses/`` has three Showdown formats, one per level rule, defined
in ``deploy/showdown-custom-formats.ts``:

- ``gen9trainercynthiaplatinum``: the lineup's canonical levels,
- ``gen9trainercynthiaplatinumlv50`` and ``...lv100``: every Pokémon set to that level.

The format id is ``gen9trainer`` + ``to_id(boss id)`` + the level rule. A hosted bot accepts the
challenge in any of them and sends that trainer's team; the bot that accepts is the difficulty.
``arena.serve`` does the accepting. The format's ``Adjust Level`` rule sets the levels of both sides;
the team sent already carries the level too.
"""

from __future__ import annotations

from typing import Dict, NamedTuple, Optional

from arena.bots import to_id
from pkmn_engine.bosses import list_bosses, showdown_team

FORMAT_PREFIX = "gen9trainer"

# Level rule -> format id suffix. None keeps the lineup's canonical levels.
LEVEL_RULES: Dict[Optional[int], str] = {None: "", 50: "lv50", 100: "lv100"}


class TrainerFormat(NamedTuple):
    boss_id: str
    level: Optional[int]


def trainer_format(boss_id: str, level: Optional[int] = None) -> str:
    """The Showdown format id for one lineup under one level rule."""
    return FORMAT_PREFIX + to_id(boss_id) + LEVEL_RULES[level]


def trainer_formats() -> Dict[str, TrainerFormat]:
    """Every trainer format id, with the lineup and level rule it stands for."""
    return {
        trainer_format(boss_id, level): TrainerFormat(boss_id, level)
        for boss_id in list_bosses()
        for level in LEVEL_RULES
    }


def is_trainer_format(battle_format: str) -> bool:
    return battle_format.startswith(FORMAT_PREFIX)


def trainer_team(battle_format: str) -> str:
    """The Showdown team export a bot sends when it accepts a challenge in ``battle_format``."""
    try:
        boss_id, level = trainer_formats()[battle_format]
    except KeyError:
        raise ValueError(f"{battle_format!r} is not a trainer format") from None
    return showdown_team(boss_id, level)
