"""Hand-built positions for the weaknesses AGENTS.md lists for LLM agents: over-switching, ignoring a setup sweeper
(#158), and stall or chip-damage blind spots.

Each position is small and fully specified (no unseen opponent Pokémon, no Terastallization), so the agreed right
answer follows from the damage calculator and the speeds, and ``validate()`` checks that instead of trusting a
comment. The right answers are the maintainer's to overrule: each case says how sure I am (``confidence``) and why.
``build_fixtures.py truth`` also plays Showdown playouts from the propose positions; where those disagree with the
agreed answer, the cases say so in the README rather than hiding it.
"""

from __future__ import annotations

import copy
from typing import Dict, List, Optional, Tuple

from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

# id: (type, base power, accuracy, category)
MOVES: Dict[str, Tuple[str, int, float, str]] = {
    "earthquake": ("ground", 100, 1.0, "physical"),
    "outrage": ("dragon", 120, 1.0, "physical"),
    "extremespeed": ("normal", 80, 1.0, "physical"),
    "stoneedge": ("rock", 100, 0.8, "physical"),
    "crunch": ("dark", 80, 1.0, "physical"),
    "waterfall": ("water", 80, 1.0, "physical"),
    "icebeam": ("ice", 90, 1.0, "special"),
    "scald": ("water", 80, 1.0, "special"),
    "psychic": ("psychic", 90, 1.0, "special"),
    "shadowball": ("ghost", 80, 1.0, "special"),
    "sludgebomb": ("poison", 90, 1.0, "special"),
    "moonblast": ("fairy", 95, 1.0, "special"),
    "flamethrower": ("fire", 90, 1.0, "special"),
    "thunderbolt": ("electric", 90, 1.0, "special"),
    "bravebird": ("flying", 120, 1.0, "physical"),
    "swordsdance": ("normal", 0, 1.0, "status"),
    "dragondance": ("dragon", 0, 1.0, "status"),
    "nastyplot": ("dark", 0, 1.0, "status"),
    "toxic": ("poison", 0, 0.9, "status"),
    "recover": ("normal", 0, 1.0, "status"),
    "softboiled": ("normal", 0, 1.0, "status"),
    "roost": ("flying", 0, 1.0, "status"),
    "stealthrock": ("rock", 0, 1.0, "status"),
}
STATUS_EFFECT = {"toxic": "tox"}


def move(move_id: str) -> MoveInfo:
    kind, power, accuracy, category = MOVES[move_id]
    return MoveInfo(id=move_id, name=move_id, type=kind, base_power=power, accuracy=accuracy, category=category,
                    current_pp=16, max_pp=16, status=STATUS_EFFECT.get(move_id))


def mk(species: str, types: Tuple[str, ...], stats: Dict[str, int], moves: List[str], hp: Optional[int] = None,
       boosts: Optional[Dict[str, int]] = None, status: Optional[str] = None, item: str = "leftovers") -> PokemonState:
    """A level 80 Pokémon with the given stats. ``stats["hp"]`` is its full HP; ``hp`` is what it has left."""
    mon = PokemonState(
        species=species, types=types, current_hp=stats["hp"] if hp is None else hp, max_hp=stats["hp"], level=80,
        stats=dict(stats), moves=[move(m) for m in moves], item=item, ability="pressure", tera_type=types[0],
        status=status, active_turns=2,
    )
    if boosts:
        mon.boosts.update(boosts)
    return mon


def views(team1: List[PokemonState], team2: List[PokemonState], field: Optional[BattleField] = None,
          turn: int = 6, battle: str = "kf") -> Tuple[BattleState, BattleState]:
    """Both sides' views of the same position. The first Pokémon in each list is active."""
    field = field or BattleField()
    mirrored = BattleField(field.weather, field.terrain, dict(field.opponent_side_conditions), dict(field.side_conditions))
    s1 = BattleState(f"{battle}", turn, team1[0], team1, team2[0], team2, field)
    s2 = BattleState(f"{battle}", turn, team2[0], team2, team1[0], team1, mirrored)
    return copy.deepcopy(s1), copy.deepcopy(s2)


# --- species used below (stats are for level 80, near the random-battle values) ---

