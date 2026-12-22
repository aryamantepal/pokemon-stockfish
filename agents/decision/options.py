"""A decision's legal actions as options for a decision model: a unique key each, and optionally facts we compute.

The numbers come from ``agents/porimon/tools.py`` and ``pkmn_engine/damage_calc.py``, the calculator behind the report
in Porimon's prompt. Damage is a percentage of max HP over the 0.85 to 1.00 roll, without crits.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Dict, List, Optional

from agents.porimon.agent import action_label
from agents.porimon.tools import attack_moves, damage_percent, hits_to_ko, speed_line, _hits
from pkmn_engine.action import Action
from pkmn_engine.damage_calc import AVG_ROLL, calculate_damage
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import BattleState, MoveInfo, PokemonState


def option_keys(state: BattleState, legal: List[Action]) -> Dict[str, Action]:
    """A key for each different action, named as Porimon's list names it. Two actions with the same name get their id
    added. Equal actions (two Pokémon of one species) are one option: the engine can't play them apart."""
    unique = list(dict.fromkeys(legal))
    labels = Counter(action_label(state, a) for a in unique)
    keys: Dict[str, Action] = {}
    for action in unique:
        key = action_label(state, action)
        if labels[key] > 1:
            key += f" [{action.choice}]"
        if key in keys:
            raise ValueError(f"two actions share the option key {key!r}")
        keys[key] = action
    return keys


def ko_chance(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> float:
    """The chance one use of ``move`` KOs ``defender`` from its current HP: Showdown's 16 rolls, times accuracy."""
    top = calculate_damage(attacker, defender, move, weather) / AVG_ROLL
    if top <= 0:
        return 0.0
    return sum(top * roll / 100 >= defender.current_hp for roll in range(85, 101)) / 16 * move.accuracy


def _attack(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> str:
    low, high = damage_percent(attacker, defender, move, weather)
    effect = f"{get_type_multiplier(move.type.lower(), defender.effective_types):g}x effective"
    if high <= 0:
        return f"no damage to {defender.species} ({effect})"
    return (f"{low:.0f}-{high:.0f}% of {defender.species}'s max HP ({effect}), it has {defender.hp_fraction:.0%} left, "
            f"{ko_chance(attacker, defender, move, weather):.0%} chance to KO now, "
            f"KO in {_hits(hits_to_ko(attacker, defender, move, weather))} hits")


def _best_hit(label: str, attacker: PokemonState, defender: PokemonState, weather: Optional[str], guess: bool) -> str:
    moves = [m for m in attack_moves(attacker, guess) if m.category != "status"]
    if not moves:
        return f"{label}: no damaging move known"
    best = max(moves, key=lambda m: calculate_damage(attacker, defender, m, weather) * m.accuracy)
    stand_in = " (unrevealed, a guess)" if best.id.startswith("guess") else ""
    return f"{label}: {best.name}{stand_in}, {_attack(attacker, defender, best, weather)}"


def describe(state: BattleState, action: Action) -> str:
    """What the calculator says about one action against the opponent's active Pokémon."""
    opp, weather = state.opponent_active, state.field.weather
    if action.is_switch:
        mon = next((m for m in state.team if m.species.lower() == action.choice and not m.is_fainted), None)
        if mon is None:
            return ""
        facts = [f"{mon.hp_fraction:.0%} HP"]
        if opp is not None and not opp.is_fainted:
            facts += [_best_hit("its best attack", mon, opp, weather, guess=False),
                      _best_hit("their best attack on it", opp, mon, weather, guess=True), speed_line(mon, opp)]
        return "; ".join(facts)
    me = state.active_pokemon
    move = next((m for m in me.moves if m.id == action.choice), None) if me is not None else None
    if me is None or move is None:
        return ""
    if action.terastallize:
        me = replace(me, terastallized=True)
    facts = [f"become {me.tera_type or 'an unknown'} type first"] if action.terastallize else []
    if move.category == "status":
        facts.append("status move, no direct damage")
    elif opp is not None and not opp.is_fainted:
        facts.append(_attack(me, opp, move, weather))
    if move.accuracy < 1:
        facts.append(f"{move.accuracy:.0%} accurate")
    if move.priority:
        facts.append(f"priority {move.priority:+d}")
    if opp is not None and not opp.is_fainted:
        facts += [_best_hit("their best attack on you", opp, me, weather, guess=True), speed_line(me, opp)]
    return "; ".join(facts)
