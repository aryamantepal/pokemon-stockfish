"""The set predictor's belief: the prior, how each reveal narrows it, what it remembers, and what it does with evidence no set has."""

import pytest

from pkmn_engine.set_predictor import PriorSet, SetPredictor, load_prior
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def S(item, ability, tera, moves, as_lead, not_lead):
    return PriorSet(item, ability, tera, frozenset(moves.split()), as_lead, not_lead)


SETS = {
    "testmon": [
        S("leftovers", "levitate", "steel", "toxic protect surf recover", 0, 50),
        S("leftovers", "levitate", "water", "toxic protect surf icebeam", 0, 20),
        S("choicescarf", "levitate", "water", "surf icebeam uturn trick", 0, 20),
        S("focussash", "swiftswim", "ghost", "stealthrock surf icebeam uturn", 100, 10),
    ],
}


@pytest.fixture
def predictor():
    p = SetPredictor()
    p.sets, p.aliases = SETS, {"testmonmega": "testmon"}
    return p


def move(name, sampled=False):
    return MoveInfo(name, name, "normal", 50, 1.0, "physical", sampled=sampled)


def mon(moves="", item="unknown_item", species="testmon", **kw):
    return PokemonState(species, ("water",), 100, 100, moves=[move(m) for m in moves.split()], item=item, **kw)


def odds(p, part):
    """P(part) over testmon's belief, where part is an item, ability, Tera type or move."""
    return sum(w for s, w in p.belief("testmon") if part in (s.item, s.ability, s.tera) or part in s.moves)


def test_nothing_revealed_gives_the_prior(predictor):
    assert odds(predictor, "leftovers") == pytest.approx(0.7, abs=0.001)
    assert sum(w for _, w in predictor.belief("testmon")) == pytest.approx(1)
    assert predictor.top("testmon") is SETS["testmon"][0]


def test_moves_narrow_the_belief_one_by_one(predictor):
    predictor.observe(mon("icebeam"))
    assert odds(predictor, "leftovers") == pytest.approx(20 / 50, abs=0.01)
    predictor.observe(mon("icebeam uturn"))
    assert odds(predictor, "leftovers") == 0
    assert odds(predictor, "choicescarf") == pytest.approx(20 / 30, abs=0.01)
    assert predictor.top("testmon").item == "choicescarf"


@pytest.mark.parametrize("shown, left", [
    (dict(item="Choice Scarf"), {"choicescarf"}),
    (dict(ability="swiftswim"), {"focussash"}),
    (dict(tera_type="Steel"), {"leftovers"}),
])
def test_item_ability_and_tera_type_narrow_the_belief(predictor, shown, left):
    predictor.observe(mon(**shown))
    assert {s.item for s, _ in predictor.belief("testmon")} == left


def test_an_item_is_remembered_after_it_is_lost(predictor):
    predictor.observe(mon(item="choicescarf"))
    predictor.observe(mon(item=None))
    predictor.observe(mon(item="leftovers"))  # it got ours from Trick: its set still had the scarf
    assert {s.item for s, _ in predictor.belief("testmon")} == {"choicescarf"}


def test_sampled_values_are_not_evidence(predictor):
    guess = mon(item="focussash", ability="swiftswim", tera_type="ghost")
    guess.item_sampled = guess.ability_sampled = guess.tera_sampled = True
    guess.moves = [move("stealthrock", sampled=True)]
    predictor.observe(guess)
    assert odds(predictor, "leftovers") == pytest.approx(0.7, abs=0.001)


def test_the_first_pokemon_revealed_uses_the_lead_counts(predictor):
    view = mon()
    state = BattleState("b", 1, mon(), [mon()], view, [view], BattleField())
    predictor.update(state)
    assert predictor.top("testmon").item == "focussash"
    predictor.reset()  # a new battle forgets it
    other = mon(species="othermon")
    predictor.update(BattleState("c", 1, mon(), [mon()], other, [other, mon()], BattleField()))
    assert predictor.top("testmon").item == "leftovers"


def test_evidence_no_set_has_is_dropped_in_order(predictor):
    predictor.observe(mon("toxic", item="eviolite", ability="levitate"))  # no set has the item: the rest still counts
    assert {s.item for s, _ in predictor.belief("testmon")} == {"leftovers"}
    predictor.reset()
    predictor.observe(mon("trick", ability="swiftswim", tera_type="water"))  # the ability was swapped
    assert {s.item for s, _ in predictor.belief("testmon")} == {"choicescarf"}


def test_impossible_moves(predictor):
    predictor.observe(mon("metronome uturn"))  # no set has metronome: ignored
    assert {s.item for s, _ in predictor.belief("testmon")} == {"choicescarf", "focussash"}
    predictor.reset()
    predictor.observe(mon("toxic protect trick"))  # no set has all three: those with the most stay
    assert {s.item for s, _ in predictor.belief("testmon")} == {"leftovers"}


def test_top_takes_the_best_parts_not_the_commonest_set(predictor):
    predictor.sets = {"testmon": [
        S("boots", "a", "fire", "m1 m2 m3 m4", 0, 10),
        S("orb", "a", "water", "m5 m6 m7 m8", 0, 9),
        S("orb", "a", "grass", "m5 m6 m7 m9", 0, 9),
    ]}
    assert predictor.top("testmon").item == "orb"


def test_formes_and_unknown_species(predictor):
    predictor.observe(mon("trick", species="Testmon-Mega"))
    assert predictor.top("testmon").item == "choicescarf"
    assert predictor.belief("missingno") == [] and predictor.top("missingno") is None


def test_the_shipped_prior():
    sets, aliases = load_prior()
    assert len(sets) > 500
    assert all(s.as_lead + s.not_lead > 0 and 1 <= len(s.moves) <= 4 for rows in sets.values() for s in rows)
    assert set(aliases.values()) <= set(sets) and not set(aliases) & set(sets)
    assert aliases["ogerponcornerstonetera"] == "ogerponcornerstone"
