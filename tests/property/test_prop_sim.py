"""Properties of the fast battle simulator (arena.sim), and the two engines' shared step contract.

Stateful testing (RuleBasedStateMachine) drives a battle turn by turn on ``DeterministicEngine`` and checks the
invariants after every step. The Showdown simulator is compared with the fast engine on the *shape* of the contract
(purity, team conservation, HP bounds, winner rule), not on its random outcomes; that needs Node and a built Showdown.
"""

import copy

import pytest
from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule, run_state_machine_as_test
from hypothesis import given

from agents.max_power.agent import MaxPowerBot
from agents.random.agent import RandomBot
from agents.v0_heuristic.agent import HeuristicBot
from arena.sim import BattleSimulator, create_sample_team
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine, battle_winner
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState

from prop_strategies import view_pairs

BOTS = {"random": RandomBot, "max": MaxPowerBot, "heuristic": HeuristicBot}


@settings(max_examples=25)
@given(st.sampled_from(sorted(BOTS)), st.sampled_from(sorted(BOTS)), st.integers(0, 10**6))
def test_a_battle_ends_consistently_and_is_reproducible_per_seed(a, b, seed):
    import random

    def play():
        random.seed(seed)  # RandomBot draws from the global RNG
        return BattleSimulator(max_turns=60, seed=seed).run_battle(BOTS[a]("A"), BOTS[b]("B"), battle_id="b")

    r = play()
    assert 1 <= r.turns <= 60 and 0 <= r.p1_fainted <= 3 and 0 <= r.p2_fainted <= 3
    if r.p1_fainted < r.p2_fainted:
        assert r.winner == "A"
    elif r.p2_fainted < r.p1_fainted:
        assert r.winner == "B"
    else:
        assert r.winner == "draw"
    assert r.protocol[-1].startswith("|win|") or r.protocol[-2].startswith("|win|")
    again = play()
    assert (again.winner, again.turns, again.protocol) == (r.winner, r.turns, r.protocol)


def test_bug_39_different_seeds_give_different_battles():
    """#39 (947d950): every battle used expected damage, so 100 matches were 2 distinct games."""
    results = set()
    for seed in range(12):
        r = BattleSimulator(max_turns=60, seed=seed).run_battle(HeuristicBot("A"), HeuristicBot("B"), battle_id="b")
        results.add(tuple(r.protocol))
    assert len(results) >= 6


def test_bug_53_each_side_has_its_own_field():
    """#53 (02b33d8): one BattleField was shared by both sides in the sim's views."""
    sim_views = []

    class Spy(RandomBot):
        def choose_action(self, state):
            sim_views.append(state)
            return super().choose_action(state)

    BattleSimulator(max_turns=2, seed=1).run_battle(Spy("A"), Spy("B"), battle_id="b")
    a, b = sim_views[0], sim_views[1]
    assert a.field is not b.field


