from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, cast

from pkmn_engine.action import Action


@dataclass
class MoveInfo:
    id: str
    name: str
    type: str
    base_power: int
    accuracy: float
    category: str  # "physical", "special", "status"
    current_pp: Optional[int] = 10  # None when unknown: Showdown's simulator reports no PP for some opponent moves
    max_pp: int = 10
    priority: int = 0
    status: Optional[str] = None  # major status it inflicts on the target, e.g. "par" (Thunder Wave, Nuzzle)
    status_chance: float = 1.0  # e.g. 0.1 for Flamethrower's burn
    sampled: bool = False  # not revealed: drawn from the species' random-battle sets (ShowdownSimEngine.sample_sets)


_LOWERED: Dict[Tuple[str, ...], Tuple[str, ...]] = {}  # PokemonState.effective_types, per types tuple


@dataclass
class PokemonState:
    species: str
    types: Tuple[str, ...]
    current_hp: int
    max_hp: int
    status: Optional[str] = None  # "brn", "par", "slp", "frz", "psn", "tox"
    status_turns: int = 0  # turns spent asleep, or Toxic's damage stage (poke-env's status_counter)
    stats: Dict[str, int] = field(default_factory=lambda: {"hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100})
    boosts: Dict[str, int] = field(default_factory=lambda: {"atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0, "accuracy": 0, "evasion": 0})
    moves: List[MoveInfo] = field(default_factory=list)
    ability: Optional[str] = None
    item: Optional[str] = None
    item_sampled: bool = False  # ``item`` is a guess from a sampled random-battle set, not revealed
    terastallized: bool = False
    tera_type: Optional[str] = None
    level: int = 100
    # Turns it has been out, counting the one it is about to play (poke-env's active_turns; 1 on the
    # turn after it came in). Fake Out and First Impression only work while this is 1. 0 means unknown.
    active_turns: int = 0
    protect_counter: int = 0  # Protect-like moves it has used in a row that worked
    ability_sampled: bool = False  # ``ability`` is a guess from a sampled random-battle set, not revealed
    tera_sampled: bool = False  # ``tera_type`` is a guess from a sampled random-battle set, not revealed
    speed_obs: Tuple[Any, ...] = ()  # an opponent's ``speed_evidence.SpeedObs``: move orders its set has to explain
    item_rules: Tuple[Any, ...] = ()  # an opponent's ``set_beliefs.ItemRule``: items its battle shows it does not hold
    damage_obs: Tuple[Any, ...] = ()  # an opponent's ``set_beliefs.DamageObs``: hits its set has to explain

    @property
    def is_fainted(self) -> bool:
        return self.current_hp <= 0

    @property
    def hp_fraction(self) -> float:
        if self.max_hp <= 0:
            return 0.0
        return max(0.0, min(1.0, self.current_hp / self.max_hp))

    @property
    def effective_types(self) -> Tuple[str, ...]:
        if self.terastallized and self.tera_type:
            return (self.tera_type.lower(),)
        types = self.types
        try:
            lowered = _LOWERED.get(types)
            if lowered is None:
                lowered = _LOWERED[types] = tuple(t.lower() for t in types)
        except TypeError:  # an unhashable ``types`` (a list)
            lowered = tuple(t.lower() for t in types)
        return lowered


@dataclass
class BattleField:
    weather: Optional[str] = None
    terrain: Optional[str] = None
    side_conditions: Dict[str, int] = field(default_factory=dict)
    opponent_side_conditions: Dict[str, int] = field(default_factory=dict)


@dataclass
class BattleState:
    """Read-only view of the current game state from the agent's perspective."""

    battle_id: str
    turn_number: int
    active_pokemon: Optional[PokemonState]
    team: List[PokemonState]
    opponent_active: Optional[PokemonState]
    opponent_revealed_team: List[PokemonState]
    field: BattleField
    can_terastallize: bool = False
    force_switch: bool = False
    # How many Pokémon the opponent brought (Showdown's |teamsize|). None means
    # opponent_revealed_team is its whole team, as in a hand-built position.
    opponent_team_size: Optional[int] = None
    # Set when the legal options are known exactly (from a live Showdown request);
    # otherwise they are derived from the team and PP below. They only apply to the
    # position they were issued for (see ``_request_key``), so a copied-and-edited
    # hypothetical state falls back to deriving its own.
    available_actions: Optional[List[Action]] = None
    available_actions_key: Optional[Tuple[Any, ...]] = None
    # The previous turn's move events in order, as (side, species, move id) with side "us" or "opp". A move
    # another move caused (a Dancer copy, a locked move) is left out. ``trick_room``: Trick Room is up.
    last_turn_moves: Tuple[Tuple[str, str, str], ...] = ()
    trick_room: bool = False
    # Every protocol event of the previous turn, as Showdown sent it (``("", "-damage", "p2a: Garchomp", "72/100", ...)``).
    # Only the decision log reads it, for offline set-prediction work (#198): hazard and recoil damage, end-of-turn heals,
    # crits and misses, item and ability reveals. Empty where the events are not kept.
    last_turn_events: Tuple[Tuple[str, ...], ...] = ()

    def _request_key(self) -> Tuple[Any, ...]:
        active = self.active_pokemon
        return (
            self.turn_number,
            self.force_switch,
            active.species if active else None,
            active.current_hp if active else None,
        )

    def get_legal_actions(self) -> List[Action]:
        """Returns all currently legal actions (moves, switches, terastallization)."""
        if self.available_actions and self.available_actions_key == self._request_key():
            return list(self.available_actions)

        actions: List[Action] = []

        if self.force_switch or self.active_pokemon is None or self.active_pokemon.is_fainted:
            for mon in self.team:
                if not mon.is_fainted and mon != self.active_pokemon:
                    actions.append(Action.create_switch(mon.species))
            return actions

        for move in self.active_pokemon.moves:
            if move.current_pp is None or move.current_pp > 0:  # None: PP not known, as for an opponent's move
                actions.append(Action.create_move(move.id, terastallize=False))
                if self.can_terastallize and not self.active_pokemon.terastallized:
                    actions.append(Action.create_move(move.id, terastallize=True))

        for mon in self.team:
            if not mon.is_fainted and mon != self.active_pokemon:
                actions.append(Action.create_switch(mon.species))

        if not actions:
            actions.append(Action.create_move("struggle"))

        return actions

    @classmethod
    def from_poke_env(cls, battle: Any, read_own_tera: Optional[bool] = None) -> BattleState:
        """Adapts a poke-env Battle (our side's view of a live Showdown battle) into a BattleState.

        Legal actions come from the server's request (``available_moves`` /
        ``available_switches``), so disabled moves, Choice locks, trapping and
        recharge turns are respected. Opponent stats and HP are hidden on Showdown
        (HP arrives as a percentage), so they are estimated from base stats and level
        with Random Battle spreads; see ``_pokemon_from_poke_env``.

        ``read_own_tera`` False leaves our Tera types unknown, as before #173; None follows ``POKEMON_IGNORE_OWN_TERA``.
        """
        active = battle.active_pokemon
        team = [_pokemon_from_poke_env(p, own=True) for p in battle.team.values()]
        if read_own_tera is None:
            read_own_tera = os.environ.get(IGNORE_OWN_TERA_ENV) != "1"
        if read_own_tera:
            _read_own_tera_types(battle, team)
        # Reuse the same object for the active mon so `mon != active_pokemon` checks work
        active_mon = next((m for p, m in zip(battle.team.values(), team) if p is active), None)
        if active is not None and active_mon is None:
            active_mon = _pokemon_from_poke_env(active, own=True)

        opp_revealed = [_pokemon_from_poke_env(p, own=False) for p in battle.opponent_team.values()]
        opp = battle.opponent_active_pokemon
        opp_active = next((m for p, m in zip(battle.opponent_team.values(), opp_revealed) if p is opp), None)
        if opp is not None and opp_active is None:
            opp_active = _pokemon_from_poke_env(opp, own=False)

        weather = next(iter(battle.weather), None)
        terrain = next((f for f in battle.fields if f.name.lower().endswith("_terrain")), None)
        field_state = BattleField(
            weather=_enum_id(weather),
            terrain=_enum_id(terrain),
            side_conditions={str(_enum_id(k)): v for k, v in battle.side_conditions.items()},
            opponent_side_conditions={str(_enum_id(k)): v for k, v in battle.opponent_side_conditions.items()},
        )

        team_size = getattr(battle, "_team_size", {}).get(getattr(battle, "opponent_role", None))

        can_tera = bool(getattr(battle, "can_tera", False))
        available: List[Action] = []
        for move in battle.available_moves:
            available.append(Action.create_move(move.id))
            if can_tera:
                available.append(Action.create_move(move.id, terastallize=True))
        for mon in battle.available_switches:
            available.append(Action.create_switch(mon.species))

        state = cls(
            battle_id=battle.battle_tag,
            turn_number=battle.turn,
            active_pokemon=active_mon,
            team=team,
            opponent_active=opp_active,
            opponent_revealed_team=opp_revealed,
            field=field_state,
            can_terastallize=can_tera,
            force_switch=bool(battle.force_switch),
            opponent_team_size=team_size if isinstance(team_size, int) else None,
            available_actions=available or None,
            last_turn_moves=_last_turn_moves(battle),
            last_turn_events=_last_turn_events(battle),
            trick_room=any(f.name == "TRICK_ROOM" for f in battle.fields),
        )
        state.available_actions_key = state._request_key()
        return state


IGNORE_OWN_TERA_ENV = "POKEMON_IGNORE_OWN_TERA"  # 1: every side keeps the old behaviour (own Tera type unknown until used); "benchmark": only the local runner's benchmark side, so an A/B holds the opponent at the old behaviour


def _read_own_tera_types(battle: Any, team: List[PokemonState]) -> None:
    """Fill in each of our Pokémon's Tera type from the request's ``side.pokemon[].teraType``, which poke-env ignores.

    A Pokémon that has already Terastallized keeps what poke-env reports. Does nothing when the battle has no request."""
    request = getattr(battle, "last_request", None)
    side = request.get("side") if isinstance(request, dict) else None
    entries = side.get("pokemon") if isinstance(side, dict) else None
    if not entries:
        return
    by_ident = {str(e.get("ident", "")).split(": ", 1)[-1]: e.get("teraType") for e in entries if isinstance(e, dict)}
    for key, mon in zip(battle.team.keys(), team):
        tera = by_ident.get(str(key).split(": ", 1)[-1])
        if tera and not mon.tera_type and isinstance(tera, str):
            mon.tera_type = tera.lower()


def _last_turn_events(battle: Any) -> Tuple[Tuple[str, ...], ...]:
    """The events of the turn before the current one (the ones between the last two ``|turn|`` lines), as sent."""
    data = getattr(battle, "_replay_data", None)
    if not data:
        return ()
    marks = [i for i in range(len(data) - 1, -1, -1) if len(data[i]) > 2 and data[i][1] == "turn"]
    if len(marks) < 2:
        return ()
    return tuple(tuple(str(part) for part in event) for event in data[marks[1] + 1:marks[0]])


def _last_turn_moves(battle: Any) -> Tuple[Tuple[str, str, str], ...]:
    """The move events of the turn before the current one, as (side, species, move id), in order."""
    from poke_env.data import to_id_str

    data = getattr(battle, "_replay_data", None)
    if not data:
        return ()
    marks = [i for i in range(len(data) - 1, -1, -1) if len(data[i]) > 2 and data[i][1] == "turn"]
    if len(marks) < 2:
        return ()
    moves = []
    for event in data[marks[1] + 1:marks[0]]:
        if len(event) < 5 or event[1] != "move" or any(part.startswith("[from]") for part in event[5:]):
            continue
        try:
            species = battle.get_pokemon(event[2]).species
        except Exception:
            return ()
        moves.append(("us" if event[2][:2] == battle.player_role else "opp", species, to_id_str(event[3])))
    return tuple(moves)


# Random Battles give every Pokémon 84 EVs and 31 IVs in each stat with a neutral nature
_RANDBATS_EV = 84
_RANDBATS_IV = 31


def estimate_stat(base: int, level: int, stat: str) -> int:
    """Estimates an unseen stat from its base value and level (Random Battle spread)."""
    core = (2 * base + _RANDBATS_IV + _RANDBATS_EV // 4) * level // 100
    return core + level + 10 if stat == "hp" else core + 5


def _enum_id(value: Any) -> Optional[str]:
    """poke-env enums (Weather.SUNNYDAY, SideCondition.STEALTH_ROCK) -> 'sunnyday', 'stealthrock'."""
    if value is None:
        return None
    return str(value.name).lower().replace("_", "")


def _move_from_poke_env(m: Any) -> MoveInfo:
    status, chance = (m.status.name.lower() if m.status else None), 1.0
    for effect in m.secondary:
        if effect.get("status"):
            status, chance = effect["status"], effect.get("chance", 100) / 100
    return MoveInfo(
        id=m.id,
        name=m.id,
        type=m.type.name.lower() if m.type else "normal",
        base_power=m.base_power or 0,
        accuracy=float(m.accuracy),
        category=m.category.name.lower() if m.category else "physical",
        current_pp=m.current_pp,
        max_pp=m.max_pp,
        priority=m.priority,
        status=status,
        status_chance=chance,
    )


def _pokemon_from_poke_env(p: Any, own: bool) -> PokemonState:
    """Converts a poke-env Pokemon. ``own`` is False for opponent Pokémon, whose stats are hidden."""
    level = p.level or 100
    known = p.stats or {}
    stats = {}
    for stat in ("hp", "atk", "def", "spa", "spd", "spe"):
        value = known.get(stat)
        if value is None:
            value = estimate_stat(p.base_stats.get(stat, 80), level, stat)
        stats[stat] = int(value)

    if own and p.max_hp:
        max_hp, current_hp = p.max_hp, p.current_hp or 0
        stats["hp"] = max_hp
    else:
        # Opponent HP is a percentage; scale it to estimated real HP so damage numbers compare
        max_hp = stats["hp"]
        current_hp = 0 if p.fainted else round(p.current_hp_fraction * max_hp)

    boosts = {"atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0, "accuracy": 0, "evasion": 0}
    boosts.update(p.boosts or {})

    return PokemonState(
        species=p.species,
        types=tuple(t.name.lower() for t in p.types if t),
        current_hp=current_hp,
        max_hp=max_hp,
        status=p.status.name.lower() if p.status else None,
        status_turns=p.status_counter,
        stats=stats,
        boosts=boosts,
        moves=[_move_from_poke_env(m) for m in p.moves.values()],
        ability=p.ability,
        item=p.item or None,
        terastallized=bool(p.is_terastallized),
        tera_type=p.tera_type.name.lower() if p.tera_type else None,
        level=level,
        active_turns=getattr(p, "_active_turns", 0),  # poke-env only exposes first_turn, which can't tell turn 2 from 9; 0 if a version drops it
        protect_counter=p.protect_counter,
    )


_new = object.__new__


def _clone_move(m: MoveInfo) -> MoveInfo:
    c = _new(MoveInfo)
    c.__dict__ = m.__dict__.copy()
    return c


def _clone_mon(p: PokemonState, share_moves: bool = False) -> PokemonState:
    c = _new(PokemonState)
    d = p.__dict__.copy()
    d["stats"] = p.stats.copy()
    d["boosts"] = p.boosts.copy()
    d["moves"] = p.moves[:] if share_moves else [_clone_move(m) for m in p.moves]
    c.__dict__ = d
    return c


def clone_state(state: BattleState, opponent: bool = True, share_moves: bool = False) -> BattleState:
    """A copy of ``state`` equal to ``copy.deepcopy(state)``, several times faster.

    The simulators copy the position once per simulated turn, and ``deepcopy``'s generic walk was most of a
    search's time. This copies each mutable part (teams, moves, stats, boosts, field conditions, the
    available-actions list) and shares the immutable ones (strings, tuples, frozen ``Action``s). Aliasing
    inside the state is kept: ``active_pokemon`` is still one of ``team``, and ``opponent_active`` is still the
    same object as its entry in ``opponent_revealed_team``.

    ``opponent=False`` leaves ``opponent_active`` and ``opponent_revealed_team`` as the very objects ``state`` holds
    (the list itself is still a new one), for ``DeterministicEngine.step``, which replaces them straight away.
    ``share_moves=True`` gives each copied Pokémon a new list holding the same ``MoveInfo`` objects, for engines that
    never change a move (the fast sim has no PP); the caller then must not edit a move of the copy."""
    memo: Dict[int, PokemonState] = {}

    def mon(p: Optional[PokemonState]) -> Optional[PokemonState]:
        if p is None:
            return None
        c = memo.get(id(p))
        if c is None:
            c = memo[id(p)] = _clone_mon(p, share_moves)
        return c

    c = _new(BattleState)
    c.__dict__ = state.__dict__.copy()
    c.team = cast(List[PokemonState], [mon(p) for p in state.team])
    c.active_pokemon = mon(state.active_pokemon)
    if opponent:
        c.opponent_revealed_team = cast(List[PokemonState], [mon(p) for p in state.opponent_revealed_team])
        c.opponent_active = mon(state.opponent_active)
    else:
        c.opponent_revealed_team = list(state.opponent_revealed_team)
    f = state.field
    c.field = BattleField(f.weather, f.terrain, dict(f.side_conditions), dict(f.opponent_side_conditions))
    if state.available_actions is not None:
        c.available_actions = list(state.available_actions)
    return c
