"""Battle evidence about an opponent's set (pkmn_engine/set_beliefs.py, the filters in showdown_sim.js, #198)."""

import dataclasses

import pytest

from pkmn_engine.set_beliefs import DamageObs, ItemRule, SetBeliefs, clear_evidence, filters_enabled
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


STATUS = {"swordsdance", "toxic", "recover", "leechseed", "protect", "roost"}


def move(id_: str, category: str = "physical", bp: int = 80, **kw) -> MoveInfo:
    return MoveInfo(id=id_, name=id_, type="normal", base_power=0 if category == "status" else bp, accuracy=1.0,
                    category=category, **kw)


def mon(species: str, hp: int = 300, moves=("tackle",), types=("normal",), **fields) -> PokemonState:
    fields.setdefault("max_hp", 300)
    fields.setdefault("level", 80)
    fields.setdefault("item", "unknown_item")
    mv = [m if isinstance(m, MoveInfo) else move(m, "status" if m in STATUS else "physical", 100) for m in moves]
    return PokemonState(species=species, types=types, current_hp=hp,
                        stats={"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": 200}, moves=mv, **fields)


def decision(turn: int, ours: PokemonState, opp: PokemonState, last=(), team=None, revealed=None, field=None,
             **fields) -> BattleState:
    return BattleState("t", turn, ours, team or [ours], opp, revealed or [opp], field or BattleField(),
                       last_turn_moves=tuple(last), **fields)


def rules(t: SetBeliefs, species: str):
    return set(t.rules.get(species, {}))


# ---- item rules -------------------------------------------------------------------------------------------------

def hazard_turn(ours_moves=(), b_hp=250, b_status=None, opp_p_fainted=False, weather=None, hazards=None):
    us = mon("garchomp", moves=["tackle", "toxic", "swordsdance", "earthquake"])
    a = mon("a", hp=0 if False else 300)
    b = mon("b", hp=300)
    t = SetBeliefs()
    field = BattleField(weather=weather, opponent_side_conditions=hazards if hazards is not None else {"stealthrock": 1})
    t.update(decision(4, us, a, team=[us], revealed=[a], field=field))
    a2 = mon("a", hp=0 if opp_p_fainted else 300)
    b2 = mon("b", hp=b_hp, status=b_status)
    t.update(decision(5, us, b2, last=[("us", "garchomp", m) for m in ours_moves], revealed=[a2, b2],
                      field=BattleField(weather=weather, opponent_side_conditions={"stealthrock": 1})))
    return t


def test_boots_ruled_out_by_hazard_damage_on_a_switch_in():
    assert rules(hazard_turn(["swordsdance"]), "b") == {"boots"}
    assert rules(hazard_turn([]), "b") == {"boots"}  # we switched too


@pytest.mark.parametrize("why, kwargs", [
    ("we attacked, so it could be our hit", {"ours_moves": ["earthquake"]}),
    ("we used Toxic", {"ours_moves": ["toxic"]}),
    ("no damage at all", {"b_hp": 300}),
    ("it came in poisoned", {"b_status": "psn"}),
    ("sandstorm chip", {"weather": "sandstorm", "ours_moves": ["swordsdance"]}),
    ("no hazards up", {"hazards": {}, "ours_moves": ["swordsdance"]}),
])
def test_boots_not_ruled_out_when_something_else_could_explain_it(why, kwargs):
    assert "boots" not in rules(hazard_turn(**kwargs), "b"), why


def test_boots_ruled_out_for_a_replacement_even_after_our_attack_killed_its_predecessor():
    assert rules(hazard_turn(["earthquake"], opp_p_fainted=True), "b") == {"boots"}


def test_assault_vest_ruled_out_by_a_status_move_but_not_an_attack():
    us = mon("garchomp")
    opp = mon("flygon", moves=["toxic", "earthquake"])
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    t.update(decision(5, us, opp, [("opp", "flygon", "earthquake")]))
    assert rules(t, "flygon") == set()
    t.update(decision(6, us, opp, [("opp", "flygon", "toxic")]))
    assert "assault_vest" in rules(t, "flygon")
    assert t.rules["flygon"]["assault_vest"].unless == ("klutz",)


