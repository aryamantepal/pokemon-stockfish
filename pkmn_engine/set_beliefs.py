"""Battle evidence about an opponent's hidden set (#198, opponent-set prediction, step 2).

``SetBeliefs`` reads each decision's state against the previous decision's and the turn's move events
(``state.last_turn_moves``), and writes two kinds of evidence onto the opponent's revealed Pokemon:

* ``item_rules``: items the Pokemon cannot hold, because of what happened. Each rule is one the protocol makes certain,
  stated with the abilities that switch the item off (a rule says nothing about a set with such an ability):
  hazard damage on switch-in rules out Heavy-Duty Boots; a status move rules out Assault Vest; two different moves in
  one stay rule out the Choice items; no end-of-turn heal rules out Leftovers (and Black Sludge on a Poison type);
  an attack that hit with no recoil rules out Life Orb.
* ``damage_obs``: hits between our active and its active, with the observed HP change. ``showdown_sim.js`` plays each
  candidate set (item, ability) against the hit on Showdown's own damage code and drops sets whose damage range
  (any roll, with or without a crit, plus slack for end-of-turn effects) does not contain the observation.

Every rule is conservative: when something could have changed the outcome and the state does not show it (a status
move that may hit first, a move with variable power, an ability the single-battle replay does not model), the turn
gives no evidence. The sampler (``consistentSet`` in showdown_sim.js) uses the evidence as extra constraints and falls
back to the unfiltered draw when nothing fits.

Off by default: the agents turn it on with ``SETPRED_FILTERS=1`` (see ``filters_enabled``).
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from pkmn_engine.state import BattleState, MoveInfo, PokemonState

ENV_FLAG = "SETPRED_FILTERS"


def filters_enabled() -> bool:
    return os.environ.get(ENV_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class ItemRule:
    """``items`` (ids) the Pokemon does not hold, except with one of the abilities in ``unless``."""

    rule: str
    items: Tuple[str, ...]
    unless: Tuple[str, ...] = ()

    def to_json(self) -> Dict[str, Any]:
        return {"rule": self.rule, "items": list(self.items), "unless": list(self.unless)}


@dataclass(frozen=True)
class DamageObs:
    """One hit with its observed HP change, as the JSON ``showdown_sim.js`` replays (see ``SetBeliefs._damage``)."""

    data: Dict[str, Any] = field(compare=False)

    def to_json(self) -> Dict[str, Any]:
        return self.data


BOOTS = ItemRule("boots", ("heavydutyboots",))
ASSAULT_VEST = ItemRule("assault_vest", ("assaultvest",), ("klutz",))
CHOICE = ItemRule("choice", ("choiceband", "choicespecs", "choicescarf"), ("klutz",))
LEFTOVERS = ItemRule("leftovers", ("leftovers",), ("klutz",))
BLACK_SLUDGE = ItemRule("black_sludge", ("blacksludge",), ("klutz",))
LIFE_ORB = ItemRule("life_orb", ("lifeorb",), ("magicguard", "sheerforce", "klutz"))
RULES = ("boots", "assault_vest", "choice", "leftovers", "black_sludge", "life_orb")

# Moves that leave something on the target or user that hurts or heals it later (or whose effect on HP the state does
# not show). A stay that used one is not read for HP evidence.
TAINT = frozenset({
    "leechseed", "curse", "saltcure", "nightmare", "perishsong", "ingrain", "aquaring", "wish", "substitute", "painsplit",
    "healingwish", "lunardance", "firespin", "whirlpool", "sandtomb", "infestation", "magmastorm", "wrap", "bind", "clamp",
    "snaptrap", "thundercage", "yawn", "endeavor", "bellydrum", "healblock", "embargo", "futuresight", "doomdesire",
})
# Moves that change the user's own stats or HP, or heal it, so a turn that has them is not read for the user's HP.
SELF_EFFECT = frozenset({
    "closecombat", "dracometeor", "overheat", "leafstorm", "superpower", "hammerarm", "vcreate", "iceball", "fierydance",
    "poweruppunch", "flamecharge", "trailblaze", "rapidspin", "ancientpower", "silverwind", "scaleshot", "makeitrain",
    "psychoboost", "shellsmash", "clangingscales", "armorcannon", "spinout", "tripleaxel", "burningjealousy",
})
# Attack moves that heal or hurt the user (so net HP after them says little)
DRAIN_RECOIL = frozenset({
    "gigadrain", "drainpunch", "hornleech", "leechlife", "drainingkiss", "oblivionwing", "paraboliccharge", "dreameater",
    "absorb", "megadrain", "matchagotcha", "bravebird", "flareblitz", "doubleedge", "woodhammer", "headsmash",
    "wildcharge", "volttackle", "submission", "takedown", "wavecrash", "headcharge", "highjumpkick", "jumpkick",
    "struggle", "mindblown", "steelbeam", "explosion", "selfdestruct", "mistyexplosion", "chloroblast", "lastresort",
    "shoreup", "synthesis", "recover", "roost", "softboiled", "moonlight", "morningsun", "slackoff", "milkdrink",
    "healorder", "strengthsap", "rest", "junglehealing", "lifedew", "swallow", "wish", "pollenpuff", "floatystrength",
    "uturn", "voltswitch", "flipturn", "partingshot", "teleport", "chillyreception", "batonpass", "shedtail",
})
# Status moves that cost HP for us or them (not read as "a status turn")
DAMAGING_STATUS = TAINT | frozenset({"toxic", "willowisp", "poisonpowder", "stunspore", "thunderwave", "sleeppowder", "spore"})
CHIP_WEATHER = frozenset({"sandstorm", "hail"})
ITEM_MOVES = frozenset({"trick", "switcheroo", "knockoff", "thief", "covet", "corrosivegas", "fling", "bestow", "magicroom"})
PARTLY_TRAPPING = frozenset({"firespin", "whirlpool", "sandtomb", "infestation", "magmastorm", "wrap", "bind", "clamp", "snaptrap", "thundercage"})


def _frac(mon: PokemonState) -> float:
    return mon.current_hp / mon.max_hp if mon.max_hp > 0 else 0.0


@dataclass
class _Stint:
    """A Pokemon's stay in the active slot: the moves it chose in it and whether something HP-changing was used."""

    species: str
    moves: Set[str] = field(default_factory=set)
    tainted: bool = False
    item_moved: bool = False  # an item may have been swapped or knocked off, so its move lock says nothing


