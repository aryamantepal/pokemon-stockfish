"""The tiny policy's state encoder (#171): a ``BattleState`` as one fixed-size float32 vector.

The vector is 17 entity tokens' worth of inputs laid end to end. Categorical inputs are token ids stored as floats
(exact below 2**24); the model reads them back with ``.long()`` and looks them up in its embedding tables.

Tokens: 0 is the field, 1-6 our Pokémon (1 is the active one, 2-6 the bench in switch-slot order, so token ``2 + j``
is switch slot ``j``), 7-12 the opponent's (7 is the active one, then the rest of the revealed team in the order
seen, then one placeholder per Pokémon not seen yet), and 13-16 the active Pokémon's four move slots (``actions.py``).

Segments, in order (``SEGMENTS`` holds the shapes):

- ``global`` (70): turn / 50; can Terastallize; forced switch; Trick Room; weather one-hot (none, sun, rain, sand,
  snow, harsh sun, heavy rain, strong winds, other); terrain one-hot (none, electric, grassy, misty, psychic, other);
  each side's conditions, ours then the opponent's: Stealth Rock, Spikes layers / 3, Toxic Spikes layers / 2, Sticky
  Web, and for Reflect, Light Screen, Aurora Veil, Tailwind, Safeguard and Mist whether it is up and its turns so far
  / 8; our Pokémon left / 6; the opponent's left / 6 (unseen ones count as left); the opponent's seen / 6; its team
  size / 6; whether each side has Terastallized; the 13-slot legal mask.
- ``mon_ids`` (12 x 6): species, item, ability, Tera type, first type, second type.
- ``mon_feats`` (12 x 30): present; an unseen placeholder; active; not fainted; HP fraction; status one-hot (brn, frz,
  par, psn, slp, tox); status turns / 4 (sleep turns or the Toxic counter); the seven boosts / 6; level / 100; the six
  stats / 500 (the opponent's are estimates from base stats and level); Terastallized; turns out / 5; Protect streak
  / 3; ours.
- ``move_ids`` (12 x 4 x 2) and ``move_feats`` (12 x 4 x 13): each Pokémon's known moves (all four of ours, the
  opponent's revealed ones), as move id and move type, then: present; its data is known; base power / 150; accuracy;
  category one-hot (physical, special, status); PP left as a fraction; priority / 5; STAB; type effectiveness against
  the other side's active Pokémon as log2 / 2; that Pokémon is immune; legal now (0 here).
- ``act_ids`` (4 x 2) and ``act_feats`` (4 x 13): the four move slots, in the same form, with legal set from the mask.

Unknown things use the tables' ``<unknown>`` token (an opponent's unrevealed item, ability or Tera type), empty slots
use ``<none>``, and a Pokémon known to hold no item uses ``<noitem>``.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import numpy.typing as npt

from agents.tinypolicy.actions import N_MOVES, N_SLOTS, Slots, slots
from agents.tinypolicy.vocab import NO_ITEM_ID, NONE_ID, UNKNOWN_ID, Vocabs
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

ENCODER_VERSION = 1

N_SIDE = 6
N_MON = 2 * N_SIDE
N_TOKENS = 1 + N_MON + N_MOVES
OWN_TOKEN, OPP_TOKEN, ACT_TOKEN = 1, 1 + N_SIDE, 1 + N_MON  # first token of each group

STATUSES = ("brn", "frz", "par", "psn", "slp", "tox")
BOOSTS = ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion")
STATS = ("hp", "atk", "def", "spa", "spd", "spe")
CATEGORIES = ("physical", "special", "status")
WEATHERS = ("sunnyday", "raindance", "sandstorm", "snowscape", "desolateland", "primordialsea", "deltastream")
WEATHER_ALIASES = {"sun": "sunnyday", "rain": "raindance", "sand": "sandstorm", "snow": "snowscape", "hail": "snowscape"}
TERRAINS = ("electricterrain", "grassyterrain", "mistyterrain", "psychicterrain")
HAZARDS = (("stealthrock", 1), ("spikes", 3), ("toxicspikes", 2), ("stickyweb", 1))  # condition, most layers
LAYERED = {"spikes", "toxicspikes"}  # poke-env counts their layers; for the others it keeps the turn they started
TIMED = ("reflect", "lightscreen", "auroraveil", "tailwind", "safeguard", "mist")

SIDE_FEATS = len(HAZARDS) + 2 * len(TIMED)
GLOBAL_FEATS = 4 + (len(WEATHERS) + 2) + (len(TERRAINS) + 2) + 2 * SIDE_FEATS + 6 + N_SLOTS
MON_IDS = 6
MON_FEATS = 5 + len(STATUSES) + 1 + len(BOOSTS) + 1 + len(STATS) + 4
MOVE_IDS = 2
MOVE_FEATS = 13

SEGMENTS: Dict[str, Tuple[int, ...]] = {
    "global": (GLOBAL_FEATS,),
    "mon_ids": (N_MON, MON_IDS),
    "mon_feats": (N_MON, MON_FEATS),
    "move_ids": (N_MON, N_MOVES, MOVE_IDS),
    "move_feats": (N_MON, N_MOVES, MOVE_FEATS),
    "act_ids": (N_MOVES, MOVE_IDS),
    "act_feats": (N_MOVES, MOVE_FEATS),
}


def _offsets() -> Dict[str, Tuple[int, int]]:
    out: Dict[str, Tuple[int, int]] = {}
    start = 0
    for name, shape in SEGMENTS.items():
        size = math.prod(shape)
        out[name] = (start, start + size)
        start += size
    return out


OFFSETS = _offsets()
INPUT_DIM = max(end for _, end in OFFSETS.values())
MASK_START = OFFSETS["global"][0] + GLOBAL_FEATS - N_SLOTS  # the legal mask ends the global segment

FloatArray = npt.NDArray[np.float32]


def layout() -> Dict[str, object]:
    """What a checkpoint records about the encoder, to refuse a model built for another layout."""
    return {"version": ENCODER_VERSION, "input_dim": INPUT_DIM, "segments": {k: list(v) for k, v in SEGMENTS.items()}}


def _weather(name: Optional[str]) -> int:
    if not name:
        return 0
    name = name.lower()
    name = WEATHER_ALIASES.get(name, name)
    return 1 + WEATHERS.index(name) if name in WEATHERS else len(WEATHERS) + 1


def _terrain(name: Optional[str]) -> int:
    if not name:
        return 0
    name = name.lower()
    if not name.endswith("terrain"):
        name += "terrain"
    return 1 + TERRAINS.index(name) if name in TERRAINS else len(TERRAINS) + 1


def _side(conditions: Dict[str, int], turn: int) -> List[float]:
    out: List[float] = []
    for name, most in HAZARDS:
        value = conditions.get(name)
        if value is None:
            out.append(0.0)
        elif name in LAYERED:
            out.append(min(max(value, 1), most) / most)
        else:
            out.append(1.0)
    for name in TIMED:
        value = conditions.get(name)
        out += [0.0, 0.0] if value is None else [1.0, min(max(turn - value, 0), 8) / 8]
    return out


def _clip(x: float, low: float = -2.0, high: float = 2.0) -> float:
    return min(max(x, low), high)


class _Unseen(PokemonState):
    """The placeholder for an opponent Pokémon not seen yet."""


_UNSEEN = _Unseen(species="", types=(), current_hp=1, max_hp=1)


class Encoder:
    """Encodes states with one set of token tables (the training data's, or a checkpoint's)."""

    def __init__(self, vocabs: Vocabs):
        self.vocabs = vocabs

    def encode(self, state: BattleState) -> FloatArray:
        return self.encode_with_slots(state)[0]

    def encode_with_slots(self, state: BattleState) -> Tuple[FloatArray, Slots]:
        """The vector, and the action space it was built with (the agent maps the argmax back with it)."""
        space = slots(state)
        x = np.zeros(INPUT_DIM, dtype=np.float32)
        views = {name: x[a:b].reshape(SEGMENTS[name]) for name, (a, b) in OFFSETS.items()}

        ours = [state.active_pokemon, *space.bench]
        theirs = self._opponents(state)
        x[OFFSETS["global"][0]:OFFSETS["global"][1]] = self._global(state, space, theirs)
        for i, (mon, own) in enumerate([*((m, True) for m in ours), *((m, False) for m in theirs)]):
            if mon is None:
                continue
            target = state.opponent_active if own else state.active_pokemon
            if mon is _UNSEEN:
                views["mon_ids"][i] = [UNKNOWN_ID] * MON_IDS
                views["mon_feats"][i, :5] = [1.0, 1.0, 0.0, 1.0, 1.0]
                continue
            active = mon is (state.active_pokemon if own else state.opponent_active)
            views["mon_ids"][i] = self._mon_ids(mon, own)
            views["mon_feats"][i] = self._mon_feats(mon, own, active)
            for k, move in enumerate(mon.moves[:N_MOVES]):
                views["move_ids"][i, k] = self._move_ids(move.id, move)
                views["move_feats"][i, k] = self._move_feats(move, mon, target, legal=False)

        active_moves = {m.id: m for m in state.active_pokemon.moves} if state.active_pokemon else {}
        for k, mid in enumerate(space.moves):
            if mid is None:
                continue
            info = active_moves.get(mid)
            views["act_ids"][k] = self._move_ids(mid, info)
            views["act_feats"][k] = self._move_feats(
                info, state.active_pokemon, state.opponent_active, legal=bool(space.mask[k]),
            )
        return x, space

    # --- pieces ----------------------------------------------------------------------------------------

    @staticmethod
    def _opponents(state: BattleState) -> List[Optional[PokemonState]]:
        """The opponent's six slots: active first, then the rest seen, then unseen placeholders, then empty."""
        active = state.opponent_active
        mons: List[Optional[PokemonState]] = [active] if active is not None else []
        mons += [p for p in state.opponent_revealed_team if p is not active]
        size = state.opponent_team_size or len(mons)
        mons += [_UNSEEN] * max(0, min(size, N_SIDE) - len(mons))
        return (mons + [None] * N_SIDE)[:N_SIDE]

    def _global(self, state: BattleState, space: Slots, theirs: Sequence[Optional[PokemonState]]) -> FloatArray:
        f: BattleField = state.field
        turn = state.turn_number
        g: List[float] = [_clip(turn / 50, 0.0), float(state.can_terastallize), float(state.force_switch), float(state.trick_room)]
        weather = [0.0] * (len(WEATHERS) + 2)
        weather[_weather(f.weather)] = 1.0
        terrain = [0.0] * (len(TERRAINS) + 2)
        terrain[_terrain(f.terrain)] = 1.0
        g += weather + terrain + _side(f.side_conditions, turn) + _side(f.opponent_side_conditions, turn)
        opp_left = sum(1 for p in theirs if p is not None and (p is _UNSEEN or not p.is_fainted))
        seen = [p for p in theirs if p is not None and p is not _UNSEEN]
        g += [
            sum(1 for p in state.team if not p.is_fainted) / N_SIDE,
            opp_left / N_SIDE,
            len(seen) / N_SIDE,
            (state.opponent_team_size or len(seen)) / N_SIDE,
            float(any(p.terastallized for p in state.team)),
            float(any(p.terastallized for p in state.opponent_revealed_team)),
        ]
        g += [float(v) for v in space.mask]
        return np.asarray(g, dtype=np.float32)

    def _mon_ids(self, mon: PokemonState, own: bool) -> List[int]:
        v = self.vocabs
        if mon.item is None or mon.item == "":
            item = NO_ITEM_ID
        elif mon.item == "unknown_item" or (mon.item_sampled and not own):
            item = UNKNOWN_ID
        else:
            item = v.items.id(mon.item)
        ability = UNKNOWN_ID if mon.ability is None or (mon.ability_sampled and not own) else v.abilities.id(mon.ability)
        tera = UNKNOWN_ID if mon.tera_type is None or (mon.tera_sampled and not own) else v.types.id(mon.tera_type.lower())
        types = [v.types.id(t.lower()) for t in mon.types[:2]]
        types += [NONE_ID] * (2 - len(types))
        return [v.species.id(mon.species), item, ability, tera, *types]

    @staticmethod
    def _mon_feats(mon: PokemonState, own: bool, active: bool) -> List[float]:
        status = [float(mon.status == s) for s in STATUSES]
        boosts = [mon.boosts.get(b, 0) / 6 for b in BOOSTS]
        stats = [_clip(mon.stats.get(s, 0) / 500, 0.0) for s in STATS]
        return [
            1.0, 0.0, float(active), float(not mon.is_fainted), mon.hp_fraction,
            *status, min(mon.status_turns, 4) / 4,
            *boosts, mon.level / 100, *stats,
            float(mon.terastallized), min(mon.active_turns, 5) / 5, min(mon.protect_counter, 3) / 3, float(own),
        ]

    def _move_ids(self, move_id: str, info: Optional[MoveInfo]) -> List[int]:
        move_type = self.vocabs.types.id(info.type.lower()) if info is not None and info.type else UNKNOWN_ID
        return [self.vocabs.moves.id(move_id), move_type]

    @staticmethod
    def _move_feats(info: Optional[MoveInfo], user: Optional[PokemonState], target: Optional[PokemonState],
                    legal: bool) -> List[float]:
        if info is None:
            return [1.0, 0.0] + [0.0] * (MOVE_FEATS - 3) + [float(legal)]
        category = [float(info.category == c) for c in CATEGORIES]
        pp = 1.0 if info.current_pp is None or info.max_pp <= 0 else _clip(info.current_pp / info.max_pp, 0.0, 1.0)
        move_type = info.type.lower() if info.type else ""
        stab = float(user is not None and move_type in user.effective_types)
        effect, immune = 0.0, 0.0
        if target is not None and move_type and info.category != "status":
            mult = get_type_multiplier(move_type, target.effective_types)
            if mult == 0:
                effect, immune = -1.0, 1.0
            else:
                effect = _clip(math.log2(mult) / 2, -1.0, 1.0)
        return [
            1.0, 1.0, _clip(info.base_power / 150, 0.0), float(info.accuracy), *category, pp,
            _clip(info.priority / 5, -1.0, 1.0), stab, effect, immune, float(legal),
        ]


def split(x: FloatArray) -> Dict[str, FloatArray]:
    """A vector's segments, shaped (for inspection and tests)."""
    return {name: x[a:b].reshape(SEGMENTS[name]) for name, (a, b) in OFFSETS.items()}