def test_choice_items_ruled_out_by_two_moves_in_one_stay_only():
    us = mon("garchomp")
    opp = mon("flygon", moves=["earthquake", "uturn", "dragonclaw"])
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    t.update(decision(5, us, opp, [("opp", "flygon", "earthquake")]))
    t.update(decision(6, us, opp, [("opp", "flygon", "earthquake")]))
    assert "choice" not in rules(t, "flygon")
    t.update(decision(7, us, opp, [("opp", "flygon", "dragonclaw")]))
    assert "choice" in rules(t, "flygon")
    assert set(t.rules["flygon"]["choice"].items) == {"choiceband", "choicespecs", "choicescarf"}


def test_choice_lock_resets_when_it_switches_out_and_with_item_moves():
    us = mon("garchomp")
    a, b = mon("flygon", moves=["earthquake", "dragonclaw"]), mon("salamence", moves=["tackle"])
    t = SetBeliefs()
    t.update(decision(4, us, a, revealed=[a, b]))
    t.update(decision(5, us, a, [("opp", "flygon", "earthquake")], revealed=[a, b]))
    t.update(decision(6, us, b, revealed=[a, b]))  # it switched out
    t.update(decision(7, us, b, revealed=[a, b]))
    assert rules(t, "flygon") == set()
    # a Knock Off between two moves: the lock may be gone
    t2 = SetBeliefs()
    t2.update(decision(4, us, a))
    t2.update(decision(5, us, a, [("opp", "flygon", "earthquake"), ("us", "garchomp", "knockoff")]))
    t2.update(decision(6, us, a, [("opp", "flygon", "dragonclaw")]))
    assert "choice" not in rules(t2, "flygon")


def test_no_rule_after_the_item_is_known_to_be_gone():
    us = mon("garchomp")
    opp = mon("flygon", moves=["toxic"], item=None)
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    t.update(decision(5, us, opp, [("opp", "flygon", "toxic")]))
    assert rules(t, "flygon") == set()


def heal_turn(opp_hp_after, ours=("swordsdance",), theirs=("swordsdance",), types=("normal",), status=None, weather=None):
    us = mon("garchomp", moves=["swordsdance", "earthquake", "toxic"])
    a_before = mon("a", hp=200, types=types, moves=["swordsdance", "earthquake", "recover"])
    a_after = mon("a", hp=opp_hp_after, types=types, moves=["swordsdance", "earthquake", "recover"], status=status)
    t = SetBeliefs()
    t.update(decision(4, us, a_before))
    last = [("us", "garchomp", m) for m in ours] + [("opp", "a", m) for m in theirs]
    t.update(decision(5, us, a_after, last, field=BattleField(weather=weather)))
    return t


def test_leftovers_ruled_out_when_nothing_hurt_it_and_it_did_not_heal():
    assert "leftovers" in rules(heal_turn(200), "a")
    assert "leftovers" not in rules(heal_turn(219), "a")  # it healed


@pytest.mark.parametrize("why, kwargs", [
    ("we attacked", {"ours": ["earthquake"]}),
    ("it used a heal move", {"theirs": ["recover"]}),
    ("it is poisoned", {"status": "psn"}),
    ("sandstorm", {"weather": "sandstorm"}),
])
def test_leftovers_kept_when_something_else_could_explain_it(why, kwargs):
    assert "leftovers" not in rules(heal_turn(200, **kwargs), "a"), why


def test_black_sludge_only_for_poison_types():
    assert "black_sludge" not in rules(heal_turn(200), "a")
    assert "black_sludge" in rules(heal_turn(200, types=("poison",)), "a")