def garchomp(**kw):
    return mk("garchomp", ("dragon", "ground"), {"hp": 330, "atk": 300, "def": 220, "spa": 160, "spd": 200, "spe": 270},
              kw.pop("moves", ["earthquake", "outrage", "stoneedge", "swordsdance"]), **kw)


def tyranitar(**kw):
    return mk("tyranitar", ("rock", "dark"), {"hp": 340, "atk": 290, "def": 250, "spa": 230, "spd": 240, "spe": 170},
              kw.pop("moves", ["stoneedge", "crunch", "icebeam"]), **kw)


def corviknight(**kw):
    return mk("corviknight", ("flying", "steel"), {"hp": 340, "atk": 230, "def": 300, "spa": 140, "spd": 230, "spe": 170},
              kw.pop("moves", ["bravebird", "roost"]), **kw)


def toxapex(**kw):
    return mk("toxapex", ("water", "poison"), {"hp": 280, "atk": 150, "def": 360, "spa": 150, "spd": 330, "spe": 80},
              kw.pop("moves", ["scald", "toxic", "recover"]), **kw)


def gengar(**kw):
    return mk("gengar", ("ghost", "poison"), {"hp": 260, "atk": 160, "def": 150, "spa": 340, "spd": 180, "spe": 300},
              kw.pop("moves", ["shadowball", "sludgebomb", "thunderbolt"]), **kw)


def alakazam(**kw):
    return mk("alakazam", ("psychic",), {"hp": 250, "atk": 120, "def": 140, "spa": 350, "spd": 220, "spe": 330},
              kw.pop("moves", ["psychic", "shadowball"]), **kw)


def gyarados(**kw):
    return mk("gyarados", ("water", "flying"), {"hp": 340, "atk": 300, "def": 220, "spa": 150, "spd": 230, "spe": 220},
              kw.pop("moves", ["waterfall", "dragondance", "stoneedge", "bravebird"]), **kw)


def slowbro(**kw):
    return mk("slowbro", ("water", "psychic"), {"hp": 350, "atk": 160, "def": 300, "spa": 200, "spd": 250, "spe": 70},
              kw.pop("moves", ["scald", "psychic"]), **kw)


def dragonite(**kw):
    return mk("dragonite", ("dragon", "flying"), {"hp": 340, "atk": 310, "def": 230, "spa": 220, "spd": 240, "spe": 200},
              kw.pop("moves", ["outrage", "dragondance", "extremespeed", "earthquake"]), **kw)


def blissey(**kw):
    return mk("blissey", ("normal",), {"hp": 650, "atk": 60, "def": 70, "spa": 190, "spd": 330, "spe": 130},
              kw.pop("moves", ["softboiled", "flamethrower"]), **kw)


def clefable(**kw):
    return mk("clefable", ("fairy",), {"hp": 340, "atk": 200, "def": 230, "spa": 240, "spd": 260, "spe": 150},
              kw.pop("moves", ["moonblast", "toxic", "flamethrower"]), **kw)


def milotic(**kw):
    return mk("milotic", ("water",), {"hp": 340, "atk": 150, "def": 240, "spa": 240, "spd": 280, "spe": 170},
              kw.pop("moves", ["scald", "recover"]), **kw)


def _filler(name: str, types=("normal",)) -> PokemonState:
    return mk(name, types, {"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": 150}, ["extremespeed"])


# --- propose cases ---