class Battle(RuleBasedStateMachine):
    """A battle on the fast engine, one turn per rule, with random seeds and (legal) random actions."""

    @initialize(seed=st.integers(0, 10**6))
    def start(self, seed):
        t1, t2 = create_sample_team("P1"), create_sample_team("P2")
        self.engine = DeterministicEngine(seed)
        self.teams = (t1, t2)
        self.s1 = BattleState("b", 1, t1[0], t1, t2[0], [copy.deepcopy(t2[0])], BattleField(), can_terastallize=True, opponent_team_size=3)
        self.s2 = BattleState("b", 1, t2[0], t2, t1[0], [copy.deepcopy(t1[0])], BattleField(), can_terastallize=True, opponent_team_size=3)
        self.done, self.turns, self.hp = False, 0, {}

    @rule(data=st.data())
    def play_a_turn(self, data):
        if self.done:
            return
        a1 = data.draw(st.sampled_from(self.s1.get_legal_actions() or [Action.create_move("struggle")]))
        a2 = data.draw(st.sampled_from(self.s2.get_legal_actions() or [Action.create_move("struggle")]))
        before = copy.deepcopy((self.s1, self.s2))
        r = self.engine.step(self.s1, self.s2, a1, a2)
        assert (self.s1, self.s2) == before  # purity
        self.s1, self.s2, self.turns = r.state1, r.state2, self.turns + 1
        self.done = r.winner is not None
        assert r.winner == battle_winner(r.state1, r.state2)

    @invariant()
    def hp_is_bounded_and_nobody_revives(self):
        if not hasattr(self, "s1"):
            return
        for tag, st_ in (("1", self.s1), ("2", self.s2)):
            for p in st_.team:
                assert 0 <= p.current_hp <= p.max_hp
                key = (tag, p.species)
                assert p.current_hp <= self.hp.get(key, p.max_hp)  # no healing, no revival
                self.hp[key] = p.current_hp

    @invariant()
    def active_is_on_the_team_and_views_agree(self):
        if not hasattr(self, "s1"):
            return
        for v in (self.s1, self.s2):
            assert v.active_pokemon is None or any(p is v.active_pokemon for p in v.team)
            assert len(v.team) == 3
        if self.turns:
            assert self.s1.opponent_active is self.s2.active_pokemon and self.s2.opponent_active is self.s1.active_pokemon

    @invariant()
    def a_decided_battle_has_a_side_with_no_pokemon_left(self):
        if getattr(self, "done", False):
            assert all(p.is_fainted for p in self.s1.team) or all(p.is_fainted for p in self.s2.team)

    @invariant()
    def a_battle_is_bounded(self):
        assert getattr(self, "turns", 0) <= 200


def test_stateful_battle_on_the_fast_engine():
    run_state_machine_as_test(Battle, settings=settings(max_examples=40, stateful_step_count=25, deadline=None))


# --- the Showdown simulator honours the same contract --------------------------------------------------

showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown")


@pytest.fixture(scope="module")
def sd_engine():
    with ShowdownSimEngine(seed=3) as e:
        yield e


def sd_pair():
    """Real Gen 9 species and moves, so Showdown can play them."""
    from pkmn_engine.state import MoveInfo, PokemonState

    def mon(name, types, moves):
        return PokemonState(name, types, 300, 300, level=80, item="leftovers", ability="pressure",
                            stats={"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200},
                            moves=[MoveInfo(m, m, t, bp, 1.0, "physical") for m, t, bp in moves])

    a = mon("garchomp", ("dragon", "ground"), [("earthquake", "ground", 100), ("outrage", "dragon", 120)])
    b = mon("tyranitar", ("rock", "dark"), [("stoneedge", "rock", 100), ("crunch", "dark", 80)])
    return a, b


@showdown
@settings(max_examples=12)
@given(st.integers(0, 1), st.integers(0, 1), st.integers(1, 300), st.integers(1, 300))
def test_showdown_step_is_pure_conserves_teams_bounds_hp_and_agrees_on_the_winner(sd_engine, i, j, hp1, hp2):
    a, b = sd_pair()
    a.current_hp, b.current_hp = hp1, hp2
    s1 = BattleState("t", 3, a, [a], b, [b], BattleField())
    s2 = BattleState("t", 3, b, [b], a, [a], BattleField())
    a1, a2 = Action.create_move(a.moves[i].id), Action.create_move(b.moves[j].id)
    before = copy.deepcopy((s1, s2))
    r = sd_engine.step(s1, s2, a1, a2)
    assert (s1, s2) == before
    for old, new in ((s1, r.state1), (s2, r.state2)):
        assert [p.species for p in new.team] == [p.species for p in old.team]
        assert all(0 <= n.current_hp <= n.max_hp for o, n in zip(old.team, new.team))  # not 'no healing': Leftovers heals on Showdown
    assert r.winner == battle_winner(r.state1, r.state2)
    assert r.state1.opponent_active is r.state2.active_pokemon  # the views agree (#128)
    assert any(p is r.state1.opponent_active for p in r.state1.opponent_revealed_team)