@dataclass
class _Snapshot:
    turn: int
    ours: PokemonState
    theirs: PokemonState
    revealed: Dict[str, Tuple[int, int, Optional[str]]]  # species -> (hp, max hp, status) on the opponent's side
    battlefield: Any
    opp_conditions: Dict[str, int]


class SetBeliefs:
    """Collects a battle's evidence per opponent species. Call ``update`` with each decision's state, in order."""

    def __init__(self, max_obs: Optional[int] = None, only: Optional[Set[str]] = None) -> None:
        self.max_obs = max_obs  # keep only the latest hits per Pokemon (each costs a replay and some JSON in every request)
        self.only = only  # for ablations: write only these kinds of evidence (a rule name, or "damage")
        self.reset()

    def reset(self) -> None:
        self.rules: Dict[str, Dict[str, ItemRule]] = {}
        self.obs: Dict[str, List[DamageObs]] = {}
        self.fired: Counter[str] = Counter()  # per rule (and "damage"): evidence emitted
        self.seen: Counter[str] = Counter()  # per rule: situations examined (the rule's conditions held)
        self.moved_items: Set[str] = set()  # species whose item may have been swapped, knocked off or thrown
        self._snap: Optional[_Snapshot] = None
        self._stint: Dict[str, Optional[_Stint]] = {"us": None, "opp": None}

    # -- public ----------------------------------------------------------------------------------------------

    def update(self, state: BattleState) -> None:
        """Reads the turn between the previous decision and this one, then snapshots this one, and writes the evidence
        so far onto the opponent's revealed Pokemon."""
        for mon in state.opponent_revealed_team:
            if mon.item is None or (mon.item == "" and not mon.item_sampled):  # known to hold nothing now: lost, used or swapped
                self.moved_items.add(mon.species)
        if not state.force_switch:
            ours, theirs = state.active_pokemon, state.opponent_active
            prev = self._snap
            if prev is not None and ours is not None and theirs is not None:
                if prev.turn == state.turn_number - 1:
                    self._read_turn(prev, state, ours, theirs)
                else:
                    self._stint = {"us": None, "opp": None}
            self._take(state)
        for mon in state.opponent_revealed_team:
            mon.item_rules = tuple(r for r in self.rules.get(mon.species, {}).values() if self.only is None or r.rule in self.only)
            seen = self.obs.get(mon.species, [])
            keep = self.only is None or "damage" in self.only
            mon.damage_obs = tuple(seen if self.max_obs is None else seen[-self.max_obs:]) if keep else ()

    # -- the turn --------------------------------------------------------------------------------------------

    def _take(self, state: BattleState) -> None:
        ours, theirs = state.active_pokemon, state.opponent_active
        if ours is None or theirs is None:
            self._snap = None
            return
        revealed = {m.species: (m.current_hp, m.max_hp, m.status) for m in state.opponent_revealed_team}
        self._snap = _Snapshot(state.turn_number, copy.deepcopy(ours), copy.deepcopy(theirs), revealed,
                               copy.deepcopy(state.field), dict(state.field.opponent_side_conditions))
        for side, mon in (("us", ours), ("opp", theirs)):
            stint = self._stint[side]
            if stint is None or stint.species != mon.species:
                self._stint[side] = _Stint(mon.species)

    def _fire(self, species: str, rule: ItemRule) -> None:
        if species in self.moved_items:  # its item may be gone or changed: what it did says nothing about the one it had
            return
        if rule.rule not in self.rules.setdefault(species, {}):
            self.rules[species][rule.rule] = rule
            self.fired[rule.rule] += 1

    def _read_turn(self, prev: _Snapshot, now: BattleState, ours: PokemonState, theirs: PokemonState) -> None:
        moves = [(side, who, mv) for side, who, mv in now.last_turn_moves]
        opp_p, opp_c, us_p, us_c = prev.theirs, theirs, prev.ours, ours
        same_opp = opp_p.species == opp_c.species
        same_us = us_p.species == us_c.species
        known = {"us": {m.species: m for m in now.team}, "opp": {m.species: m for m in now.opponent_revealed_team}}

        def info(side: str, who: str, mv: str) -> Optional[MoveInfo]:
            mon = known[side].get(who)
            return None if mon is None else next((m for m in mon.moves if m.id == mv), None)

        # stints: add this turn's moves to the stay the Pokemon was in at the last decision
        stint = {s: self._stint[s] for s in ("us", "opp")}
        for side, who, mv in moves:
            st = stint[side]
            if st is not None and st.species == (opp_p.species if side == "opp" else us_p.species) == who:
                st.moves.add(mv)
            for s in stint.values():
                if s is not None:
                    s.tainted = s.tainted or mv in TAINT or mv in PARTLY_TRAPPING
                    s.item_moved = s.item_moved or mv in ITEM_MOVES
        if any(mv in ITEM_MOVES for _, _, mv in moves):
            self.moved_items.update({opp_p.species, us_p.species, *(who for _, who, _ in moves)})
        opp_stint = stint["opp"]
        opp_moves = [(who, mv) for side, who, mv in moves if side == "opp"]
        us_moves = [(who, mv) for side, who, mv in moves if side == "us"]

        # Assault Vest: it chose a status move
        for who, mv in opp_moves:
            m = info("opp", who, mv)
            if m is not None and m.category == "status":
                self.seen["assault_vest"] += 1
                self._fire(who, ASSAULT_VEST)

        # Choice item: two different moves in one stay
        if opp_stint is not None and opp_stint.species == opp_p.species and not opp_stint.item_moved and opp_p.species not in self.moved_items:
            chosen = {mv for mv in opp_stint.moves if mv != "struggle"}
            if len(chosen) >= 2:
                self.seen["choice"] += 1
                self._fire(opp_p.species, CHOICE)

        # the hazard rule: a Pokemon that came in and lost HP with nothing else to blame
        if not same_opp:
            self._boots(prev, now, opp_c, us_moves, opp_p, info)

        if same_opp:
            self._heal(prev, now, opp_p, opp_c, us_moves, opp_moves, info)
            self._life_orb(prev, now, opp_p, opp_c, us_p, us_c, same_us, us_moves, opp_moves, info)
            if same_us:
                self._damage(prev, now, opp_p, opp_c, us_p, us_c, us_moves, opp_moves, opp_stint, stint["us"], info)

        # next turn's stays
        for side, cur, was in (("us", us_c, us_p), ("opp", opp_c, opp_p)):
            if cur.species != was.species or cur.is_fainted:
                self._stint[side] = _Stint(cur.species)

    # -- item rules ------------------------------------------------------------------------------------------

    def _no_damage_from_us(self, us_moves: List[Tuple[str, str]], info: Any) -> bool:
        """We used no move, or only status moves that do not hurt or leave anything hurting the target."""
        for who, mv in us_moves:
            m = info("us", who, mv)
            if m is None or m.category != "status" or mv in DAMAGING_STATUS:
                return False
        return True

    def _boots(self, prev: _Snapshot, now: BattleState, mon: PokemonState, us_moves: List[Tuple[str, str]],
               opp_p: PokemonState, info: Any) -> None:
        hazards = {"stealthrock", "spikes", "toxicspikes", "stickyweb"} & set(prev.opp_conditions)
        if not hazards or not ({"stealthrock", "spikes"} & hazards):
            return
        before = prev.revealed.get(mon.species)
        hp_before, max_before, status_before = before if before is not None else (mon.max_hp, mon.max_hp, None)
        if status_before is not None or mon.status is not None or max_before <= 0 or mon.is_fainted:
            return
        fainted_replacement = any(m.species == opp_p.species and m.is_fainted for m in now.opponent_revealed_team)
        weather = {prev.battlefield.weather, now.field.weather}
        if weather & CHIP_WEATHER:
            return
        if not (fainted_replacement or self._no_damage_from_us(us_moves, info)):
            return
        self.seen["boots"] += 1
        if mon.current_hp / mon.max_hp < hp_before / max_before - 1e-9:
            self._fire(mon.species, BOOTS)

    def _heal(self, prev: _Snapshot, now: BattleState, opp_p: PokemonState, opp_c: PokemonState,
              us_moves: List[Tuple[str, str]], opp_moves: List[Tuple[str, str]], info: Any) -> None:
        """Nothing hurt it and it had HP to heal, and its HP did not rise at the end of the turn."""
        if opp_p.status or opp_c.status or opp_c.is_fainted or opp_p.current_hp >= opp_p.max_hp or opp_p.current_hp <= 0:
            return
        if {prev.battlefield.weather, now.field.weather} & CHIP_WEATHER or now.field.terrain == "grassyterrain":
            return
        stint = self._stint["opp"]
        if stint is None or stint.tainted or not self._no_damage_from_us(us_moves, info):
            return
        for who, mv in opp_moves:
            m = info("opp", who, mv)
            if m is None or m.category != "status" or mv in DAMAGING_STATUS or mv in DRAIN_RECOIL:
                return
        if opp_c.current_hp > opp_p.current_hp:
            return
        self.seen["leftovers"] += 1
        self._fire(opp_p.species, LEFTOVERS)
        if "poison" in opp_c.effective_types and not opp_c.terastallized:
            self.seen["black_sludge"] += 1
            self._fire(opp_p.species, BLACK_SLUDGE)

    def _hit_us(self, prev: _Snapshot, now: BattleState, us_p: PokemonState, us_c: PokemonState,
                us_moves: List[Tuple[str, str]], info: Any) -> bool:
        """Our active lost HP and nothing but the opponent's attack explains it."""
        if us_p.status or us_c.status or us_c.is_fainted or us_c.current_hp >= us_p.current_hp:
            return False
        if {prev.battlefield.weather, now.field.weather} & CHIP_WEATHER:
            return False
        if (us_p.item or "") in ("lifeorb", "rockyhelmet"):
            for who, mv in us_moves:
                m = info("us", who, mv)
                if m is None or m.category != "status":
                    return False
        for who, mv in us_moves:
            if mv in DRAIN_RECOIL or mv in TAINT:
                return False
        stint = self._stint["us"]
        return stint is not None and not stint.tainted

    def _life_orb(self, prev: _Snapshot, now: BattleState, opp_p: PokemonState, opp_c: PokemonState,
                  us_p: PokemonState, us_c: PokemonState, same_us: bool, us_moves: List[Tuple[str, str]],
                  opp_moves: List[Tuple[str, str]], info: Any) -> None:
        if not same_us or len(opp_moves) != 1 or opp_c.is_fainted:
            return
        who, mv = opp_moves[0]
        m = info("opp", who, mv)
        if m is None or m.category == "status" or mv in DRAIN_RECOIL or mv in SELF_EFFECT or mv in TAINT:
            return
        stint = self._stint["opp"]
        if stint is None or stint.tainted or now.field.terrain == "grassyterrain":
            return
        if not self._hit_us(prev, now, us_p, us_c, us_moves, info):
            return
        self.seen["life_orb"] += 1
        if opp_c.current_hp >= opp_p.current_hp:
            self._fire(opp_p.species, LIFE_ORB)

    # -- damage ----------------------------------------------------------------------------------------------

    def _damage(self, prev: _Snapshot, now: BattleState, opp_p: PokemonState, opp_c: PokemonState,
                us_p: PokemonState, us_c: PokemonState, us_moves: List[Tuple[str, str]],
                opp_moves: List[Tuple[str, str]], opp_stint: Optional[_Stint], us_stint: Optional[_Stint],
                info: Any) -> None:
        if len(us_moves) > 1 or len(opp_moves) > 1:
            return
        if opp_stint is None or us_stint is None or opp_stint.tainted or us_stint.tainted:
            return
        if {prev.battlefield.weather, now.field.weather} - {None, prev.battlefield.weather}:
            return
        if {prev.battlefield.terrain, now.field.terrain} - {None, prev.battlefield.terrain}:
            return
        # who hits whom: (attacker, defender, role of the opponent's Pokemon)
        for att_side, def_side in (("us", "opp"), ("opp", "us")):
            mine = us_moves if att_side == "us" else opp_moves
            other = opp_moves if att_side == "us" else us_moves
            if len(mine) != 1:
                continue
            who, mv = mine[0]
            m = info(att_side, who, mv)
            if m is None or m.category == "status" or m.base_power <= 0 or mv in DRAIN_RECOIL or mv in TAINT:
                continue
            if other:
                ow, omv = other[0]
                om = info(def_side, ow, omv)
                # the target's own move must not change its HP or stats, and must be a plain attack (or none)
                if om is None or om.category == "status" or omv in DRAIN_RECOIL or omv in SELF_EFFECT or omv in TAINT:
                    continue
            att_p, att_c = (us_p, us_c) if att_side == "us" else (opp_p, opp_c)
            def_p, def_c = (opp_p, opp_c) if att_side == "us" else (us_p, us_c)
            if att_c.is_fainted or def_c.is_fainted or def_p.current_hp <= 0:
                continue
            if att_p.boosts != att_c.boosts and mv not in SELF_EFFECT:
                continue
            their_hit = att_side == "us" and bool(other) and self._hit_us(prev, now, us_p, us_c, us_moves, info)
            self._record_hit(prev, now, att_side, att_p, att_c, def_p, def_c, mv, bool(other), their_hit)

    def _record_hit(self, prev: _Snapshot, now: BattleState, att_side: str, att_p: PokemonState, att_c: PokemonState,
                    def_p: PokemonState, def_c: PokemonState, move: str, def_attacked: bool,
                    their_attack_hit: bool) -> None:
        # the observed change, as a share of the defender's max HP
        if def_p.max_hp <= 0 or def_c.current_hp <= 1 or "tox" in (def_p.status, def_c.status):
            return
        drop = (def_p.current_hp - def_c.current_hp) / def_p.max_hp
        base_high = 0.0
        if {prev.battlefield.weather, now.field.weather} & CHIP_WEATHER:
            base_high += 1 / 16
        if def_p.status in ("brn", "psn") or def_c.status in ("brn", "psn"):
            base_high += 1 / 8
        chip = base_high + (0.1 if def_attacked else 0.0)
        quant = 0.01 if att_side == "us" else 0.0  # the opponent's HP reaches us as a percentage
        if drop <= chip + quant + 0.01:
            return  # a miss, a block or end-of-turn chip could explain it
        opp_p, opp_c = (def_p, def_c) if att_side == "us" else (att_p, att_c)
        us_p, us_c = (att_p, att_c) if att_side == "us" else (def_p, def_c)
        if (opp_c.terastallized and not opp_c.tera_type) or opp_p.species in self.moved_items:
            return
        low = 1 / 16 if prev.battlefield.terrain == "grassyterrain" else 0.0
        data = {
            "role": "def" if att_side == "us" else "atk",
            "move": move,
            "ours": _mon_json(us_p, us_c),
            "theirs": _mon_json(opp_p, opp_c),
            "field": {"weather": prev.battlefield.weather, "terrain": prev.battlefield.terrain},
            "conds": [dict(prev.battlefield.side_conditions), dict(prev.opp_conditions)],
            "drop": round(drop, 6),
            "hpBefore": round(def_p.current_hp / def_p.max_hp, 6),
            "quant": quant,
            "lowSlack": low,
            "highSlack": base_high,
            "yAttacked": def_attacked,
            "yHit": their_attack_hit,
        }
        data["key"] = hashlib.sha1(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()[:16]
        species = opp_p.species
        self.obs.setdefault(species, []).append(DamageObs(data))
        self.fired["damage"] += 1


def _mon_json(at_start: PokemonState, after: PokemonState) -> Dict[str, Any]:
    """A Pokemon as the damage replay builds it: its HP, boosts and status from the start of the turn, its Tera state
    from the end (a Pokemon Terastallizes before it moves), and HP on the scale of its stats."""
    hp_stat = at_start.stats.get("hp", at_start.max_hp)
    maxhp = hp_stat if at_start.max_hp == 100 and hp_stat != 100 else at_start.max_hp
    hp = round(at_start.current_hp / at_start.max_hp * maxhp) if maxhp != at_start.max_hp else at_start.current_hp
    return {
        "species": at_start.species, "level": at_start.level, "hp": max(1, hp), "maxhp": maxhp,
        "stats": dict(at_start.stats), "status": at_start.status, "statusTurns": 0, "boosts": dict(at_start.boosts),
        "activeTurns": at_start.active_turns, "protectCounter": 0, "terastallized": after.terastallized,
        "teraType": after.tera_type or at_start.tera_type, "moves": [{"id": m.id, "pp": None} for m in at_start.moves],
        "ability": at_start.ability, "item": at_start.item if at_start.item and at_start.item != "unknown_item" else "",
    }


def clear_evidence(mon: PokemonState) -> PokemonState:
    """A copy of ``mon`` without the evidence (for a baseline draw)."""
    return dataclasses.replace(mon, item_rules=(), damage_obs=())