def life_orb_turn(opp_hp_after, our_hp_after=200, theirs="earthquake", ours=(), our_item=None, our_status=None):
    us = mon("garchomp", moves=["swordsdance", "earthquake"], item=our_item)
    us2 = mon("garchomp", hp=our_hp_after, moves=["swordsdance", "earthquake"], item=our_item, status=our_status)
    a = mon("a", hp=250, moves=["earthquake", "toxic", "gigadrain"])
    a2 = mon("a", hp=opp_hp_after, moves=["earthquake", "toxic", "gigadrain"])
    t = SetBeliefs()
    t.update(decision(4, us, a))
    t.update(decision(5, us2, a2, [("us", "garchomp", m) for m in ours] + [("opp", "a", theirs)]))
    return t


def test_life_orb_ruled_out_when_its_attack_hit_and_it_took_no_recoil():
    t = life_orb_turn(250)
    assert "life_orb" in rules(t, "a")
    assert set(t.rules["a"]["life_orb"].unless) == {"magicguard", "sheerforce", "klutz"}


@pytest.mark.parametrize("why, kwargs", [
    ("it lost HP (recoil)", {"opp_hp_after": 220}),
    ("we never lost HP, so it may have missed", {"opp_hp_after": 250, "our_hp_after": 300}),
    ("a drain move", {"opp_hp_after": 250, "theirs": "gigadrain"}),
    ("a status move", {"opp_hp_after": 250, "theirs": "toxic"}),
    ("we are poisoned", {"opp_hp_after": 250, "our_status": "psn"}),
])
def test_life_orb_kept_when_the_hit_or_the_recoil_is_unclear(why, kwargs):
    assert "life_orb" not in rules(life_orb_turn(**kwargs), "a"), why


# ---- damage observations ----------------------------------------------------------------------------------------

def hit_turn(drop, ours_move="earthquake", theirs_move=None, opp_hp=300, **opp_fields):
    us = mon("garchomp", moves=[move("earthquake", bp=100), move("swordsdance", "status"), move("outrage", bp=120)],
             ability="roughskin", item="lifeorb", types=("dragon", "ground"))
    opp = mon("flygon", hp=opp_hp, moves=[move("earthquake", bp=100), move("toxic", "status")], types=("dragon", "ground"),
              **opp_fields)
    opp2 = dataclasses.replace(opp, current_hp=opp_hp - drop)
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    last = [("us", "garchomp", ours_move)] + ([("opp", "flygon", theirs_move)] if theirs_move else [])
    t.update(decision(5, us, opp2, last))
    return t


def test_a_plain_hit_becomes_an_observation():
    t = hit_turn(120)
    (obs,) = t.obs["flygon"]
    d = obs.to_json()
    assert d["role"] == "def" and d["move"] == "earthquake" and d["yAttacked"] is False
    assert d["drop"] == pytest.approx(0.4)
    assert d["theirs"]["hp"] == 300 and d["ours"]["item"] == "lifeorb" and len(d["key"]) == 16


@pytest.mark.parametrize("why, kwargs", [
    ("a miss or chip could be all of it", {"drop": 3}),
    ("a status move", {"drop": 120, "ours_move": "swordsdance"}),
    ("it nearly fainted: Sash, Sturdy, Endure", {"drop": 299}),
    ("its own status move came first", {"drop": 120, "theirs_move": "toxic"}),
    ("it is badly poisoned", {"drop": 120, "status": "tox"}),
])
def test_no_observation_when_the_drop_is_not_clearly_our_hit(why, kwargs):
    assert not hit_turn(**kwargs).obs, why


def test_no_observation_after_a_knock_off_or_a_leech_seed():
    us = mon("garchomp", moves=[move("earthquake", bp=100), move("leechseed", "status")])
    opp = mon("flygon")
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    t.update(decision(5, us, opp, [("us", "garchomp", "leechseed")]))
    t.update(decision(6, us, dataclasses.replace(opp, current_hp=180), [("us", "garchomp", "earthquake")]))
    assert not t.obs


def test_opponents_hit_on_us_is_an_observation_with_our_exact_hp():
    us = mon("garchomp", moves=[move("earthquake", bp=100)])
    opp = mon("flygon", moves=[move("earthquake", bp=100)])
    t = SetBeliefs()
    t.update(decision(4, us, opp))
    t.update(decision(5, dataclasses.replace(us, current_hp=170), opp, [("opp", "flygon", "earthquake")]))
    (obs,) = t.obs["flygon"]
    assert obs.to_json()["role"] == "atk" and obs.to_json()["quant"] == 0.0


