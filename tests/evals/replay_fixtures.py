"""Turns a Showdown battle log into eval positions.

Input is a replay file (the standalone HTML ``arena.replay`` writes, the same file Showdown's "Download replay" button
makes) or a raw protocol log. Output is one ``Turn`` per turn: our side's ``BattleState`` at the start of the turn,
the actions both sides chose, and the material swing. ``replays_to_fixtures.py`` picks cases from these.

What a replay cannot give, and what is done about it (none of it is hidden from the reports):

* Our own unseen Pokémon. A replay lists only Pokémon that came in. Our team is every Pokémon of our side that
  appears anywhere in the battle, with the moves, item and Tera type seen by the end (hindsight, as the bot knew
  them). A Pokémon that never came in is left out, so our bench can be shorter than the real one.
* Moves we never used. A Pokémon with fewer than four moves gets the rest of a sampled random-battle set, marked
  ``sampled``, the same way ``search.opponent_view`` fills the opponent's. This needs an engine with ``sample_sets``.
* Stats and HP. Stats come from base stats and the Random Battle spread (``estimate_stat``). A replay shows HP as
  a percentage for the opponent and sometimes exact for us; both become a share of the estimated HP.
* Opponent information is only what the replay had shown by the start of that turn.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, estimate_stat

STATS = ("hp", "atk", "def", "spa", "spd", "spe")
BOOSTS = ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion")
_FIELD_TERRAINS = {"electricterrain", "grassyterrain", "mistyterrain", "psychicterrain"}
_PIVOTS = {"uturn", "voltswitch", "flipturn", "partingshot", "teleport", "batonpass", "shedtail", "chillyreception"}


def to_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


_GEN = None


def gen_data():
    global _GEN
    if _GEN is None:
        from poke_env.data import GenData

        _GEN = GenData.from_gen(9)
    return _GEN


@dataclass
class Mon:
    name: str  # the nickname in the log, which for a Random Battle is the species
    species: str  # id, for example "garchomp"
    level: int = 100
    hp: float = 1.0
    status: Optional[str] = None
    boosts: Dict[str, int] = field(default_factory=lambda: {b: 0 for b in BOOSTS})
    moves: List[str] = field(default_factory=list)
    item: str = "unknown_item"
    ability: Optional[str] = None
    tera_type: Optional[str] = None
    terastallized: bool = False
    active_turns: int = 0
    fainted: bool = False


@dataclass
class Side:
    team: Dict[str, Mon] = field(default_factory=dict)
    active: Optional[str] = None
    conditions: Dict[str, int] = field(default_factory=dict)
    tera_used: bool = False
    team_size: Optional[int] = None


@dataclass
class Snapshot:
    """The tracked battle at the start of a turn."""

    turn: int
    sides: Dict[str, Side]
    weather: Optional[str]
    terrain: Optional[str]
    trick_room: bool
    last_turn_moves: Tuple[Tuple[str, str, str], ...]  # (side, species, move id), side "p1" or "p2"


@dataclass
class Choice:
    kind: str  # "move" or "switch"
    id: str
    tera: bool = False

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


@dataclass
class ParsedBattle:
    battle_id: str
    players: Dict[str, str]
    winner: Optional[str]  # "p1", "p2" or None
    snapshots: List[Snapshot]
    choices: Dict[Tuple[int, str], Optional[Choice]]  # (turn, side) -> choice, None when unknown (a skipped turn)
    final: Dict[str, Side]  # each side at the end of the log: hindsight for our own team


def log_lines(text: str) -> List[str]:
    """The protocol lines of a replay file, or of a raw log."""
    m = re.search(r'<script type="text/plain" class="battle-log-data">(.*?)</script>', text, re.S)
    body = html.unescape(m.group(1)) if m else text
    return [ln.rstrip("\r").replace("\\/", "/") for ln in body.split("\n")]


def _ident(field_: str) -> Tuple[str, str]:
    """``p1a: Garchomp`` -> ("p1", "Garchomp")."""
    side, _, name = field_.partition(": ")
    return side[:2], name


def _hp(text: str) -> Tuple[Optional[float], Optional[str]]:
    """``78/100 tox`` -> (0.78, "tox"); ``0 fnt`` -> (0.0, None)."""
    parts = text.split(" ")
    if parts[0] in ("0", "0/100") or (len(parts) > 1 and parts[1] == "fnt"):
        return 0.0, None
    status = parts[1] if len(parts) > 1 and parts[1] in ("brn", "par", "slp", "frz", "psn", "tox") else None
    if "/" in parts[0]:
        a, b = parts[0].split("/")
        return (int(a) / int(b) if int(b) else None), status
    return None, status


def _copy_sides(sides: Dict[str, Side]) -> Dict[str, Side]:
    import copy

    return copy.deepcopy(sides)


def parse(text: str, battle_id: str = "replay") -> ParsedBattle:
    lines = log_lines(text)
    sides = {"p1": Side(), "p2": Side()}
    players: Dict[str, str] = {}
    weather = terrain = None
    trick_room = False
    snapshots: List[Snapshot] = []
    choices: Dict[Tuple[int, str], Optional[Choice]] = {}
    winner: Optional[str] = None
    turn = 0
    upkeep_seen = False
    moves_this_turn: List[Tuple[str, str, str]] = []
    last_moves: Tuple[Tuple[str, str, str], ...] = ()
    pending_tera: Dict[str, bool] = {}

    def mon_of(ident: str) -> Optional[Mon]:
        side, name = _ident(ident)
        return sides[side].team.get(name) if side in sides else None

    def set_choice(side: str, choice: Optional[Choice]) -> None:
        if turn and (turn, side) not in choices:
            choices[(turn, side)] = choice

    for line in lines:
        if not line.startswith("|"):
            continue
        f = line.split("|")[1:]
        tag = f[0]
        if tag == "player" and len(f) > 2:
            players[f[1]] = f[2]
        elif tag == "teamsize":
            sides[f[1]].team_size = int(f[2])
        elif tag in ("switch", "drag"):
            side, name = _ident(f[1])
            details = f[2].split(", ")
            level = next((int(d[1:]) for d in details if re.fullmatch(r"L\d+", d)), 100)
            mon = sides[side].team.get(name)
            if mon is None:
                mon = sides[side].team[name] = Mon(name=name, species=to_id(details[0]), level=level)
            elif to_id(details[0]) != mon.species:  # a forme change that came with a switch
                mon.species = to_id(details[0])
            prev = sides[side].active
            if prev and prev in sides[side].team:
                sides[side].team[prev].boosts = {b: 0 for b in BOOSTS}
            sides[side].active = name
            mon.active_turns = 0
            mon.boosts = {b: 0 for b in BOOSTS}
            hp, status = _hp(f[3]) if len(f) > 3 else (None, None)
            if hp is not None:
                mon.hp = hp
            mon.status = status
            if tag == "switch" and not upkeep_seen:
                set_choice(side, Choice("switch", mon.species))
        elif tag == "move":
            side, name = _ident(f[1])
            mon = sides[side].team.get(name)
            move_id = to_id(f[2])
            from_other = any(x.startswith("[from]") for x in f[4:])
            if mon is not None and not from_other and move_id not in ("struggle", "recharge"):
                if move_id not in mon.moves:
                    mon.moves.append(move_id)
                moves_this_turn.append((side, mon.species, move_id))
                set_choice(side, Choice("move", move_id, pending_tera.pop(side, False)))
        elif tag == "cant":
            set_choice(_ident(f[1])[0], None)
        elif tag == "-terastallize":
            side, name = _ident(f[1])
            mon = sides[side].team.get(name)
            if mon is not None:
                mon.terastallized, mon.tera_type = True, f[2].lower()
            sides[side].tera_used = True
            pending_tera[side] = True
        elif tag in ("-damage", "-heal", "-sethp"):
            mon = mon_of(f[1])
            if mon is not None:
                hp, status = _hp(f[2])
                if hp is not None:
                    mon.hp = hp
                if status:
                    mon.status = status
                for extra in f[3:]:
                    m = re.match(r"\[from\] item: (.+)", extra)
                    if m and mon.item == "unknown_item":
                        mon.item = to_id(m.group(1))
        elif tag == "faint":
            mon = mon_of(f[1])
            if mon is not None:
                mon.hp, mon.fainted, mon.status = 0.0, True, None
        elif tag == "-status":
            mon = mon_of(f[1])
            if mon is not None:
                mon.status = f[2]
        elif tag == "-curestatus":
            mon = mon_of(f[1])
            if mon is not None:
                mon.status = None
        elif tag == "-cureteam":
            for m in sides[_ident(f[1])[0]].team.values():
                m.status = None
        elif tag in ("-boost", "-unboost", "-setboost"):
            mon = mon_of(f[1])
            if mon is not None and f[2] in mon.boosts:
                n = int(f[3])
                mon.boosts[f[2]] = n if tag == "-setboost" else mon.boosts[f[2]] + (n if tag == "-boost" else -n)
                mon.boosts[f[2]] = max(-6, min(6, mon.boosts[f[2]]))
        elif tag in ("-clearboost", "-clearallboost", "-clearnegativeboost", "-clearpositiveboost", "-invertboost"):
            targets = [m for s in sides.values() for m in ([s.team[s.active]] if s.active in s.team else [])] \
                if tag == "-clearallboost" else [mon_of(f[1])]
            for mon in targets:
                if mon is None:
                    continue
                for b in BOOSTS:
                    v = mon.boosts[b]
                    if tag in ("-clearboost", "-clearallboost") or (tag == "-clearnegativeboost" and v < 0) \
                            or (tag == "-clearpositiveboost" and v > 0):
                        mon.boosts[b] = 0
                    elif tag == "-invertboost":
                        mon.boosts[b] = -v
        elif tag == "-item":
            mon = mon_of(f[1])
            if mon is not None:
                mon.item = to_id(f[2])
        elif tag == "-enditem":
            mon = mon_of(f[1])
            if mon is not None and mon.item == "unknown_item":
                mon.item = to_id(f[2])  # kept: what it held is what matters to a role's view
        elif tag == "-ability":
            mon = mon_of(f[1])
            if mon is not None:
                mon.ability = to_id(f[2])
        elif tag in ("detailschange", "-formechange"):
            mon = mon_of(f[1])
            if mon is not None and tag == "detailschange":
                mon.species = to_id(f[2].split(", ")[0])
        elif tag == "-weather":
            weather = None if f[1].lower() == "none" else to_id(f[1])
        elif tag == "-fieldstart":
            name = to_id(f[1].replace("move: ", ""))
            if name in _FIELD_TERRAINS:
                terrain = name
            elif name == "trickroom":
                trick_room = True
        elif tag == "-fieldend":
            name = to_id(f[1].replace("move: ", ""))
            if name in _FIELD_TERRAINS:
                terrain = None
            elif name == "trickroom":
                trick_room = False
        elif tag == "-sidestart":
            side = f[1][:2]
            name = to_id(f[2].replace("move: ", ""))
            sides[side].conditions[name] = sides[side].conditions.get(name, 0) + 1
        elif tag == "-sideend":
            sides[f[1][:2]].conditions.pop(to_id(f[2].replace("move: ", "")), None)
        elif tag == "upkeep":
            upkeep_seen = True
        elif tag == "turn":
            for side in sides.values():
                if side.active in side.team:
                    side.team[side.active].active_turns += 1
            last_moves = tuple(moves_this_turn)
            moves_this_turn, pending_tera = [], {}
            turn, upkeep_seen = int(f[1]), False
            snapshots.append(Snapshot(turn, _copy_sides(sides), weather, terrain, trick_room, last_moves))
        elif tag == "win":
            winner = next((s for s, n in players.items() if n == f[1]), None)
    return ParsedBattle(battle_id, players, winner, snapshots, choices, _copy_sides(sides))


# --- positions ---


def _move_info(move_id: str, known: bool) -> Optional[MoveInfo]:
    data = gen_data().moves.get(move_id)
    if data is None:
        return None
    acc = data.get("accuracy", 100)
    status, chance = data.get("status"), 1.0
    sec = data.get("secondary") or {}
    if sec.get("status"):
        status, chance = sec["status"], sec.get("chance", 100) / 100
    pp = data.get("pp", 10)
    return MoveInfo(id=move_id, name=move_id, type=data["type"].lower(), base_power=data.get("basePower", 0) or 0,
                    accuracy=1.0 if acc is True else acc / 100, category=data["category"].lower(),
                    current_pp=pp if known else None, max_pp=pp, priority=data.get("priority", 0),
                    status=status, status_chance=chance)


def _pokemon(mon: Mon, hindsight: Optional[Mon], own: bool) -> Optional[PokemonState]:
    """A ``PokemonState`` from a tracked Pokémon. ``hindsight`` is the same Pokémon at the end of the log: for our
    own side its moves, item and Tera type are used, since the bot knew them."""
    dex = gen_data().pokedex.get(mon.species)
    if dex is None:
        return None
    src = hindsight if (own and hindsight is not None) else mon
    stats = {s: estimate_stat(dex["baseStats"][s], mon.level, s) for s in STATS}
    moves = [mi for mi in (_move_info(m, own) for m in src.moves) if mi is not None]
    tera = src.tera_type or mon.tera_type
    return PokemonState(
        species=mon.species, types=tuple(t.lower() for t in dex["types"]), current_hp=round(mon.hp * stats["hp"]),
        max_hp=stats["hp"], status=mon.status, stats=stats, boosts=dict(mon.boosts), moves=moves,
        ability=src.ability, item=src.item, terastallized=mon.terastallized, tera_type=tera, level=mon.level,
        active_turns=mon.active_turns)


def fill_unknown_moves(team: Sequence[PokemonState], engine: Any) -> None:
    """Gives every Pokémon with fewer than four moves the rest of a sampled random-battle set (marked ``sampled``)."""
    short = [m for m in team if len(m.moves) < 4]
    if not short or engine is None or not hasattr(engine, "sample_sets"):
        return
    for mon, drawn in zip(short, engine.sample_sets(short)):
        have = {m.id for m in mon.moves}
        mon.moves.extend(m for m in drawn.moves if m.id not in have)
        if mon.item == "unknown_item":
            mon.item, mon.item_sampled = drawn.item, True
        if not mon.ability and drawn.ability:
            mon.ability, mon.ability_sampled = drawn.ability, True
        if not mon.tera_type and drawn.tera_type:
            mon.tera_type, mon.tera_sampled = drawn.tera_type, True


def material(side: Side) -> float:
    """HP shares of the Pokémon seen, plus one for each not yet seen."""
    seen = sum(0.0 if m.fainted else m.hp for m in side.team.values())
    return seen + max(0, (side.team_size or len(side.team)) - len(side.team))


def state_for(parsed: ParsedBattle, snap: Snapshot, us: str, engine: Any = None) -> Optional[BattleState]:
    """Our view of the position at the start of ``snap``'s turn, or None when it cannot be built (an unknown species
    or move, a fainted active Pokémon)."""
    them = "p2" if us == "p1" else "p1"
    me, opp = snap.sides[us], snap.sides[them]
    if me.active not in me.team or opp.active not in opp.team:
        return None
    if me.team[me.active].fainted or opp.team[opp.active].fainted:
        return None
    team_names = list(parsed.final[us].team)  # hindsight: everyone of ours who ever came in
    ours: List[PokemonState] = []
    for name in team_names:
        tracked = me.team.get(name) or parsed.final[us].team[name]
        if name not in me.team:  # not in yet at this turn: full health, nothing happened to it
            tracked = Mon(name=name, species=tracked.species, level=tracked.level)
        p = _pokemon(tracked, parsed.final[us].team[name], own=True)
        if p is None:
            return None
        ours.append(p)
    theirs = [_pokemon(m, None, own=False) for m in opp.team.values()]
    if any(p is None for p in theirs):
        return None
    fill_unknown_moves(ours, engine)
    by_name_ours = dict(zip(team_names, ours))
    by_name_theirs = dict(zip(opp.team, theirs))
    active, opp_active = by_name_ours[me.active], by_name_theirs[opp.active]
    if not active.moves:
        return None
    field = BattleField(weather=snap.weather, terrain=snap.terrain, side_conditions=dict(me.conditions),
                        opponent_side_conditions=dict(opp.conditions))
    last = tuple(("us" if s == us else "opp", sp, mv) for s, sp, mv in snap.last_turn_moves)
    return BattleState(
        battle_id=parsed.battle_id, turn_number=snap.turn, active_pokemon=active, team=ours,
        opponent_active=opp_active, opponent_revealed_team=theirs, field=field,
        can_terastallize=not me.tera_used, force_switch=False, opponent_team_size=opp.team_size,
        last_turn_moves=last, trick_room=snap.trick_room)


@dataclass
class Turn:
    turn: int
    state: BattleState
    ours: Optional[Choice]
    theirs: Optional[Choice]
    swing: float  # how much more material we lost than they did this turn (our loss minus theirs)
    opp_can_tera: bool = False  # the opponent had not yet Terastallized at the start of this turn


def turns(parsed: ParsedBattle, us: str, engine: Any = None) -> List[Turn]:
    """Every turn at which both actives are alive and our side's view can be built, with each side's choice."""
    them = "p2" if us == "p1" else "p1"
    out: List[Turn] = []
    for i, snap in enumerate(parsed.snapshots):
        state = state_for(parsed, snap, us, engine)
        if state is None:
            continue
        nxt = parsed.snapshots[i + 1].sides if i + 1 < len(parsed.snapshots) else parsed.final
        swing = (material(snap.sides[us]) - material(nxt[us])) - (material(snap.sides[them]) - material(nxt[them]))
        out.append(Turn(snap.turn, state, parsed.choices.get((snap.turn, us)), parsed.choices.get((snap.turn, them)), swing,
                        not snap.sides[them].tera_used))
    return out
