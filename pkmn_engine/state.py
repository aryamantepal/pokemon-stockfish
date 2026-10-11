from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from pkmn_engine.action import Action, ActionType


@dataclass
class MoveInfo:
    id: str
    name: str
    type: str
    base_power: int
    accuracy: float
    category: str  # "physical", "special", "status"
    current_pp: int = 10
    max_pp: int = 10

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MoveInfo:
        return cls(
            id=str(data.get("id", "")).lower().replace(" ", ""),
            name=str(data.get("name", "")),
            type=str(data.get("type", "normal")).lower(),
            base_power=int(data.get("base_power", 0) or 0),
            accuracy=float(data.get("accuracy", 100) or 100) / 100.0 if float(data.get("accuracy", 100) or 100) > 1 else float(data.get("accuracy", 1.0) or 1.0),
            category=str(data.get("category", "physical")).lower(),
            current_pp=int(data.get("current_pp", 10)),
            max_pp=int(data.get("max_pp", 10)),
        )


@dataclass
class PokemonState:
    species: str
    types: Tuple[str, ...]
    current_hp: int
    max_hp: int
    status: Optional[str] = None  # "brn", "par", "slp", "frz", "psn", "tox"
    stats: Dict[str, int] = field(default_factory=lambda: {"hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100})
    boosts: Dict[str, int] = field(default_factory=lambda: {"atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0, "accuracy": 0, "evasion": 0})
    moves: List[MoveInfo] = field(default_factory=list)
    ability: Optional[str] = None
    item: Optional[str] = None
    terastallized: bool = False
    tera_type: Optional[str] = None
    level: int = 100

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
        return tuple(t.lower() for t in self.types)


@dataclass
class BattleField:
    weather: Optional[str] = None
    terrain: Optional[str] = None
    side_conditions: Dict[str, int] = field(default_factory=dict)
    opponent_side_conditions: Dict[str, int] = field(default_factory=dict)


@dataclass
class BattleState:
    """Read-only view of the current game state from the agent's perspective.

    Conforms to AGENTS.md BattleState specification.
    """

    battle_id: str
    turn_number: int
    active_pokemon: Optional[PokemonState]
    team: List[PokemonState]
    opponent_active: Optional[PokemonState]
    opponent_revealed_team: List[PokemonState]
    field: BattleField
    can_terastallize: bool = False
    force_switch: bool = False

    def get_legal_actions(self) -> List[Action]:
        """Returns all currently legal actions (moves, switches, terastallization)."""
        actions: List[Action] = []

        # If a switch is forced (e.g. after a faint), only switches to non-fainted bench Pokémon are legal
        if self.force_switch or self.active_pokemon is None or self.active_pokemon.is_fainted:
            for mon in self.team:
                if not mon.is_fainted and mon != self.active_pokemon:
                    actions.append(Action.create_switch(mon.species))
            return actions

        # Regular turn: legal moves
        if self.active_pokemon and not self.active_pokemon.is_fainted:
            for move in self.active_pokemon.moves:
                if move.current_pp > 0:
                    actions.append(Action.create_move(move.id, terastallize=False))
                    if self.can_terastallize and not self.active_pokemon.terastallized:
                        actions.append(Action.create_move(move.id, terastallize=True))

            # Regular turn: legal switches to alive bench Pokémon
            for mon in self.team:
                if not mon.is_fainted and mon != self.active_pokemon:
                    actions.append(Action.create_switch(mon.species))

        # Fallback if no moves have PP: struggle / default move
        if not actions:
            actions.append(Action.create_move("struggle"))

        return actions

    @classmethod
    def from_poke_env(cls, battle: Any) -> BattleState:
        """Adapts a poke-env Battle instance into a clean BattleState."""
        # Convert active pokemon
        active_mon = None
        if battle.active_pokemon:
            p = battle.active_pokemon
            moves = [
                MoveInfo(
                    id=m.id,
                    name=m.id,
                    type=m.type.name.lower() if m.type else "normal",
                    base_power=m.base_power or 0,
                    accuracy=m.accuracy or 1.0,
                    category=m.category.name.lower() if m.category else "physical",
                    current_pp=m.current_pp,
                    max_pp=m.max_pp,
                )
                for m in p.moves.values()
            ]
            types = tuple(t.name.lower() for t in p.types if t)
            active_mon = PokemonState(
                species=p.species,
                types=types,
                current_hp=p.current_hp or 0,
                max_hp=p.max_hp or 100,
                status=p.status.name.lower() if p.status else None,
                stats=p.stats or {},
                boosts=dict(p.boosts) if p.boosts else {},
                moves=moves,
                ability=p.ability,
                item=p.item,
                terastallized=getattr(p, "terastallized", False),
                tera_type=p.tera_type.name.lower() if getattr(p, "tera_type", None) else None,
                level=p.level or 100,
            )

        # Convert team
        team_mons = []
        for p in battle.team.values():
            moves = [
                MoveInfo(
                    id=m.id,
                    name=m.id,
                    type=m.type.name.lower() if m.type else "normal",
                    base_power=m.base_power or 0,
                    accuracy=m.accuracy or 1.0,
                    category=m.category.name.lower() if m.category else "physical",
                    current_pp=m.current_pp,
                    max_pp=m.max_pp,
                )
                for m in p.moves.values()
            ]
            types = tuple(t.name.lower() for t in p.types if t)
            team_mons.append(
                PokemonState(
                    species=p.species,
                    types=types,
                    current_hp=p.current_hp or 0,
                    max_hp=p.max_hp or 100,
                    status=p.status.name.lower() if p.status else None,
                    stats=p.stats or {},
                    boosts=dict(p.boosts) if p.boosts else {},
                    moves=moves,
                    ability=p.ability,
                    item=p.item,
                    terastallized=getattr(p, "terastallized", False),
                    tera_type=p.tera_type.name.lower() if getattr(p, "tera_type", None) else None,
                    level=p.level or 100,
                )
            )

        # Convert opponent active
        opp_active = None
        if battle.opponent_active_pokemon:
            op = battle.opponent_active_pokemon
            opp_moves = [
                MoveInfo(
                    id=m.id,
                    name=m.id,
                    type=m.type.name.lower() if m.type else "normal",
                    base_power=m.base_power or 0,
                    accuracy=m.accuracy or 1.0,
                    category=m.category.name.lower() if m.category else "physical",
                    current_pp=m.current_pp,
                    max_pp=m.max_pp,
                )
                for m in op.moves.values()
            ]
            types = tuple(t.name.lower() for t in op.types if t)
            # In poke-env, opponent hp is sometimes given as percentage (0 to 100)
            opp_active = PokemonState(
                species=op.species,
                types=types,
                current_hp=op.current_hp or 0,
                max_hp=op.max_hp or 100,
                status=op.status.name.lower() if op.status else None,
                stats=op.stats or {},
                boosts=dict(op.boosts) if op.boosts else {},
                moves=opp_moves,
                ability=op.ability,
                item=op.item,
                terastallized=getattr(op, "terastallized", False),
                tera_type=op.tera_type.name.lower() if getattr(op, "tera_type", None) else None,
                level=op.level or 100,
            )

        # Convert opponent revealed team
        opp_revealed = []
        for op in battle.opponent_team.values():
            types = tuple(t.name.lower() for t in op.types if t)
            opp_revealed.append(
                PokemonState(
                    species=op.species,
                    types=types,
                    current_hp=op.current_hp or 0,
                    max_hp=op.max_hp or 100,
                    status=op.status.name.lower() if op.status else None,
                    stats=op.stats or {},
                    boosts=dict(op.boosts) if op.boosts else {},
                    moves=[],
                    ability=op.ability,
                    item=op.item,
                    terastallized=getattr(op, "terastallized", False),
                    tera_type=op.tera_type.name.lower() if getattr(op, "tera_type", None) else None,
                    level=op.level or 100,
                )
            )

        # Convert field
        weather = battle.weather.name.lower() if battle.weather else None
        side_conds = {k.name.lower(): v for k, v in battle.side_conditions.items()} if hasattr(battle, "side_conditions") else {}
        opp_side_conds = {k.name.lower(): v for k, v in battle.opponent_side_conditions.items()} if hasattr(battle, "opponent_side_conditions") else {}

        field_state = BattleField(
            weather=weather,
            terrain=None,
            side_conditions=side_conds,
            opponent_side_conditions=opp_side_conds,
        )

        can_tera = getattr(battle, "can_tera", False)
        force_switch = getattr(battle, "force_switch", False)

        return cls(
            battle_id=battle.battle_tag,
            turn_number=battle.turn,
            active_pokemon=active_mon,
            team=team_mons,
            opponent_active=opp_active,
            opponent_revealed_team=opp_revealed,
            field=field_state,
            can_terastallize=can_tera,
            force_switch=force_switch,
        )