# ---- the sampler -----------------------------------------------------------------------------------------------

needs_showdown = pytest.mark.skipif(not available(), reason="needs Node and Showdown")


@pytest.fixture(scope="module")
def engine():
    return ShowdownSimEngine(seed=7, workers=1)


def garchomp_view(**fields):
    return mon("garchomp", moves=[move("earthquake", bp=100)], types=("dragon", "ground"), level=80,
               item="unknown_item", **fields)


@needs_showdown
def test_item_rules_keep_excluded_items_out_of_the_sampled_set(engine):
    base = garchomp_view()
    items = {s.item for _ in range(60) for s in engine.sample_sets([base])}
    assert len(items) > 1
    banned = ItemRule("test", tuple(sorted(items))[:-1])  # every item the draws saw but one
    allowed = tuple(sorted(items))[-1]
    got = {s.item.lower().replace(" ", "") for _ in range(40) for s in engine.sample_sets([dataclasses.replace(base, item_rules=(banned,))])}
    assert got == {allowed.lower().replace(" ", "")}


@needs_showdown
def test_evidence_that_rules_everything_out_is_dropped_and_counted(engine):
    base = garchomp_view()
    everything = ItemRule("test", tuple({s.item.lower().replace(" ", "") for _ in range(120) for s in engine.sample_sets([base])}))
    engine.sampler_stats(reset=True)
    sets = [engine.sample_sets([dataclasses.replace(base, item_rules=(everything,))], kind="filtered")[0] for _ in range(10)]
    assert all(s.item for s in sets)  # a set came back
    stats = engine.sampler_stats(reset=True)["filtered"]
    assert stats["evRelaxed"] == stats["evDraws"] == 10
    assert stats.get("rej_test", 0) > 0


@needs_showdown
def test_a_revealed_item_is_never_given_up_for_a_rule(engine):
    base = garchomp_view()
    base.item = "leftovers"
    rule = ItemRule("test", ("leftovers",))
    sets = [engine.sample_sets([dataclasses.replace(base, item_rules=(rule,))])[0] for _ in range(10)]
    assert {s.item.lower() for s in sets} == {"leftovers"}


@needs_showdown
def test_abilities_that_switch_a_rule_off_are_respected(engine):
    # Sharpness / Sheer Force sets can hold Life Orb even after "no recoil"; here the rule's `unless` lists every ability
    base = garchomp_view()
    abilities = {s.ability for _ in range(60) for s in engine.sample_sets([base])}
    rule = ItemRule("test", tuple({s.item.lower().replace(" ", "") for _ in range(80) for s in engine.sample_sets([base])}),
                    unless=tuple(a.lower().replace(" ", "") for a in abilities))
    engine.sampler_stats(reset=True)
    engine.sample_sets([dataclasses.replace(base, item_rules=(rule,))] * 5, kind="filtered")
    assert engine.sampler_stats()["filtered"].get("rej_test", 0) == 0


