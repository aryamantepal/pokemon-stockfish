"""Depth-limited minimax with the LLM at the nodes.

World model: ``ShowdownSimEngine`` (``pkmn_engine/showdown_sim.py``), same ``step`` contract as
``DeterministicEngine``. ``agents/v1_search/agent.py`` has helpers worth borrowing:
``_opponent_view`` (flip perspective), ``_replies`` (opponent actions incl. unrevealed moves),
``evaluate_state`` and ``_turns_to_ko``.
"""

from __future__ import annotations

from typing import List

from agents.pokechamp import prompts
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


def candidate_actions(llm: LLMClient, state: BattleState) -> List[Action]:
    """Role 1: the LLM's shortlist of our actions, plus tool picks (best one-step move, best switch)."""
    raise NotImplementedError


def opponent_actions(llm: LLMClient, state: BattleState) -> List[Action]:
    """Role 2: the opponent's likely replies, from its point of view."""
    raise NotImplementedError


def evaluate_leaf(llm: LLMClient, state: BattleState) -> float:
    """Role 3: the LLM's score for a position, from our side (higher is better)."""
    raise NotImplementedError


def search(llm: LLMClient, engine, state: BattleState, opp_state: BattleState, depth: int) -> float:
    """Value of ``state`` with ``depth`` turns left: max over our candidates of min over their replies."""
    raise NotImplementedError


def minimax(llm: LLMClient, state: BattleState, depth: int) -> Action:
    """The root: the candidate action with the best minimax value."""
    raise NotImplementedError
