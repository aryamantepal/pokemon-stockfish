"""The damage calculator and turns-to-KO as text for a Porimon prompt, or as a tool the model calls.

Everything here reads the ``BattleState`` and the shared formulas in ``pkmn_engine/damage_calc.py``; nothing is
random. Damage is a percentage of the defender's max HP over the 0.85 to 1.00 roll, without crits, and a move's
accuracy only enters the hits-to-KO figure.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from agents.v1_search.agent import _guessed_moves
from pkmn_engine.damage_calc import AVG_ROLL, MIN_ROLL, calculate_damage, effective_speed
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

MAX_TOOL_CALLS = 4


def _id(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def damage_percent(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> Tuple[float, float]:
    """The lowest and highest roll of one hit of ``move``, as a percentage of ``defender``'s max HP."""
    average = calculate_damage(attacker, defender, move, weather)
    if average <= 0 or defender.max_hp <= 0:
        return 0.0, 0.0
    scale = 100.0 / defender.max_hp
    return average * MIN_ROLL / AVG_ROLL * scale, average / AVG_ROLL * scale


def hits_to_ko(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> float:
    """Hits of ``move`` (average roll, accuracy included) to KO ``defender`` from its current HP; inf when it never does."""
    expected = calculate_damage(attacker, defender, move, weather) * move.accuracy
    return math.ceil(defender.current_hp / expected) if expected > 0 else math.inf


def _hits(value: float) -> str:
    return "never" if math.isinf(value) else str(int(value))


def _move_line(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> str:
    name = move.id if move.id.startswith("guess") else move.name
    lo, hi = damage_percent(attacker, defender, move, weather)
    if hi <= 0:
        return f"{name}: no damage"
    acc = f", {move.accuracy:.0%} accurate" if move.accuracy < 1 else ""
    return f"{name}: {lo:.0f}-{hi:.0f}% per hit{acc}, KO in {_hits(hits_to_ko(attacker, defender, move, weather))}"


def attack_moves(attacker: PokemonState, guess: bool) -> List[MoveInfo]:
    """Its known moves, plus stand-in STAB attacks for the unrevealed ones when ``guess`` (the opponent's side)."""
    return [*attacker.moves, *(_guessed_moves(attacker) if guess else [])]


def matchup_line(label: str, attacker: PokemonState, defender: PokemonState, weather: Optional[str], guess: bool) -> str:
    moves = [m for m in attack_moves(attacker, guess) if m.category != "status"]
    body = "; ".join(_move_line(attacker, defender, m, weather) for m in moves) or "no damaging move known"
    return f"{label} ({attacker.species} -> {defender.species}, {defender.current_hp}/{defender.max_hp} HP): {body}"


def speed_line(me: PokemonState, opp: PokemonState) -> str:
    mine, theirs = effective_speed(me), effective_speed(opp)
    return "Speed: " + ("you move first" if mine > theirs else "they move first" if theirs > mine else "speed tie") + f" ({mine:.0f} vs {theirs:.0f})"


def precomputed_report(state: BattleState) -> List[str]:
    """The calculator's view, in the prompt up front: both actives' moves both ways, who is faster, and for each
    healthy bench Pokémon its own best hit and the opponent's best hit on it."""
    me, opp = state.active_pokemon, state.opponent_active
    if me is None or opp is None or opp.is_fainted:
        return []
    weather = state.field.weather
    lines: List[str] = []
    if not me.is_fainted:
        lines.append(matchup_line("Your attacks", me, opp, weather, guess=False))
        lines.append(matchup_line("Their attacks (unrevealed moves are STAB stand-ins)", opp, me, weather, guess=True))
        lines.append(speed_line(me, opp))
    for mon in state.team:
        if mon is me or mon.is_fainted:
            continue
        lines.append(matchup_line(f"Bench {mon.species} attacks", mon, opp, weather, guess=False))
        lines.append(matchup_line(f"Their attacks on bench {mon.species}", opp, mon, weather, guess=True))
    return lines


def _find(state: BattleState, species: str) -> Optional[Tuple[PokemonState, bool]]:
    """The Pokémon named ``species`` and whether it is the opponent's."""
    target = _id(species)
    for mon in state.team:
        if _id(mon.species) == target:
            return mon, False
    for mon in state.opponent_revealed_team:
        if _id(mon.species) == target:
            return mon, True
    return None


def run_damage_calc(state: BattleState, call: Dict[str, Any]) -> str:
    """The ``damage_calc`` tool: ``{"tool": "damage_calc", "attacker": "<species>", "defender": "<species>", "move": "<id>"}``.
    ``move`` is optional (every move of the attacker when left out). Returns text, or the reason it can't answer."""
    attacker = _find(state, str(call.get("attacker", "")))
    defender = _find(state, str(call.get("defender", "")))
    if attacker is None or defender is None:
        known = ", ".join(m.species for m in [*state.team, *state.opponent_revealed_team])
        return f"unknown Pokemon. Use one of: {known}"
    att, att_opp = attacker
    dfn, _ = defender
    weather = state.field.weather
    moves = attack_moves(att, guess=att_opp)
    wanted = _id(str(call.get("move", "")))
    if wanted:
        moves = [m for m in moves if _id(m.id) == wanted or _id(m.name) == wanted]
        if not moves:
            return f"{att.species} has no known move {call.get('move')!r}"
    lines = [_move_line(att, dfn, m, weather) for m in moves if m.category != "status"]
    return f"{att.species} -> {dfn.species} ({dfn.current_hp}/{dfn.max_hp} HP): " + ("; ".join(lines) or "no damaging move")
