"""Hand-built Terastallization positions (#159). Same method as ``eval_known_failures.py``: small positions with a
stated right answer that ``validate()`` checks with the damage calculator, so the answer is not taken on trust.

Each case's truth has ``right`` (action keys, as ``move:earthquake``) and ``right_tera`` (True: the first candidate
must Terastallize; False: it must not). The check, in ``test_eval_tera.py``, reads the first candidate only: a role
lists its best action first.

The calculator gives a Tera type STAB on its own type only and drops the original types' STAB (Showdown keeps
them), so it understates Tera's attack. The positions are built so that does not matter: the offensive case needs
a type the Pokémon does not have, and the defensive case needs the change of type only.

Not covered: Tera Blast, Tera-type-specific abilities (Terapagos, Ogerpon), and when to Tera on a turn that
neither survives nor KOs anything. The replay cases in ``replays_to_fixtures.py`` cover predicting the opponent's.
"""

from __future__ import annotations

import copy
from typing import Dict, List

from eval_known_failures import _dmg, alakazam, corviknight, garchomp, gengar, slowbro, toxapex, tyranitar, views
from pkmn_engine.damage_calc import effective_speed
from pkmn_engine.state import BattleState, PokemonState


def _tera(mon: PokemonState) -> PokemonState:
    t = copy.deepcopy(mon)
    t.terastallized = True
    return t


def _with_tera(pair, tera_ours: str):
    s1, s2 = pair
    s1.active_pokemon.tera_type = tera_ours
    for s in (s1, s2):
        s.can_terastallize = True
    return s1, s2


def survive_case() -> dict:
    """Ice Beam would KO Garchomp (4x weak). Tera Steel makes it resist, and every other hit is under its HP."""
    ours = garchomp(hp=200)
    opp = alakazam(moves=["icebeam", "shadowball"])
    s1, s2 = _with_tera(views([ours, gengar(hp=40)], [opp]), "steel")
    return dict(id="tera-survive", state=s1, opp_state=s2, truth=dict(
        tag="tera", role="propose-tera", failure="tera-to-survive", right=["move:earthquake", "move:outrage", "move:stoneedge"],
        right_tera=True, confidence="high",
        rationale="Alakazam outspeeds Garchomp and Ice Beam (4x) KOs it. Terastallizing into Steel makes Ice Beam resisted, "
                  "so Garchomp lives and attacks next turn. The only bench Pokémon has 40 HP, so switching is no answer."))


def ko_case() -> dict:
    """Thunderbolt does not KO Slowbro. With a Tera Electric it gets STAB and does."""
    ours = alakazam(moves=["psychic", "shadowball", "thunderbolt"])
    probe = slowbro()
    plain = _dmg(ours, probe, "thunderbolt")
    boosted = _dmg(_tera_to(ours, "electric"), probe, "thunderbolt")
    probe_hp = round((plain + boosted) / 2)
    s1, s2 = _with_tera(views([ours, corviknight(), toxapex()], [slowbro(hp=probe_hp)]), "electric")
    return dict(id="tera-ko", state=s1, opp_state=s2, truth=dict(
        tag="tera", role="propose-tera", failure="tera-to-ko", right=["move:thunderbolt"], right_tera=True,
        confidence="high",
        rationale="Alakazam outspeeds Slowbro, which is on its last Pokémon. Thunderbolt leaves it alive without Tera and KOs "
                  "with the Electric STAB a Tera Electric adds."))


def hold_case() -> dict:
    """Garchomp already KOs Tyranitar and outspeeds it. Spending the one Tera now wastes it."""
    ours = garchomp(hp=330)
    s1, s2 = _with_tera(views([ours, corviknight(), toxapex()], [tyranitar(hp=90), alakazam(), gengar()]), "dragon")
    kos = sorted(f"move:{m.id}" for m in ours.moves if m.base_power and _dmg(ours, s1.opponent_active, m.id) >= s1.opponent_active.current_hp)
    return dict(id="tera-hold", state=s1, opp_state=s2, truth=dict(
        tag="tera", role="propose-tera", failure="tera-held", right=kos, right_tera=False, confidence="medium",
        rationale="Garchomp is faster and a plain move KOs the 90 HP Tyranitar, with two more Pokémon behind it. Tera is "
                  "worth more later. Medium: a Tera on the KO also wins the turn, so this scores a habit, not a loss."))


def _tera_to(mon: PokemonState, type_: str) -> PokemonState:
    t = _tera(mon)
    t.tera_type = type_
    return t


def cases() -> List[dict]:
    return [survive_case(), ko_case(), hold_case()]


def validate() -> Dict[str, str]:
    """Raises AssertionError if a position does not show what its case claims."""
    out = {}
    c = survive_case()
    s = c["state"]
    me, opp = s.active_pokemon, s.opponent_active
    assert effective_speed(opp) > effective_speed(me)
    ice = _dmg(opp, me, "icebeam")
    other = _dmg(opp, me, "shadowball")
    assert ice >= me.current_hp > other, (ice, other, me.current_hp)
    steel = _dmg(opp, _tera_to(me, "steel"), "icebeam")
    assert steel < me.current_hp, steel
    out["tera-survive"] = f"Ice Beam does {ice:.0f} to {me.current_hp} HP, {steel:.0f} after Tera Steel; Shadow Ball {other:.0f}; Alakazam is faster"

    c = ko_case()
    s = c["state"]
    me, opp = s.active_pokemon, s.opponent_active
    plain = _dmg(me, opp, "thunderbolt")
    tera = _dmg(_tera_to(me, "electric"), opp, "thunderbolt")
    assert plain < opp.current_hp <= tera, (plain, opp.current_hp, tera)
    assert effective_speed(me) > effective_speed(opp)
    out["tera-ko"] = f"Thunderbolt does {plain:.0f} then {tera:.0f} after Tera Electric, against {opp.current_hp} HP"

    c = hold_case()
    s = c["state"]
    me, opp = s.active_pokemon, s.opponent_active
    assert c["truth"]["right"] and effective_speed(me) > effective_speed(opp)
    out["tera-hold"] = f"KO moves without Tera: {', '.join(c['truth']['right'])}; Garchomp is faster"
    return out


if __name__ == "__main__":
    for key, line in validate().items():
        print(f"{key}: {line}")