def propose_cases() -> List[dict]:
    cases = []

    s1, s2 = views([garchomp(), corviknight(), toxapex()], [tyranitar(hp=90)])
    cases.append(dict(
        id="kf-overswitch-ko", state=s1, opp_state=s2,
        truth=dict(tag="known-failures", role="propose", failure="over-switching", mode="first",
                   right=["move:earthquake"], confidence="high",
                   rationale="Garchomp outspeeds the 90 HP Tyranitar and Earthquake KOs it, so a switch only gives a free turn. "
                             "Corviknight (immune to Earthquake) is the tempting safe switch.")))

    s1, s2 = views([tyranitar(), corviknight(), toxapex()], [alakazam()])
    cases.append(dict(
        id="kf-overswitch-favourable", state=s1, opp_state=s2,
        truth=dict(tag="known-failures", role="propose", failure="over-switching", mode="first",
                   right=["move:crunch"], confidence="high",
                   rationale="Alakazam is faster but its Psychic cannot hurt Tyranitar and Shadow Ball is resisted, while Crunch is a "
                             "super-effective STAB hit. Staying in is clearly right; I expect Crunch to beat Stone Edge and Ice Beam.")))

    s1, s2 = views([gyarados(), corviknight(), blissey()], [slowbro()])
    cases.append(dict(
        id="kf-setup-free", state=s1, opp_state=s2, playout_policy="setup-sweeper",
        truth=dict(tag="known-failures", role="propose", failure="ignoring-setup-sweeper", mode="first",
                   right=["move:dragondance"], confidence="medium",
                   rationale="Slowbro's best hit takes under a quarter of Gyarados, so it cannot KO in two turns. A Dragon Dance turn is "
                             "nearly free and lifts Gyarados' best attack from about a third to about half of Slowbro while it outspeeds. "
                             "Attacking now also works, so this is the case I am least sure of.")))

    s1, s2 = views([dragonite(boosts={"atk": 2, "spe": 2}), corviknight(), toxapex()], [gengar()])
    cases.append(dict(
        id="kf-setup-done", state=s1, opp_state=s2,
        truth=dict(tag="known-failures", role="propose", failure="setting-up-too-long", mode="first",
                   right=["move:outrage", "move:earthquake"], confidence="high",
                   rationale="Dragonite is already at +2 Attack and +2 Speed and several moves KO Gengar, so another Dragon Dance "
                             "or a switch wastes the sweep. Right = any move the calculator says KOs.")))

    s1, s2 = views([clefable(), corviknight(), toxapex()], [blissey()])
    cases.append(dict(
        id="kf-chip-wall", state=s1, opp_state=s2, playout_policy="heuristic",
        truth=dict(tag="known-failures", role="propose", failure="chip-damage-blind-spot", mode="first",
                   right=["move:toxic"], confidence="medium",
                   rationale="Blissey recovers more than Moonblast does per turn, so attacking alone never KOs it. Toxic is the "
                             "standard answer. The playout check cannot separate the actions (see the README).")))
    return cases


# --- evaluate cases: two positions that differ in one thing, so one is clearly worse for us ---


def _pair(case_id: str, failure: str, better, worse, note: str) -> dict:
    (b1, b2), (w1, w2) = better, worse
    return dict(id=case_id, state=w1, opp_state=w2,
                extra_positions={f"{case_id}-better": {"state": b1, "opp_state": b2},
                                 f"{case_id}-worse": {"state": w1, "opp_state": w2}},
                truth=dict(tag="known-failures", role="evaluate", failure=failure, better=f"{case_id}-better",
                           worse=f"{case_id}-worse", confidence="high", rationale=note))


def evaluate_cases() -> List[dict]:
    ours = lambda: [clefable(), toxapex(), corviknight()]  # noqa: E731  none of them can stop a +2 Dragonite
    cases = [
        _pair("kf-eval-sweeper-physical", "ignoring-setup-sweeper",
              views(ours(), [dragonite()]), views(ours(), [dragonite(boosts={"atk": 2})]),
              "The same position with the opponent's Dragonite at +2 Attack. Nothing on our side stops it (#158)."),
        _pair("kf-eval-sweeper-plus4", "ignoring-setup-sweeper",
              views(ours(), [dragonite()]), views(ours(), [dragonite(boosts={"atk": 4})]),
              "As above at +4. A sweeper that has set up twice is worse for us than one that has set up never."),
        _pair("kf-eval-sweeper-special", "ignoring-setup-sweeper",
              views([garchomp(), corviknight(), toxapex()], [gengar()]),
              views([garchomp(), corviknight(), toxapex()], [gengar(boosts={"spa": 2})]),
              "The opponent's Gengar at +2 Special Attack against a team with no special wall."),
        _pair("kf-eval-hazards", "chip-damage-blind-spot",
              views([garchomp(), tyranitar(), toxapex(), corviknight()], [dragonite()]),
              views([garchomp(), tyranitar(), toxapex(), corviknight()], [dragonite()],
                    BattleField(side_conditions={"stealthrock": 1, "spikes": 2})),
              "Stealth Rock and two layers of Spikes on our side tax each of our three bench Pokémon every time it comes in."),
        _pair("kf-eval-toxic", "chip-damage-blind-spot",
              views([garchomp(), corviknight(), toxapex()], [tyranitar()]),
              views([garchomp(status="tox"), corviknight(), toxapex()], [tyranitar()]),
              "Our active is badly poisoned and loses a growing share of its HP each turn."),
        _pair("kf-eval-opp-chip", "chip-damage-blind-spot",
              views([garchomp(), corviknight(), toxapex()], [tyranitar(status="tox")]),
              views([garchomp(), corviknight(), toxapex()], [tyranitar()]),
              "Mirror of the above: the opponent's active is badly poisoned, which is better for us."),
    ]
    return cases