def damage_obs_for(engine, drop_of, move_id="earthquake", ours_ability="roughskin", ours_item="", opp_ability=None, y_attacked=False,
                   y_hit=False, species="flygon"):
    """An observation built by hand, with the drop set to ``drop_of(mn, mx, maxhp)`` for the candidate set (no item, ability)."""
    base = {
        "role": "def", "move": move_id,
        "ours": {"species": "garchomp", "level": 80, "hp": 300, "maxhp": 300, "stats": {"hp": 300, "atk": 250, "def": 200, "spa": 120, "spd": 180, "spe": 200},
                 "status": None, "statusTurns": 0, "boosts": {}, "activeTurns": 2, "protectCounter": 0, "terastallized": False, "teraType": "dragon",
                 "moves": [{"id": move_id, "pp": None}], "ability": ours_ability, "item": ours_item},
        "theirs": {"species": species, "level": 80, "hp": 300, "maxhp": 300, "stats": {"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": 200},
                   "status": None, "statusTurns": 0, "boosts": {}, "activeTurns": 2, "protectCounter": 0, "terastallized": False, "teraType": None,
                   "moves": [], "ability": opp_ability, "item": ""},
        "field": {"weather": None, "terrain": None}, "conds": [{}, {}], "drop": 0.2, "hpBefore": 1.0, "quant": 0.0,
        "lowSlack": 0.0, "highSlack": 0.0, "yAttacked": y_attacked, "yHit": y_hit, "key": "k0",
    }
    cand = {"item": "", "ability": "sandveil", "teraType": "ground"}
    try:
        mn, mx, maxhp = engine.damage_range(DamageObs(base), cand)
    except TypeError:  # a case the replay leaves out has no range
        mn, mx, maxhp = 0, 0, 300
    base["drop"] = drop_of(mn, mx, maxhp) / maxhp
    base["key"] = f"k{base['drop']:.5f}{move_id}{ours_ability}{y_attacked}{y_hit}"
    return DamageObs(base), (mn, mx, maxhp)


