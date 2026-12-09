"""The replay converter and the replay and Tera fixtures. Always run: no model, no simulator."""

from pathlib import Path

import pytest

import eval_tera_cases
import replay_fixtures as rf
import replays_to_fixtures as r2f
from eval_fixtures import TRUTH, case_ids
from eval_metrics import collapse_keys

SAMPLES = sorted((Path(__file__).parent / "fixtures" / "sample_games").glob("*.html"))

LOG = """|player|p1|Us|1|
|player|p2|Them|2|
|teamsize|p1|2
|teamsize|p2|2
|start
|switch|p1a: Garchomp|Garchomp, L80, M|100/100
|switch|p2a: Alakazam|Alakazam, L80, M|100/100
|turn|1
|-terastallize|p2a: Alakazam|Steel
|move|p2a: Alakazam|Psychic|p1a: Garchomp
|-damage|p1a: Garchomp|40/100
|move|p1a: Garchomp|Earthquake|p2a: Alakazam
|-damage|p2a: Alakazam|0 fnt
|faint|p2a: Alakazam
|upkeep
|switch|p2a: Gengar|Gengar, L80, M|100/100
|turn|2
|switch|p1a: Dragonite|Dragonite, L80, M|100/100
|move|p2a: Gengar|Shadow Ball|p1a: Dragonite
|-damage|p1a: Dragonite|0 fnt
|faint|p1a: Dragonite
|win|Them
"""


def test_samples_are_checked_in():
    assert SAMPLES, "run replays_to_fixtures.py --copy-sources"


def test_parse_reads_players_winner_choices_and_tera():
    b = rf.parse(LOG, "t")
    assert b.players == {"p1": "Us", "p2": "Them"} and b.winner == "p2"
    assert [s.turn for s in b.snapshots] == [1, 2]
    assert b.choices[(1, "p1")] == rf.Choice("move", "earthquake", False)
    assert b.choices[(1, "p2")] == rf.Choice("move", "psychic", True)  # the Tera line comes before the move
    assert b.choices[(2, "p1")] == rf.Choice("switch", "dragonite")
    assert b.choices[(2, "p2")] == rf.Choice("move", "shadowball", False)
    assert "Dragonite" in b.final["p1"].team


def test_state_is_ours_with_hindsight_and_tera_tracking():
    b = rf.parse(LOG, "t")
    t1, t2 = rf.turns(b, "p1")
    s = t1.state
    assert s.active_pokemon.species == "garchomp" and s.opponent_active.species == "alakazam"
    assert {m.species for m in s.team} == {"garchomp", "dragonite"}  # Dragonite is known from the rest of the log
    assert s.can_terastallize and s.opponent_team_size == 2
    assert {m.id for m in s.active_pokemon.moves} == {"earthquake"}  # only what was used, with no engine to fill the rest
    assert s.opponent_active.moves == []  # nothing revealed by the start of turn 1
    assert t1.theirs.tera and t1.opp_can_tera
    assert t2.state.opponent_active.species == "gengar" and not t2.opp_can_tera  # Alakazam already used the opponent's Tera
    assert t2.state.active_pokemon.current_hp < t2.state.active_pokemon.max_hp


def test_material_counts_unseen_pokemon():
    side = rf.Side(team={"a": rf.Mon("a", "garchomp", hp=0.5)}, team_size=3)
    assert rf.material(side) == pytest.approx(2.5)


def test_our_side_is_the_named_loser():
    b = rf.parse(LOG, "t")
    assert r2f.our_side(b, None) == "p1"
    assert r2f.our_side(b, "us") == "p1"
    assert r2f.our_side(b, "them") is None  # they won


def test_a_replay_html_and_a_raw_log_read_the_same():
    wrapped = '<script type="text/plain" class="battle-log-data">' + LOG.replace("/", "\\/") + "</script>"
    a, b = rf.parse(wrapped, "w"), rf.parse(LOG, "r")
    assert a.choices.keys() == b.choices.keys() and a.winner == b.winner


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda p: p.stem)
def test_sample_replays_rebuild(sample):
    b = rf.parse(sample.read_text(), sample.stem)
    ts = rf.turns(b, r2f.our_side(b, None))
    assert len(ts) >= 5
    for t in ts:
        assert t.state.active_pokemon in t.state.team
        if t.ours is not None:
            assert t.ours.key in {f"{a.type.value}:{a.choice}" for a in t.state.get_legal_actions()}, (sample.stem, t.turn, t.ours)


# --- the saved cases ---


def test_every_replay_case_matches_its_position(fx):
    seen = set()
    for cid, t in TRUTH.items():
        if t["tag"] not in ("replays", "tera"):
            continue
        seen.add(t["role"])
        pos = fx.position(cid)
        if t["role"] == "loss-turn":
            assert t["played"] in collapse_keys(pos.state.get_legal_actions()), cid
            assert t["n_actions"] >= 2
        elif t["role"] == "predict":
            assert t["actual"] in collapse_keys(pos.opp_state.get_legal_actions()), cid
        elif t["role"] == "predict-tera":
            keys = {(f"{a.type.value}:{a.choice}", a.terastallize) for a in pos.opp_state.get_legal_actions()}
            assert (t["actual"], t["actual_tera"]) in keys, cid
        elif t["role"] == "propose-tera":
            legal = {(f"{a.type.value}:{a.choice}", a.terastallize) for a in pos.state.get_legal_actions()}
            assert all((k, t["right_tera"]) in legal for k in t["right"]), cid
    assert seen == {"loss-turn", "predict", "predict-tera", "propose-tera"}


def test_tera_has_both_kinds_of_predict_case():
    truths = [TRUTH[c] for c in case_ids("tera", role="predict-tera")]
    assert any(t["actual_tera"] for t in truths) and any(not t["actual_tera"] for t in truths)


def test_tera_answers_follow_from_the_calculator():
    lines = eval_tera_cases.validate()
    assert set(lines) == {c["id"] for c in eval_tera_cases.cases()}
