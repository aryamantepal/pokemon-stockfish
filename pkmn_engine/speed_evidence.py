"""Who moved first, as evidence about an opponent's hidden set (#140, part 2).

In a random battle every Pokémon has the same spread (84 EVs, 31 IVs, a neutral nature), so an opponent's speed is
known from its species and level except for what the set adds: a Choice Scarf (or Iron Ball), and an ability that
doubles speed in the weather or terrain. When both sides use a priority-0 attack, the faster Pokémon moves first,
so the order says whether the opponent's speed was at least or at most ours. ``SpeedTracker`` turns each such turn
into a ``SpeedObs``; the set sampler (``showdown_sim.js``) then keeps only the sets that could have produced them.

A turn counts only when each side used one move and nothing else could have set the order. The order is not
used when either move is a status move (Prankster) or has priority, when Trick Room was up, or when a different
Pokémon than the one at the decision moved (a switch, a drag). Quick Claw, Custap Berry, Lagging Tail and
Stall are not modelled; a wrong observation can only rule out the true set, in which case the sampler drops the
observations and samples as before.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from pkmn_engine.state import BattleState, PokemonState

# Ability -> the weather or terrain ids (Showdown's) in which it doubles speed
SPEED_ABILITIES: Dict[str, Tuple[str, ...]] = {
    "swiftswim": ("raindance", "primordialsea"),
    "chlorophyll": ("sunnyday", "desolateland"),
    "sandrush": ("sandstorm",),
    "slushrush": ("snow", "hail"),
    "surgesurfer": ("electricterrain",),
}
ITEM_SPEED = {"choicescarf": 1.5, "ironball": 0.5}


@dataclass(frozen=True)
class SpeedObs:
    """One turn's move order. ``ours`` is our active's effective speed that turn; ``theirs`` is the multiplier
    on the opponent's base stat from its boosts, paralysis and Tailwind (what is visible, not its item or
    ability); ``weather`` and ``terrain`` are for speed-doubling abilities; ``opp_first`` is who moved first."""

    ours: float
    theirs: float
    weather: Optional[str]
    terrain: Optional[str]
    opp_first: bool


def boost_multiplier(stage: int) -> float:
    return (2 + stage) / 2 if stage >= 0 else 2 / (2 - stage)


def visible_multiplier(mon: PokemonState, tailwind: bool) -> float:
    """The speed multiplier from boosts, paralysis and Tailwind."""
    m = boost_multiplier(mon.boosts.get("spe", 0))
    if mon.status == "par":
        m *= 0.5
    return m * (2 if tailwind else 1)


def ability_multiplier(ability: Optional[str], weather: Optional[str], terrain: Optional[str]) -> float:
    on = SPEED_ABILITIES.get((ability or "").lower())
    return 2.0 if on and (weather in on or terrain in on) else 1.0


def effective_speed(mon: PokemonState, tailwind: bool, weather: Optional[str], terrain: Optional[str]) -> float:
    item = (mon.item or "").lower()
    return (mon.stats["spe"] * visible_multiplier(mon, tailwind) * ITEM_SPEED.get(item, 1.0)
            * ability_multiplier(mon.ability, weather, terrain))


def _priority0_attack(mon: PokemonState, move_id: str) -> bool:
    move = next((m for m in mon.moves if m.id == move_id), None)
    return move is not None and move.priority == 0 and move.category != "status"


@dataclass
class _Snapshot:
    turn: int
    ours_species: str
    opp_species: str
    ours: float
    theirs: float
    weather: Optional[str]
    terrain: Optional[str]


class SpeedTracker:
    """Collects a battle's ``SpeedObs`` per opponent species. Call ``update`` with each decision's state, in order."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.obs: Dict[str, List[SpeedObs]] = {}
        self._snapshot: Optional[_Snapshot] = None

    def update(self, state: BattleState) -> None:
        """Reads the previous turn's order (``state.last_turn_moves``) against the snapshot taken at the last
        decision, then snapshots this one. Writes the observations onto the opponent's revealed Pokémon."""
        self._read_last_turn(state)
        self._take_snapshot(state)
        for mon in state.opponent_revealed_team:
            mon.speed_obs = tuple(self.obs.get(mon.species, ()))

    def _read_last_turn(self, state: BattleState) -> None:
        snap, moves = self._snapshot, state.last_turn_moves
        if snap is None or snap.turn != state.turn_number - 1 or len(moves) != 2:
            return
        by_side = {side: (who, move) for side, who, move in moves}
        if len(by_side) != 2 or by_side["us"][0] != snap.ours_species or by_side["opp"][0] != snap.opp_species:
            return
        ours_mon = next((m for m in state.team if m.species == snap.ours_species), None)
        opp_mon = next((m for m in state.opponent_revealed_team if m.species == snap.opp_species), None)
        if ours_mon is None or opp_mon is None:
            return
        if not (_priority0_attack(ours_mon, by_side["us"][1]) and _priority0_attack(opp_mon, by_side["opp"][1])):
            return
        self.obs.setdefault(snap.opp_species, []).append(
            SpeedObs(snap.ours, snap.theirs, snap.weather, snap.terrain, opp_first=moves[0][0] == "opp"))

    def _take_snapshot(self, state: BattleState) -> None:
        if state.force_switch:  # a replacement mid-turn: the turn's own snapshot stays
            return
        self._snapshot = None
        ours, opp = state.active_pokemon, state.opponent_active
        if ours is None or opp is None or ours.is_fainted or opp.is_fainted or state.trick_room:
            return
        f = state.field
        self._snapshot = _Snapshot(
            state.turn_number, ours.species, opp.species,
            effective_speed(ours, "tailwind" in f.side_conditions, f.weather, f.terrain),
            visible_multiplier(opp, "tailwind" in f.opponent_side_conditions), f.weather, f.terrain)