@needs_showdown
def test_a_drop_inside_the_damage_range_fits_and_one_far_outside_does_not(engine):
    garchomp_hits_flygon = {"item": "", "ability": "sandveil", "teraType": "ground"}
    obs, (mn, mx, maxhp) = damage_obs_for(engine, lambda mn, mx, hp: (mn + mx) // 2, species="flygon")
    assert 0 < mn < mx
    assert engine.damage_fits(obs, [garchomp_hits_flygon]) == [True]
    too_small, _ = damage_obs_for(engine, lambda mn, mx, hp: mn * 0.5)
    too_big, _ = damage_obs_for(engine, lambda mn, mx, hp: mx * 1.4)
    assert engine.damage_fits(too_small, [garchomp_hits_flygon]) == [False]
    assert engine.damage_fits(too_big, [garchomp_hits_flygon]) == [False]


@needs_showdown
def test_the_damage_check_follows_the_candidate_item_and_ability(engine):
    # a drop that only an Assault Vest set (higher Sp. Def) or an Eviolite set (higher Def) explains
    obs, (mn, mx, maxhp) = damage_obs_for(engine, lambda mn, mx, hp: mn * 0.8, species="vibrava")
    plain = {"item": "", "ability": "sandveil", "teraType": "ground"}
    eviolite = {"item": "eviolite", "ability": "sandveil", "teraType": "ground"}
    assert engine.damage_fits(obs, [plain, eviolite]) == [False, True]


@needs_showdown
def test_crit_and_roll_extremes_fit_and_the_slack_is_used(engine):
    cand = {"item": "", "ability": "sandveil", "teraType": "ground"}
    lowest, (mn, mx, maxhp) = damage_obs_for(engine, lambda mn, mx, hp: mn)
    highest, _ = damage_obs_for(engine, lambda mn, mx, hp: mx)
    assert engine.damage_fits(lowest, [cand]) == [True] and engine.damage_fits(highest, [cand]) == [True]
    just_above, _ = damage_obs_for(engine, lambda mn, mx, hp: mx * 1.2)
    data = dict(just_above.to_json(), highSlack=0.5, key="slack")  # a big end-of-turn effect explains the surplus
    assert engine.damage_fits(DamageObs(data), [cand]) == [True]


@needs_showdown
@pytest.mark.parametrize("why, kwargs", [
    ("a multi-hit move: the total is not one roll", {"move_id": "bulletseed"}),
    ("a move whose power depends on state (Gyro Ball)", {"move_id": "gyroball"}),
    ("an attacker ability the replay does not run (Sheer Force)", {"ours_ability": "sheerforce"}),
    ("a defender ability that changes the hit (Disguise)", {"opp_ability": "disguise", "species": "mimikyu"}),
])
def test_unsure_cases_never_rule_a_set_out(engine, why, kwargs):
    obs, _ = damage_obs_for(engine, lambda mn, mx, hp: 1, **kwargs)  # a drop nothing could explain
    assert engine.damage_fits(obs, [{"item": "", "ability": kwargs.get("opp_ability") or "sandveil", "teraType": "ground"}]) == [True], why


@needs_showdown
def test_life_orb_recoil_shifts_the_window_when_its_attack_hit(engine):
    lo = {"item": "lifeorb", "ability": "sandveil", "teraType": "ground"}
    plain = {"item": "", "ability": "sandveil", "teraType": "ground"}
    magic = {"item": "lifeorb", "ability": "magicguard", "teraType": "ground"}
    obs, (mn, mx, maxhp) = damage_obs_for(engine, lambda mn, mx, hp: mn * 1.05, y_attacked=True, y_hit=True)
    # Life Orb would add 10% of max HP to this drop, so a hit near the minimum cannot be its set; Magic Guard has no recoil
    assert engine.damage_fits(obs, [plain, lo, magic]) == [True, False, True]
    unsure, _ = damage_obs_for(engine, lambda mn, mx, hp: mn * 1.05, y_attacked=True, y_hit=False)
    assert engine.damage_fits(unsure, [plain, lo]) == [True, True]  # it may have missed, so no recoil is certain


# ---- plumbing -------------------------------------------------------------------------------------------------

def test_the_flag_is_off_unless_the_environment_sets_it(monkeypatch):
    monkeypatch.delenv("SETPRED_FILTERS", raising=False)
    assert not filters_enabled()
    monkeypatch.setenv("SETPRED_FILTERS", "1")
    assert filters_enabled()


def test_evidence_is_written_on_the_revealed_pokemon_and_cleared_for_a_baseline():
    t = hit_turn(120)
    state = decision(6, mon("garchomp"), mon("flygon"))
    t.update(state)
    flygon = state.opponent_revealed_team[0]
    assert len(flygon.damage_obs) == 1 and clear_evidence(flygon).damage_obs == ()


def test_evidence_stays_out_of_decision_logs():
    from arena.decision_log import _mon_to_dict

    t = hit_turn(120)
    state = decision(6, mon("garchomp"), mon("flygon"))
    t.update(state)
    d = _mon_to_dict(state.opponent_revealed_team[0])
    assert "item_rules" not in d and "damage_obs" not in d


def test_the_search_agents_leave_the_filters_off_by_default(monkeypatch):
    from agents.arceus.agent import Arceus

    monkeypatch.delenv("SETPRED_FILTERS", raising=False)
    agent = Arceus()
    assert agent.set_filters is False and agent.set_beliefs.max_obs == 6


def test_only_limits_which_evidence_is_written():
    t = SetBeliefs(only={"choice"})
    us, opp = mon("garchomp"), mon("flygon", moves=["toxic"])
    t.update(decision(4, us, opp))
    t.update(decision(5, us, opp, [("opp", "flygon", "toxic")]))
    state = decision(6, us, opp)
    t.update(state)
    assert "assault_vest" in t.rules["flygon"] and state.opponent_revealed_team[0].item_rules == ()


def test_the_turns_protocol_events_are_kept_for_the_decision_log():
    from types import SimpleNamespace

    from arena.decision_log import state_from_dict, state_to_dict
    from pkmn_engine.state import _last_turn_events

    data = [["", "turn", "3"], ["", "-damage", "p2a: Flygon", "50/100"], ["", "turn", "4"],
            ["", "move", "p2a: Flygon", "Earthquake", "p1a: Garchomp"], ["", "-damage", "p2a: Flygon", "44/100", "[from] item: Life Orb"],
            ["", "-heal", "p1a: Garchomp", "80/100", "[from] item: Leftovers"], ["", "turn", "5"]]
    events = _last_turn_events(SimpleNamespace(_replay_data=data))
    assert events[1] == ("", "-damage", "p2a: Flygon", "44/100", "[from] item: Life Orb") and len(events) == 3
    assert _last_turn_events(SimpleNamespace(_replay_data=[["", "turn", "1"]])) == ()
    state = decision(5, mon("garchomp"), mon("flygon"), last_turn_events=events)
    assert state_from_dict(state_to_dict(state)).last_turn_events == events
