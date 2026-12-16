"""ArceusFitted: Arceus with a re-weighted leaf score. Off by default, and the terms add back up to SearchBot's score."""

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from agents.arceus.agent import Arceus
from agents.arceus_fitted import agent as fitted_module
from agents.arceus_fitted.agent import ArceusFitted, load_weights
from agents.arceus_fitted.features import COLUMNS, HAND_WEIGHTS, TERMS, leaf_features
from agents.v1_search.agent import SearchBot
from arena.sim import create_sample_team
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState


def position(turn=3, hp=1.0):
    team1, team2 = create_sample_team("p1"), create_sample_team("p2")
    me, opp = team1[0], team2[0]
    opp.current_hp = max(1, int(opp.max_hp * hp))
    return BattleState("battle-1", turn, me, list(team1), opp, [opp], BattleField())


def make(cls=ArceusFitted, **kwargs):
    agent = cls()
    agent._engine = DeterministicEngine(seed=11)
    for key, value in kwargs.items():
        setattr(agent, key, value)
    return agent


def test_the_terms_with_hand_weights_are_searchbots_evaluation():
    bot = SearchBot()
    for turn, hp in ((1, 1.0), (4, 0.4), (9, 0.05)):
        state = position(turn, hp)
        opp_state = bot._opponent_view(state)
        row = leaf_features(bot, state, opp_state)
        assert len(row) == len(COLUMNS)
        by_hand = sum(HAND_WEIGHTS[t] * v for t, v in zip(TERMS, row))
        assert by_hand == pytest.approx(bot.evaluate_state(state, opp_state), abs=1e-9)


def test_the_opponent_count_is_its_revealed_team_not_six():
    bot = SearchBot()
    state = position()
    row = dict(zip(COLUMNS, leaf_features(bot, state, bot._opponent_view(state))))
    assert row["revealed"] == 1.0


def test_with_no_weights_and_no_log_it_plays_what_arceus_plays(monkeypatch):
    monkeypatch.setenv("ARCEUS_FITTED_WEIGHTS", "none")
    monkeypatch.delenv("ARCEUS_FITTED_LOG", raising=False)
    state = position()
    plain, fitted = make(Arceus), make()
    assert fitted.weights is None and fitted.leaf_log == ""
    assert fitted.choose_action(state) == plain.choose_action(state)


def test_it_plays_a_legal_action_with_fitted_weights(tmp_path):
    weights = {t: 1.0 for t in TERMS}
    path = tmp_path / "w.json"
    path.write_text(json.dumps({"weights": weights}))
    assert load_weights(str(path)) == weights
    state = position()
    assert make(weights=weights).choose_action(state) in state.get_legal_actions()


def test_weights_that_equal_the_hand_tuned_ones_change_no_choice():
    state = position()
    assert make(weights=dict(HAND_WEIGHTS)).choose_action(state) == make(weights=None).choose_action(state)


def test_the_log_records_leaves_and_leaves_the_move_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCEUS_FITTED_WEIGHTS", "none")
    state = position()
    plain = make(leaf_log="").choose_action(state)
    logged = make(leaf_log=str(tmp_path))
    assert logged.choose_action(state) == plain
    (file,) = tmp_path.glob("*.jsonl")
    (line,) = file.read_text().splitlines()
    record = json.loads(line)
    assert record["battle_id"] == "battle-1" and record["columns"] == list(COLUMNS)
    assert 0 < len(record["leaves"]) == min(fitted_module.LEAVES_LOGGED, record["n_leaves"])
    assert all(len(row) == len(COLUMNS) for row in record["leaves"])


def test_a_missing_weights_file_is_the_hand_tuned_score(monkeypatch, tmp_path):
    monkeypatch.setenv("ARCEUS_FITTED_WEIGHTS", str(tmp_path / "nope.json"))
    assert load_weights() is None


def _fit_module():
    spec = importlib.util.spec_from_file_location("fit_leaf_weights", Path(__file__).resolve().parent.parent / "scripts" / "fit_leaf_weights.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_fit_recovers_weights_and_beats_the_hand_score_on_held_out_battles(tmp_path):
    fit = _fit_module()
    rng = np.random.default_rng(0)
    truth = np.array([0.4, 0.4, 0.4, 0.0, 0.4, 0.4, 0.4, 0.1, 0.0, 0.0])
    truth[3] = 1.5  # the active HP term the hand-tuned score lacks
    data = fit.Leaves()
    rows, y, w, battle, decision = [], [], [], [], []
    for b in range(300):
        for t in range(6):
            centre = rng.normal(size=len(COLUMNS))
            centre[-1] = rng.integers(1, 6)
            x = centre + 0.1 * rng.normal(size=(5, len(COLUMNS)))
            label = float(rng.random() < 1 / (1 + np.exp(-(centre @ truth))))
            for row in x:
                rows.append(row), y.append(label), w.append(1 / 5), battle.append(f"b{b}"), decision.append((f"b{b}", t))
    data.X, data.y, data.w, data.battle, data.decision = np.array(rows), np.array(y), np.array(w), battle, decision
    report = fit.evaluate(data, 0.25, 0, [0.1, 10.0], 200)
    assert report["battles"] == {"train": 225, "held_out": 75}
    assert set(report["train_battles"]).isdisjoint(report["held_out_battles"])
    assert report["models"]["fitted"]["log_loss"] < report["models"]["constant"]["log_loss"]
    assert report["models"]["fitted"]["log_loss_minus_hand"]["value"] < 0
    assert report["weights_hand_units"]["active_hp"] > 0
