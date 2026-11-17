"""Turning battle states into prompts and LLM replies back into actions."""

from __future__ import annotations

import re
from typing import List

from pkmn_engine.action import Action
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

SYSTEM = (
    "You are an expert competitive Pokémon player in Gen 9 Random Battles. "
    "Follow the reply format exactly."
)


GUESS_PREFIX = "guess"  # SearchBot's stand-ins for moves the opponent hasn't shown, e.g. "guessfire"


def _is_guess(move_id: str) -> bool:
    return move_id.startswith(GUESS_PREFIX)


def _describe_move(m: MoveInfo) -> str:
    if _is_guess(m.id):
        return f"{m.id} (an unrevealed {m.type} attack, about {m.base_power} BP)"
    power = f"{m.base_power} BP" if m.base_power else m.category
    extra = f", priority {m.priority:+d}" if m.priority else ""
    return f"{m.name} ({m.type}, {power}{extra})"


def _describe_mon(p: PokemonState) -> str:
    text = f"{p.species} ({'/'.join(p.types)}) {p.current_hp}/{p.max_hp} HP, Spe {p.stats['spe']}"
    if p.terastallized and p.tera_type:
        text += f", Tera {p.tera_type}"
    if p.status:
        text += f", {p.status}"
    boosts = [f"{stat} {n:+d}" for stat, n in p.boosts.items() if n]
    if boosts:
        text += f", boosts {' '.join(boosts)}"
    if p.item:
        text += f", item {p.item}"
    if p.ability:
        text += f", ability {p.ability}"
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


def describe(state: BattleState) -> str:
    """The battle as text: actives, HP, status, boosts, field, revealed opponent team, damage/KO hints."""
    lines = [f"Turn {state.turn_number}"]
    if state.force_switch:
        lines.append("Your active Pokémon fainted: you must switch.")
    lines += _describe_side("Your", state.active_pokemon, state.team,
                            state.field.side_conditions, "Moves")
    lines += _describe_side("Opponent", state.opponent_active, state.opponent_revealed_team,
                            state.field.opponent_side_conditions, "Known moves")
    if state.field.weather:
        lines.append(f"Weather: {state.field.weather}")
    if state.field.terrain:
        lines.append(f"Terrain: {state.field.terrain}")
    if state.can_terastallize:
        lines.append("You can still Terastallize.")
    return "\n".join(lines)


TOP_N = 3  # actions asked for per propose/predict call: the a and r in (a·r)^d


def _legal_actions_text(state: BattleState) -> str:
    """The legal actions, spelled as ``parse_actions`` expects them back. Moves and switches go on
    separate lines so the reply can name a switch by the Pokémon alone."""
    moves, switches = [], []
    for a in state.get_legal_actions():
        names = moves if a.is_move else switches
        if a.choice not in names:  # a Tera move shares its name with the plain one
            names.append(a.choice)
    lines = []
    if moves:
        lines.append("Moves: " + ", ".join(
            f"{m} (an unrevealed {m[len(GUESS_PREFIX):]} attack)" if _is_guess(m) else m for m in moves
        ))
    if switches:
        lines.append("Switches: " + ", ".join(switches))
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
        "Estimate the probability that Your side wins, as a number from 0 to 1. Use the whole scale:\n"
        "- 0.5: even. Both sides have about the same Pokémon left, with similar HP and threats.\n"
        "- 0.65 or 0.35: one side is ahead by about one healthy Pokémon, or a clear matchup edge.\n"
        "- 0.85 or 0.15: one side is well ahead: two or more Pokémon up, or the other side can't stop a sweep.\n"
        "- Above 0.95 or below 0.05: only when the battle is all but over.\n"
        "Count the Pokémon and HP each side has left before you answer. Reply only with the number."
    )
    return _messages(state, ask)


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def parse_actions(text: str, state: BattleState) -> List[Action]:
    """Legal actions named in the reply, in order. Drop anything not in ``state.get_legal_actions()``."""
    actions = state.get_legal_actions()
    by_name = {}
    for action in actions:
        by_name[_normalize(action.choice)] = action
    res = []
    for line in text.splitlines():
        line = _normalize(re.sub(r"^\s*\d+[.)]\s*", "", line))
        found = by_name.get(line) or _first_named(line, by_name)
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
    match = re.search(r'-?\d*\.?\d+', text)
    if match is None:
        return 0.5
    score = float(match.group())
    return min(max(score, 0.0), 1.0)