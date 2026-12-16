"""ArceusUnseen: Arceus plus a leaf term for how our surviving team matches up against unseen opponent Pokémon."""

import copy
from pathlib import Path

import pytest

import agents.arceus_unseen.agent as unseen
from agents.arceus.agent import Arceus
from agents.arceus_unseen.agent import ArceusUnseen, UnseenMatchup, candidate_pool
from arena.decision_log import read_decisions, state_from_dict

FIXTURE = Path(__file__).parent / "fixtures" / "tinypolicy_decisions.jsonl.gz"


def positions():
    seen = set()
    for row in read_decisions([FIXTURE]):
        state = state_from_dict(row["state"])
        key = (row["battle_id"], row["side"], row["turn"])
        if key in seen or state.opponent_active is None or state.opponent_team_size is None:
            continue
        seen.add(key)
        yield state


def early_position():
    return next(s for s in positions() if s.turn_number <= 3 and s.opponent_team_size - len(s.opponent_revealed_team) >= 3)


def test_it_plays_arceus_s_search_with_arceus_s_settings():
    a, b = ArceusUnseen(), Arceus()
    assert a.name == "ArceusUnseen"
    assert (a.depth, a.top_k, a.top_k_replies, a.samples, a.samples2, a.budget_ms) == (
        b.depth, b.top_k, b.top_k_replies, b.samples, b.samples2, b.budget_ms)
    assert a.reduce is min


def test_the_pool_holds_every_role_of_the_random_battle_table():
    pool = candidate_pool()
    assert len({species for _, species, _ in pool}) > 400
    assert all(mon.moves and mon.stats["hp"] == mon.current_hp for _, _, mon in pool)


def run_search(monkeypatch, state, coefficient):
    seen = {}

    def fake_minimax(state, depth, roles, engine, **kwargs):
        seen["roles"] = roles
        return "chosen"

    monkeypatch.setattr(unseen, "minimax", fake_minimax)
    bot = ArceusUnseen()
    bot.coefficient = coefficient
    assert bot._search(state, object(), None) == "chosen"
    return seen["roles"]


def test_a_zero_coefficient_leaves_the_leaf_score_as_arceus_has_it(monkeypatch):
    state = early_position()
    from agents.v1_search.agent import SearchBot

    bot = SearchBot()
    opp = bot._opponent_view(state)
    plain = bot.evaluate_state(state, opp)
    assert run_search(monkeypatch, state, 0.0).evaluate(state, opp) == pytest.approx(plain)
    on = run_search(monkeypatch, state, 0.5).evaluate(state, opp)
    assert on != pytest.approx(plain)


def test_the_term_scales_with_the_unseen_count_and_ignores_revealed_species():
    state = early_position()
    matchup = UnseenMatchup(state)
    assert matchup.unseen == state.opponent_team_size - len(state.opponent_revealed_team) >= 3
    assert matchup.ready and matchup.term(state) != 0.0
    done = copy.deepcopy(state)
    done.opponent_team_size = len(done.opponent_revealed_team)
    assert UnseenMatchup(done).term(done) == 0.0
    shown = {unseen._id(m.species) for m in state.opponent_revealed_team}
    bases = {species: base for base, species, _ in candidate_pool()}
    assert matchup.candidates and not shown & matchup.candidates
    assert not shown & {bases[s] for s in matchup.candidates}


def test_a_leaf_that_loses_our_pokemon_scores_lower():
    state = early_position()
    matchup = UnseenMatchup(state)
    whole = matchup.term(state)
    for victim in range(len(state.team)):
        after = copy.deepcopy(state)
        after.team[victim].current_hp = 0
        assert matchup.term(after) <= whole + 1e-9
    wiped = copy.deepcopy(state)
    for mon in wiped.team:
        mon.current_hp = 0
    assert matchup.term(wiped) == -matchup.unseen


def test_the_term_depends_on_which_pokemon_we_keep():
    state = early_position()
    matchup = UnseenMatchup(state)
    values = set()
    for keep in range(len(state.team)):
        after = copy.deepcopy(state)
        for i, mon in enumerate(after.team):
            if i != keep:
                mon.current_hp = 0
        values.add(round(matchup.term(after), 6))
    assert len(values) > 1


def test_a_lookahead_engine_that_fails_falls_back_to_the_fast_sim():
    from arena.sim import create_sample_team
    from pkmn_engine.state import BattleField, BattleState

    class Broken:
        def step(self, *a, **k):
            raise RuntimeError("Unidentified species: p1cinderace")
        step_many = step

    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    me, opp = team1[0], team2[0]
    state = BattleState("b", 1, me, list(team1), opp, [opp], BattleField(), opponent_team_size=6)
    agent = ArceusUnseen()
    agent._engine = Broken()
    assert agent.choose_action(state) in state.get_legal_actions()
