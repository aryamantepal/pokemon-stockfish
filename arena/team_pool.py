"""Pools of teams for the fixed-team formats a hosted bot serves (``gen9ou``).

``arena/teams/<format>/*.txt`` holds Showdown exports, one team per file. A bot that serves a
fixed-team format sends one team from its pool for each battle, chosen at random, so a result line
can name the team it played (``team``, the file's stem). Every hosted bot uses the same pool: the
strength ladder then comes from the agent and not from its team. ``tests/test_team_pool.py`` runs
each file through Showdown's validator.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Dict, Optional, Tuple

TEAMS_DIR = Path(__file__).resolve().parent / "teams"


def load_team_pool(path: Path | str) -> Dict[str, str]:
    """Team name (file stem) -> Showdown export, for every ``*.txt`` in a directory, sorted by name."""
    directory = Path(path)
    if not directory.is_dir():
        raise ValueError(f"no team directory at {directory}")
    pool = {file.stem: file.read_text(encoding="utf-8") for file in sorted(directory.glob("*.txt"))}
    if not pool:
        raise ValueError(f"no team files (*.txt) in {directory}")
    return pool


def default_pool(battle_format: str) -> Optional[Dict[str, str]]:
    """The pool a hosted bot plays in ``battle_format``, or None when the format has none."""
    directory = TEAMS_DIR / battle_format
    return load_team_pool(directory) if directory.is_dir() else None


def pick_team(pool: Dict[str, str], rng: Optional[random.Random] = None) -> Tuple[str, str]:
    """One (name, team) from the pool, uniformly."""
    name = (rng or random).choice(sorted(pool))
    return name, pool[name]
