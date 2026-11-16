"""Turning battle states into prompts and LLM replies back into actions."""

from __future__ import annotations

import re
from typing import List

from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

SYSTEM = """You are a competitive Pokémon battler."""  # TODO


def describe(state: BattleState) -> str:
    """The battle as text: actives, HP, status, boosts, field, revealed opponent team, damage/KO hints."""
    raise NotImplementedError


def propose_prompt(state: BattleState) -> List[dict]:
    """Messages asking for our candidate actions."""
    raise NotImplementedError


def predict_prompt(state: BattleState) -> List[dict]:
    """Messages asking for the opponent's likely actions (``state`` is from their side)."""
    raise NotImplementedError


def evaluate_prompt(state: BattleState) -> List[dict]:
    """Messages asking for a position score."""
    raise NotImplementedError


def parse_actions(text: str, state: BattleState) -> List[Action]:
    """Legal actions named in the reply, in order. Drop anything not in ``state.get_legal_actions()``."""
    actions = state.get_legal_actions()
    raise NotImplementedError


def parse_score(text: str) -> float:
    # parse score
    match = re.search(r'-?\d*\.?\d+', text)
    if match is None:
        return 0.5
    match = float(match.group())
    # return clamped
    return min(max(match, 0.0), 1.0)