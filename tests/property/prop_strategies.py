"""Hypothesis strategies for battle states: wild ones, with edge cases (0 HP, unknown PP, no moves)."""

from __future__ import annotations

import copy
from typing import List, Optional, Tuple

from hypothesis import strategies as st

from pkmn_engine.action import Action
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

TYPES = ["normal", "fire", "water", "electric", "grass", "ice", "fighting", "poison", "ground", "flying",
         "psychic", "bug", "rock", "ghost", "dragon", "dark", "steel", "fairy"]
STATUSES = ["brn", "par", "slp", "frz", "psn", "tox"]
MOVE_IDS = ["tackle", "flamethrower", "surf", "thunderbolt", "earthquake", "icebeam", "shadowball", "swordsdance",
            "thunderwave", "willowisp", "toxic", "recover", "closecombat", "uturn", "protect", "quickattack"]
SPECIES = ["garchomp", "tyranitar", "pikachu", "gyarados", "snorlax", "alakazam", "zapdos", "lapras", "dragonite",
           "machamp", "gengar", "scizor"]
STAT_KEYS = ["hp", "atk", "def", "spa", "spd", "spe"]
BOOST_KEYS = ["atk", "def", "spa", "spd", "spe", "accuracy", "evasion"]


@st.composite
def moves(draw, pp: str = "any") -> MoveInfo:
    """``pp``: "any" (None, 0 or positive), "usable" (None or positive) or "known" (an int)."""
    category = draw(st.sampled_from(["physical", "special", "status"]))
    if pp == "usable":
        current_pp = draw(st.one_of(st.none(), st.integers(1, 40)))
    elif pp == "known":
        current_pp = draw(st.integers(0, 40))
    else:
        current_pp = draw(st.one_of(st.none(), st.integers(0, 40)))
    status = draw(st.one_of(st.none(), st.sampled_from(STATUSES)))
    return MoveInfo(
        id=draw(st.sampled_from(MOVE_IDS)), name="m", type=draw(st.sampled_from(TYPES)),
        base_power=0 if category == "status" else draw(st.integers(0, 250)),
        accuracy=draw(st.sampled_from([0.3, 0.5, 0.7, 0.85, 0.9, 1.0])), category=category,
        current_pp=current_pp, max_pp=40, priority=draw(st.integers(-3, 3)),
        status=status, status_chance=draw(st.sampled_from([0.1, 0.3, 1.0])),
    )


@st.composite
def move_lists(draw, min_size: int = 0, max_size: int = 4, pp: str = "any") -> List[MoveInfo]:
    ms = draw(st.lists(moves(pp), min_size=min_size, max_size=max_size, unique_by=lambda m: m.id))
    return ms


@st.composite
def pokemon(draw, species: str, hp_state: str = "any", min_moves: int = 0, pp: str = "any") -> PokemonState:
    """``hp_state``: "any", "alive" or "fainted"."""
    max_hp = draw(st.integers(1, 700))
    if hp_state == "alive":
        current = draw(st.integers(1, max_hp))
    elif hp_state == "fainted":
        current = 0
    else:
        current = draw(st.one_of(st.just(0), st.integers(0, max_hp)))
    stats = {k: draw(st.integers(1, 600)) for k in STAT_KEYS}
    stats["hp"] = max_hp
    boosts = {k: draw(st.integers(-6, 6)) for k in BOOST_KEYS}
    ptypes = tuple(draw(st.lists(st.sampled_from(TYPES), min_size=1, max_size=2, unique=True)))
    status = draw(st.one_of(st.none(), st.sampled_from(STATUSES)))
    return PokemonState(
        species=species, types=ptypes, current_hp=current, max_hp=max_hp, status=status,
        status_turns=draw(st.integers(0, 3)) if status in ("slp", "tox") else 0,
        stats=stats, boosts=boosts, moves=draw(move_lists(min_moves, 4, pp)),
        level=draw(st.integers(1, 100)), tera_type=draw(st.one_of(st.none(), st.sampled_from(TYPES))),
        terastallized=draw(st.booleans()),
    )


@st.composite
def teams(draw, min_size: int = 1, max_size: int = 6, hp_state: str = "any", min_moves: int = 0, pp: str = "any") -> List[PokemonState]:
    names = draw(st.lists(st.sampled_from(SPECIES), min_size=min_size, max_size=max_size, unique=True))
    return [draw(pokemon(n, hp_state, min_moves, pp)) for n in names]


@st.composite
def fields(draw) -> BattleField:
    cond = st.dictionaries(st.sampled_from(["stealthrock", "spikes", "toxicspikes", "stickyweb"]), st.integers(1, 3), max_size=3)
    return BattleField(weather=draw(st.one_of(st.none(), st.sampled_from(["sunnyday", "raindance", "sandstorm"]))),
                       side_conditions=draw(cond), opponent_side_conditions=draw(cond))


@st.composite
def battle_states(draw, hp_state: str = "any", min_moves: int = 0, pp: str = "any", opp_hp_state: str = "any",
                  allow_no_active: bool = False) -> BattleState:
    """One side's view: its own team, and what it has seen of the opponent's."""
    team = draw(teams(1, 6, hp_state, min_moves, pp))
    opp_team = draw(teams(1, 6, opp_hp_state, min_moves, pp))
    active = None if allow_no_active and draw(st.booleans()) else draw(st.sampled_from(team))
    opp_active_src = draw(st.sampled_from(opp_team))
    revealed, opp_active = [], None
    for p in opp_team:
        if p is opp_active_src or draw(st.booleans()):
            revealed.append(copy.deepcopy(p))
            if p is opp_active_src:
                opp_active = revealed[-1]
    unseen = draw(st.integers(0, 3))
    return BattleState(
        battle_id="b", turn_number=draw(st.integers(1, 30)), active_pokemon=active, team=team,
        opponent_active=opp_active, opponent_revealed_team=revealed, field=draw(fields()),
        can_terastallize=draw(st.booleans()), force_switch=draw(st.booleans()) if draw(st.booleans()) else False,
        opponent_team_size=len(revealed) + unseen if unseen else None,
    )


@st.composite
def view_pairs(draw, **kwargs) -> Tuple[BattleState, BattleState]:
    """Two views of one position: p1's and p2's, each seeing the other's active and a sampled part of its team."""
    t1 = draw(teams(1, 6, **kwargs))
    t2 = draw(teams(1, 6, **kwargs))
    a1, a2 = draw(st.sampled_from(t1)), draw(st.sampled_from(t2))
    turn = draw(st.integers(1, 30))
    field = draw(fields())

    def view(own, active, other, other_active) -> BattleState:
        revealed = [copy.deepcopy(p) for p in other if p is other_active or draw(st.booleans())]
        seen_active = next(r for r in revealed if r.species == other_active.species)
        unseen = draw(st.integers(0, 2))
        return BattleState(
            battle_id="b", turn_number=turn, active_pokemon=active, team=own, opponent_active=seen_active,
            opponent_revealed_team=revealed, field=field, can_terastallize=draw(st.booleans()),
            force_switch=active.is_fainted, opponent_team_size=len(revealed) + unseen if unseen else None,
        )

    return view(t1, a1, t2, a2), view(t2, a2, t1, a1)


def actions_for(state: BattleState) -> st.SearchStrategy[Action]:
    legal = state.get_legal_actions()
    return st.sampled_from(legal) if legal else st.just(Action.create_move("struggle"))


def equal_states(a: Optional[object], b: Optional[object]) -> bool:
    return a == b
