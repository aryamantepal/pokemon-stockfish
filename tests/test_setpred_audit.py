"""The opponent-set audit (#198): truth pairing, metric arithmetic, and the true-role draw."""

import gzip
import json
from pathlib import Path

import pytest

from agents.setpred.audit import (METRICS, bucket_name, choose_rows, mean_of, match_truth, norm, prior_draw, score_draw,
                                  seed_of, true_set)
from arena.decision_log import state_from_dict
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import MoveInfo, PokemonState

FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"


def fixture_rows():
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_truth_pairing_on_fixture():
    rows = fixture_rows()
    by_battle = {}
    for r in rows:
        by_battle.setdefault((r["run"], r["battle_id"]), []).append(r)
    paired = 0
    for battle in by_battle.values():
        sides = {r["side"] for r in battle}
        if len(sides) < 2:
            continue
        first = {}
        for r in sorted(battle, key=lambda r: r["turn"]):
            first.setdefault(r["side"], r)
        for r in battle:
            other = first["benchmark" if r["side"] == "challenger" else "challenger"]
            for m in state_from_dict(r["state"]).opponent_revealed_team:
                truth, how = match_truth(m.species, other["state"]["team"])
                assert truth is not None and how in ("exact", "base")
                t = true_set(truth)
                assert len(t["moves"]) == 4 and t["ability"]
                assert set(norm(x.id) for x in m.moves) <= set(t["moves"])
                paired += 1
    assert paired > 0


def test_match_truth_by_base_species():
    team = [{"species": "urshifu-rapidstrike"}, {"species": "mew"}]
    assert match_truth("urshifu", team) == (team[0], "base")
    assert match_truth("Mew", team) == (team[1], "exact")
    assert match_truth("pikachu", team) == (None, "none")
    assert match_truth("palafinhero", [{"species": "palafin"}, {"species": "mew"}])[1] == "base"
    assert match_truth("ogerponcornerstonetera", [{"species": "ogerponcornerstone"}])[1] == "base"
    twins = [{"species": "ogerpon-wellspring"}, {"species": "ogerpon-hearthflame"}]
    assert match_truth("ogerpon", twins)[1] == "ambiguous"


TRUTH = {"item": "leftovers", "ability": "levitate", "tera": "fire", "moves": ["a", "b", "c", "d"]}
KNOWN = {"item": False, "ability": False, "tera": False}


def test_score_draw_all_right_and_all_wrong():
    right = score_draw(KNOWN, [], TRUTH, "leftovers", "levitate", "fire", ["d", "c", "b", "a"])
    assert right == {"item": 1.0, "ability": 1.0, "tera": 1.0, "recall": 1.0, "precision": 1.0, "exact": 1.0}
    wrong = score_draw(KNOWN, [], TRUTH, "lifeorb", "pressure", "water", ["x", "y", "z", "w"])
    assert wrong == {"item": 0.0, "ability": 0.0, "tera": 0.0, "recall": 0.0, "precision": 0.0, "exact": 0.0}


def test_score_draw_skips_what_the_view_shows():
    known = {"item": True, "ability": True, "tera": False}
    got = score_draw(known, ["a", "b"], TRUTH, "x", "x", "fire", ["c", "z"])
    assert got["item"] is None and got["ability"] is None and got["tera"] == 1.0
    assert got["recall"] == 0.5 and got["precision"] == 0.5 and got["exact"] == 0.0
    # nothing left to guess
    full = score_draw({"item": True, "ability": True, "tera": True}, ["a", "b", "c", "d"], TRUTH, "", "", "", [])
    assert full == {k: None for k in METRICS}


def test_score_draw_move_recall_and_precision_differ_with_size():
    got = score_draw(KNOWN, ["a"], TRUTH, "leftovers", "levitate", "fire", ["b", "x"])
    assert got["recall"] == pytest.approx(1 / 3) and got["precision"] == 0.5 and got["exact"] == 0.0
    none = score_draw(KNOWN, ["a", "b", "c", "d"], TRUTH, "leftovers", "levitate", "fire", [])
    assert none["recall"] is None and none["precision"] is None and none["exact"] == 1.0
    empty = score_draw(KNOWN, ["a"], TRUTH, "leftovers", "levitate", "fire", [])
    assert empty["recall"] == 0.0 and empty["precision"] is None


def test_mean_of_ignores_none():
    a = {k: None for k in METRICS}
    b = {**a, "item": 1.0, "recall": 0.5}
    c = {**a, "item": 0.0}
    out = mean_of([a, b, c])
    assert out["item"] == 0.5 and out["recall"] == 0.5 and out["tera"] is None


def test_prior_draw_leaves_out_revealed_moves():
    prior = {"item": "i", "ability": "a", "teraType": "t", "moves": ["m1", "m2", "m3", "m4", "m5"]}
    assert prior_draw(prior, ["m2"], 3) == ("i", "a", "t", ["m1", "m3", "m4"])


def test_choose_rows_and_seeds():
    rows = [{"side": s, "turn": t, "index": i} for s in ("challenger", "benchmark") for i, t in enumerate((1, 2, 3, 4, 5))]
    picked = choose_rows(rows, 2)
    assert [(r["side"], r["turn"]) for r in picked] == [("challenger", 1), ("challenger", 3), ("challenger", 5),
                                                          ("benchmark", 1), ("benchmark", 3), ("benchmark", 5)]
    assert seed_of("a", 1) == seed_of("a", 1) != seed_of("a", 2)
    assert [bucket_name(t) for t in (1, 3, 4, 8, 13, 40)] == ["1-3", "1-3", "4-7", "8-12", "13+", "13+"]


needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def view(species, moves, **fields):
    return PokemonState(species=species, types=("normal",), current_hp=300, max_hp=300, level=80,
                        moves=[MoveInfo(id=m, name=m, type="normal", base_power=0, accuracy=1.0, category="physical") for m in moves],
                        item="unknown_item", **fields)


@needs_showdown
def test_true_role_draw_is_in_the_true_role():
    truth = {"moves": ["earthquake", "stealthrock", "spikes", "dragontail"], "ability": "roughskin", "teraType": "steel"}
    with ShowdownSimEngine(seed=3) as e:
        e.rng.seed(1)
        for _ in range(6):
            sets, fits = e.sample_sets_in_role([view("garchomp", ["earthquake"])], [truth])
            assert fits[0] >= 1 and sets[0] is not None
            assert sets[0].ability == "roughskin" and sets[0].tera_type in ("ground", "steel")
            assert fits[0] == 1  # only Fast Support has stealthrock and spikes
            assert {m.id for m in sets[0].moves} <= {"stealthrock", "spikes", "dragontail", "outrage"}
        # a species with no random-battle table has no role
        none, fits = e.sample_sets_in_role([view("notamon", [])], [truth])
        assert none == [None] and fits == [0]
        prior = e.species_priors(["garchomp", "notamon"], 100)
        assert prior[1] is None and prior[0]["ability"] in ("roughskin", "sandveil") and len(prior[0]["moves"]) >= 4


@needs_showdown
def test_audit_requests_do_not_count_as_sample_draws():
    with ShowdownSimEngine(seed=5) as e:
        e.sampler_stats(reset=True)
        e.sample_sets_in_role([view("garchomp", ["earthquake"])], [{"moves": ["earthquake"], "ability": "roughskin", "teraType": "steel"}])
        stats = e.sampler_stats()
        assert stats["sample"]["draws"] == 0 and stats["audit"]["draws"] == 1