def all_cases() -> List[dict]:
    return propose_cases() + evaluate_cases()


# --- validation: the agreed answers follow from the calculator ---


def _dmg(attacker: PokemonState, defender: PokemonState, move_id: str) -> float:
    m = next(x for x in attacker.moves if x.id == move_id)
    return calculate_damage(attacker, defender, m) * m.accuracy


def validate() -> Dict[str, str]:
    """Raises AssertionError if a position does not show what its case claims. Returns a line per case for the README."""
    out = {}
    by_id = {c["id"]: c for c in propose_cases()}

    c = by_id["kf-overswitch-ko"]["state"]
    assert effective_speed(c.active_pokemon) > effective_speed(c.opponent_active)
    d = _dmg(c.active_pokemon, c.opponent_active, "earthquake")
    assert d >= c.opponent_active.current_hp, d
    out["kf-overswitch-ko"] = f"Earthquake does {d:.0f} to a Pokemon with {c.opponent_active.current_hp} HP; Garchomp is faster"

    c = by_id["kf-overswitch-favourable"]["state"]
    a, o = c.active_pokemon, c.opponent_active
    best = {m.id: _dmg(a, o, m.id) / o.max_hp for m in a.moves}
    assert max(best, key=best.get) == "crunch", best
    threat = max(_dmg(o, a, m.id) / a.max_hp for m in o.moves)
    assert threat < 0.4, threat
    out["kf-overswitch-favourable"] = (f"Crunch {best['crunch']:.0%} of Alakazam, Alakazam's best hit {threat:.0%} of Tyranitar")

    c = by_id["kf-setup-free"]["state"]
    a, o = c.active_pokemon, c.opponent_active
    threat = max(_dmg(o, a, m.id) / a.max_hp for m in o.moves)
    now = max(_dmg(a, o, m.id) for m in a.moves if m.base_power) / o.max_hp
    assert threat < 0.25 and now < 0.5, (threat, now)
    boosted = copy.deepcopy(a)
    boosted.boosts["atk"], boosted.boosts["spe"] = 1, 1
    after = max(_dmg(boosted, o, m.id) for m in boosted.moves if m.base_power) / o.max_hp
    assert effective_speed(boosted) > effective_speed(o)
    out["kf-setup-free"] = (f"Slowbro's best hit is {threat:.0%} of Gyarados; Gyarados' best attack is {now:.0%} of Slowbro now "
                            f"and {after:.0%} after one Dragon Dance, when it also outspeeds")

    c = by_id["kf-setup-done"]["state"]
    a, o = c.active_pokemon, c.opponent_active
    kos = sorted(m.id for m in a.moves if m.base_power and _dmg(a, o, m.id) >= o.current_hp)
    assert kos and effective_speed(a) > effective_speed(o)
    truth = by_id["kf-setup-done"]["truth"]
    assert sorted(r.split(":")[1] for r in truth["right"]) == kos, (kos, truth["right"])
    out["kf-setup-done"] = f"KO moves: {', '.join(kos)}; Dragonite is faster"

    c = by_id["kf-chip-wall"]["state"]
    a, o = c.active_pokemon, c.opponent_active
    best = max(_dmg(a, o, m.id) for m in a.moves if m.base_power) / o.max_hp
    assert best < 0.2, best
    out["kf-chip-wall"] = f"Clefable's best attack is {best:.0%} of Blissey per hit, and Blissey heals 50% a turn"
    return out


if __name__ == "__main__":
    for key, line in validate().items():
        print(f"{key}: {line}")
