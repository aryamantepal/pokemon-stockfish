"""The opponent's true team, for oracle experiments on the local runner only (#198).

``arena.local`` hands the challenger an ``OracleBattleState`` instead of a ``BattleState`` when it is run with
``--oracle-teams``. The extra field holds the opponent's whole team as the opponent's own side sees it: true items,
abilities, Tera types, moves and stats. Nothing else builds one: ``BattleState.from_poke_env``, which the server path
(``arena.serve``, the hosted bots) uses, returns a plain ``BattleState``. An agent that does not look for the field
(every agent but ``agents/arceus_oracle``) plays as before.

``apply_true_sets`` writes the true sets of the opponent Pokémon the state has seen into a copy of the state.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field, fields
from typing import List, Optional, Sequence, Tuple

from pkmn_engine.state import BattleState, PokemonState


@dataclass
class OracleBattleState(BattleState):
    oracle_opponent_team: List[PokemonState] = field(default_factory=list)

    @classmethod
    def of(cls, state: BattleState, opponent_team: List[PokemonState]) -> "OracleBattleState":
        """``state`` (shared, not copied) with the opponent's true team attached."""
        return cls(**{f.name: getattr(state, f.name) for f in fields(BattleState)}, oracle_opponent_team=opponent_team)


def _id(name: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def match_true_mon(species: str, team: Sequence[PokemonState]) -> Optional[PokemonState]:
    """The Pokémon of ``team`` that ``species`` (as our view names it) is: the same species id, else the only one with
    the same base species (the part before the first ``-``, for a changed forme). None when neither is unique."""
    sid = _id(species)
    exact = [m for m in team if _id(m.species) == sid]
    if len(exact) == 1:
        return exact[0]
    base = _id(species.split("-")[0])
    near = [m for m in team if _id(m.species.split("-")[0]) == base]
    return near[0] if len(near) == 1 else None


def write_true_set(mon: PokemonState, truth: PokemonState) -> None:
    """Writes ``truth``'s hidden parts onto ``mon``, an opponent Pokémon as we see it: the stats (Showdown's own EVs,
    IVs and nature) and HP scaled to them, the moves we have not seen (marked ``sampled``, as a drawn set's are, with the
    true PP), and the item, ability and Tera type if we have not seen them. What we saw (status, boosts, HP fraction,
    revealed moves) stays."""
    fraction = mon.hp_fraction
    mon.level = truth.level
    mon.stats = dict(truth.stats)
    mon.max_hp = truth.max_hp
    mon.current_hp = 0 if mon.current_hp <= 0 else max(1, round(fraction * truth.max_hp))
    listed = {m.id for m in mon.moves}
    for move in truth.moves:
        if move.id not in listed:
            extra = copy.copy(move)
            extra.sampled = True
            mon.moves.append(extra)
    if mon.item in (None, "unknown_item"):
        mon.item = truth.item or ""
    if not mon.ability:
        mon.ability = truth.ability
    if not mon.tera_type:
        mon.tera_type = truth.tera_type
    mon.item_sampled = mon.ability_sampled = mon.tera_sampled = False


def apply_true_sets(state: BattleState, team: Sequence[PokemonState]) -> Tuple[BattleState, int, List[str]]:
    """A copy of ``state`` in which every opponent Pokémon it has seen has its true set from ``team``. Returns the copy,
    how many Pokémon were set, and the species that matched none (those stay as ``state`` has them). The copy is a plain
    ``BattleState``; ``opponent_active`` stays the same object as its entry in ``opponent_revealed_team``."""
    plain = BattleState(**{f.name: getattr(state, f.name) for f in fields(BattleState)})
    plain = copy.deepcopy(plain)
    seen = list(plain.opponent_revealed_team)
    if plain.opponent_active is not None and not any(m is plain.opponent_active for m in seen):
        seen.append(plain.opponent_active)
    applied, missed = 0, []
    for mon in seen:
        truth = match_true_mon(mon.species, team)
        if truth is None:
            missed.append(mon.species)
            continue
        write_true_set(mon, truth)
        applied += 1
    return plain, applied, missed
