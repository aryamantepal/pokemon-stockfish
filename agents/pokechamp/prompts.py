"""Turning battle states into prompts and LLM replies back into actions."""

from __future__ import annotations

import math
import re
from typing import List

from pkmn_engine.action import Action
from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

SYSTEM = (
    "You are an expert competitive Pokémon player in Gen 9 Random Battles. "
    "Follow the reply format exactly."
)


GUESS_PREFIX = "guess"  # SearchBot's stand-ins for moves the opponent hasn't shown, e.g. "guessfire"


SAMPLED_NOTE = "not revealed yet, a guess sampled from its random-battle sets"  # MoveInfo.sampled


def _is_guess(move_id: str) -> bool:
    return move_id.startswith(GUESS_PREFIX)


def _describe_move(m: MoveInfo) -> str:
    if _is_guess(m.id):
        return f"{m.id} (an unrevealed {m.type} attack, about {m.base_power} BP)"
    power = f"{m.base_power} BP" if m.base_power else m.category
    extra = f", priority {m.priority:+d}" if m.priority else ""
    if m.sampled:
        extra += f", {SAMPLED_NOTE}"
    return f"{m.name} ({m.type}, {power}{extra})"


def _describe_mon(p: PokemonState) -> str:
    text = f"{p.species} ({'/'.join(p.types)}) {p.current_hp}/{p.max_hp} HP, Spe {p.stats['spe']}"
    if p.terastallized and p.tera_type:
        text += f", Tera {p.tera_type}" + (" (a guess)" if p.tera_sampled else "")
    if p.status:
        text += f", {p.status}"
    boosts = [f"{stat} {n:+d}" for stat, n in p.boosts.items() if n]
    if boosts:
        text += f", boosts {' '.join(boosts)}"
    if p.item:
        text += f", item {p.item}" + (" (a guess)" if p.item_sampled else "")
    if p.ability:
        text += f", ability {p.ability}" + (" (a guess)" if p.ability_sampled else "")
    return text


def _describe_side(label: str, active: PokemonState | None, team: List[PokemonState],
                   conditions: dict, moves_label: str) -> List[str]:
    lines = []
    if active is not None:
        lines.append(f"{label} active: {_describe_mon(active)}")
        if active.moves:
            lines.append(f"  {moves_label}: " + ", ".join(_describe_move(m) for m in active.moves))
    bench = [p for p in team if p is not active and not p.is_fainted]
    if bench:
        lines.append(f"{label} bench: " + "; ".join(_describe_mon(p) for p in bench))
    fainted = [p.species for p in team if p.is_fainted]
    if fainted:
        lines.append(f"{label} fainted: " + ", ".join(fainted))
    if conditions:
        lines.append(f"{label} side: " + ", ".join(f"{k} x{v}" if v > 1 else k for k, v in conditions.items()))
    return lines


def _damage_line(attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather) -> str:
    """One move's expected damage to ``defender`` (accuracy included) and the hits it takes to KO."""
    damage = calculate_damage(attacker, defender, move, weather) * move.accuracy
    name = move.id if _is_guess(move.id) else move.name
    if damage <= 0:
        return f"{name}: no damage"
    turns = math.ceil(defender.current_hp / damage)
    return f"{name}: about {100 * damage / defender.max_hp:.0f}% per hit, {turns} turn{'s' if turns > 1 else ''} to KO"


def damage_hints(state: BattleState) -> List[str]:
    """The damage calculator's view of the two actives, as PokeChamp grounds its LLM: each move's
    expected damage and turns to KO both ways, and who moves first."""
    me, opp = state.active_pokemon, state.opponent_active
    if me is None or opp is None or me.is_fainted or opp.is_fainted:
        return []
    weather = state.field.weather
    lines = [f"Damage calc, your {me.species} vs {opp.species}: "
             + "; ".join(_damage_line(me, opp, m, weather) for m in me.moves)]
    if opp.moves:
        lines.append(f"Damage calc, their {opp.species} vs your {me.species}: "
                     + "; ".join(_damage_line(opp, me, m, weather) for m in opp.moves))
    mine, theirs = effective_speed(me), effective_speed(opp)
    lines.append("Speed: " + ("you move first." if mine > theirs else "they move first." if theirs > mine
                              else "speed tie."))
    return lines


def describe(state: BattleState) -> str:
    """The battle as text: actives, HP, status, boosts, field, revealed opponent team, damage/KO hints."""
    lines = [f"Turn {state.turn_number}"]
    if state.force_switch:
        lines.append("Your active Pokémon fainted: you must switch.")
    lines += _describe_side("Your", state.active_pokemon, state.team,
                            state.field.side_conditions, "Moves")
    lines += _describe_side("Opponent", state.opponent_active, state.opponent_revealed_team,
                            state.field.opponent_side_conditions, "Known moves")
    unseen = (state.opponent_team_size or 0) - len(state.opponent_revealed_team)
    if unseen > 0:
        lines.append(f"Opponent Pokémon not seen yet: {unseen}")
    if state.field.weather:
        lines.append(f"Weather: {state.field.weather}")
    if state.field.terrain:
        lines.append(f"Terrain: {state.field.terrain}")
    if state.can_terastallize:
        lines.append("You can still Terastallize (once per battle).")
    lines += damage_hints(state)
    return "\n".join(lines)


