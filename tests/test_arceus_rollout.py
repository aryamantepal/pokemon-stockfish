"""ArceusRollout: Arceus's search with playouts scoring the second turn's leaves (#140)."""

import agents.arceus_rollout.agent as rollout
from agents.arceus.agent import Arceus
from agents.arceus_rollout.agent import ArceusRollout, Playouts
from agents.pokechamp.search import Roles
from agents.v1_search.agent import SearchBot
from arena.sim import create_sample_team
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState


def _battle():
    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    me, opp = team1[0], team2[0]
    return BattleState("b", 1, me, list(team1), opp, [opp], BattleField())


def test_it_is_arceus_with_the_same_search_settings():
    bot = ArceusRollout()
    base = Arceus()
    assert isinstance(bot, Arceus)
    assert (bot.depth, bot.top_k, bot.top_k_replies, bot.samples, bot.samples2) == (
        base.depth, base.top_k, base.top_k_replies, base.samples, base.samples2)


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ARCEUS_ROLLOUT_H", "4")
    monkeypatch.setenv("ARCEUS_ROLLOUT_N", "3")
    monkeypatch.setenv("ARCEUS_ROLLOUT_BLEND", "0.25")
    bot = ArceusRollout()
    assert (bot.rollout_h, bot.rollout_n, bot.rollout_blend) == (4, 3, 0.25)


def test_no_rollouts_leave_the_search_as_arceus_has_it(monkeypatch):
    for h, blend in (("0", "0.5"), ("3", "0")):
        monkeypatch.setenv("ARCEUS_ROLLOUT_H", h)
        monkeypatch.setenv("ARCEUS_ROLLOUT_BLEND", blend)
        seen = {}

        def fake_minimax(state, depth, roles, engine, **kwargs):
            seen["refine"] = roles.refine
            return "chosen"

        monkeypatch.setattr(rollout, "minimax", fake_minimax)
        bot = ArceusRollout()
        assert bot._search(_battle(), DeterministicEngine(seed=1), None) == "chosen"
        assert seen["refine"] is None


def test_refine_is_unset_by_default_in_the_shared_roles():
    assert Roles(propose=lambda s: [], predict=lambda s: [], evaluate=lambda a, b: 0.0).refine is None


def test_it_plays_a_legal_action(monkeypatch):
    bot = ArceusRollout()
    bot._engine = DeterministicEngine(seed=42)
    state = _battle()
    assert bot.choose_action(state) in state.get_legal_actions()


def test_refine_rolls_out_the_pairs_the_value_rests_on(monkeypatch):
    rolled = []

    class Fake(Playouts):
        def values(self, positions, h, n):
            rolled.append(len(positions))
            return [10.0] * len(positions)

    monkeypatch.setattr(rollout, "Playouts", Fake)
    bot = ArceusRollout()
    bot.rollout_blend, bot.rollout_rows, bot.rollout_replies = 0.5, 1, 1
    refine = bot.refiner(DeterministicEngine(seed=1))
    state = _battle()
    # Action 0's worst reply scores 1 (pair 0, 1) and action 1's scores 0, so action 0 is the best and only it is refined.
    totals = [[3.0, 1.0], [2.0, 0.0]]
    leaves = [(0, 0, (state, state), 3.0), (0, 1, (state, state), 1.0), (1, 0, (state, state), 2.0), (1, 1, (state, state), 0.0)]
    refine(totals, leaves, 1)
    assert rolled == [1]
    assert totals == [[3.0, 1.0 + 0.5 * (10.0 - 1.0)], [2.0, 0.0]]


def test_playouts_score_a_won_battle_and_a_position_after_h_turns():
    engine = DeterministicEngine(seed=3)
    bot = SearchBot(engine=engine)
    state = _battle()
    opp = SearchBot()._opponent_view(state)
    playouts = Playouts(engine, bot, win_value=8.0)
    values = playouts.values([(state, opp)], h=2, n=3)
    assert len(values) == 1 and -8.0 <= values[0] <= 8.0
    assert playouts.values([(state, opp)], h=0, n=1) == [bot.evaluate_state(state, opp)]