TERA_WORD = "tera"
TOP_N = 3  # actions asked for per propose/predict call: the a and r in (a·r)^d


def _legal_actions_text(state: BattleState) -> str:
    """The legal actions, spelled as ``parse_actions`` expects them back. Moves and switches go on
    separate lines so the reply can name a switch by the Pokémon alone."""
    moves, switches = [], []
    for a in state.get_legal_actions():
        names = moves if a.is_move else switches
        if a.choice not in names:  # a Tera move shares its name with the plain one
            names.append(a.choice)
    sampled = {m.id for m in state.active_pokemon.moves if m.sampled} if state.active_pokemon else set()
    lines = []
    if moves:
        lines.append("Moves: " + ", ".join(
            f"{m} (an unrevealed {m[len(GUESS_PREFIX):]} attack)" if _is_guess(m)
            else f"{m} ({SAMPLED_NOTE})" if m in sampled else m for m in moves
        ))
    if switches:
        lines.append("Switches: " + ", ".join(switches))
    if state.can_terastallize and any(a.terastallize for a in state.get_legal_actions()):
        lines.append(f"To Terastallize with a move, write {TERA_WORD!r} after it, e.g. \"{moves[0]} {TERA_WORD}\". "
                     "You can do it only once per battle, so save it for when it wins or saves a key fight.")
    return "\n".join(lines)


def _messages(state: BattleState, ask: str) -> List[dict]:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"{describe(state)}\n\n{ask}"},
    ]


def propose_prompt(state: BattleState) -> List[dict]:
    """Messages asking for our candidate actions."""
    ask = (
        f"Your legal actions:\n{_legal_actions_text(state)}\n\n"
        f"List your {TOP_N} best actions, best first, one per line. Write each exactly as it appears "
        "above (for a switch, only the Pokémon's name). No explanation."
    )
    return _messages(state, ask)


def predict_prompt(state: BattleState) -> List[dict]:
    """Messages asking for the opponent's likely actions (``state`` is from their side)."""
    ask = (
        f"You are the player labelled \"Your\" above. Your legal actions:\n{_legal_actions_text(state)}\n\n"
        f"List the {TOP_N} actions you are most likely to choose, most likely first, one per line. Write each "
        "exactly as it appears above (for a switch, only the Pokémon's name). No explanation."
    )
    return _messages(state, ask)


def evaluate_prompt(state: BattleState) -> List[dict]:
    """Messages asking for a position score."""
    ask = (
        "Score how likely Your side is to win, from 1 to 100. Start at 50 (even) and move it for each edge:\n"
        "- Pokémon left and their HP on each side.\n"
        "- The damage calc above: who KOs the other's active first, counting who moves first.\n"
        "- Threats on the bench, status, boosts and hazards.\n"
        "About 65 or 35 is one healthy Pokémon ahead; 85 or 15 is a sweep the other side can't stop. "
        "Use exact numbers such as 57 or 71, not only round ones. Reply only with the number."
    )
    return _messages(state, ask)


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def parse_actions(text: str, state: BattleState) -> List[Action]:
    """Legal actions named in the reply, in order. Drop anything not in ``state.get_legal_actions()``."""
    actions = state.get_legal_actions()
    by_name, tera = {}, {}
    for action in actions:
        name = _normalize(action.choice)
        if action.terastallize:
            tera[name] = action
        else:  # a Tera move shares its name with the plain one: a bare name means the plain move
            by_name[name] = action
    res = []
    for line in text.splitlines():
        line = _normalize(re.sub(r"^\s*\d+[.)]\s*", "", line))
        found = by_name.get(line) or _first_named(line, by_name)
        if found is not None and found.is_move:
            name = _normalize(found.choice)
            # Only "<move> tera" as the whole line: "shadowball (no tera)" must not spend it.
            if name in tera and line.endswith(name + TERA_WORD):
                found = tera[name]
        if found not in res and found is not None:
            res.append(found)
    return res


def _first_named(line: str, by_name: dict) -> Action | None:
    """The legal action named earliest in a line with extra words, such as "shadowball (ghost, 80 BP)",
    "switch to garchomp" or "roaringmoon ironhead". Where names overlap ("psychic" inside
    "psychicnoise"), the longer one wins."""
    hits = [(line.find(name), -len(name), name) for name in by_name if name and name in line]
    return by_name[min(hits)[2]] if hits else None


def parse_score(text: str) -> float:
    """The reply's score as a win probability from 0 to 1. The prompt asks for 1-100, so a whole 1 or more
    is a percent; a fraction below 1 is read as a probability."""
    match = re.search(r'-?\d*\.?\d+', text)
    if match is None:
        return 0.5
    score = float(match.group())
    if score >= 1:
        score /= 100
    return min(max(score, 0.0), 1.0)