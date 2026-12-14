"""ArceusRank (#198): Arceus whose choice of the actions it deepens adds a rank net's score. Free, on the fast sim."""

import gzip
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from agents.arceus.agent import Arceus  # noqa: E402
from agents.arceus_rank import agent as rank_agent  # noqa: E402
from agents.arceus_rank.agent import ArceusRank, centered_scores  # noqa: E402
from agents.pokechamp import search  # noqa: E402
from agents.tinypolicy import encoder as enc  # noqa: E402
from agents.tinypolicy.rank_net import RankNet, TrainOptions  # noqa: E402
from agents.tinypolicy.vocab import Vocabs  # noqa: E402
from arena.decision_log import state_from_dict  # noqa: E402
from pkmn_engine.deterministic import DeterministicEngine  # noqa: E402
from tests.test_pokechamp_depth2 import PathEngine, path_roles  # noqa: E402

FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"


def save_checkpoint(path, seed=0, dropout=0.3):
    """A small untrained rank net, saved as ``rank_net.run`` saves one (with dropout, as training uses)."""
    torch.manual_seed(seed)
    opts = TrainOptions(hidden=(16, 16), d_embed=4, dropout=dropout)
    net = RankNet(Vocabs.load().sizes(), d_embed=opts.d_embed, hidden=opts.hidden, dropout=opts.dropout,
                  id_dropout=opts.id_dropout)
    torch.save({"kind": "rank_net_v1", "encoder": enc.layout(), "vocab_sizes": Vocabs.load().sizes(),
                "options": asdict(opts), "state_dict": net.state_dict()}, str(path))
    return path


def states(n=6):
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    return [state_from_dict(r["state"]) for r in rows if len(r["legal"]) >= 3][:n]


def test_a_zero_bonus_keeps_the_plain_pruning():
    first_turn = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}
    score = lambda path: first_turn[path[0][0]][path[0][1]] if len(path) == 1 else len(path)  # noqa: E731
    plain_engine, zero_engine = PathEngine(), PathEngine()
    plain = search._pruned_values(plain_engine, (), (), path_roles(score), min, 1, top_k=2, samples2=1)
    roles = path_roles(score)
    roles.rank_bonus = lambda state, actions: [0.0] * len(actions)
    zero = search._pruned_values(zero_engine, (), (), roles, min, 1, top_k=2, samples2=1)
    assert zero == plain and zero_engine.steps == plain_engine.steps


def test_the_bonus_changes_which_actions_are_deepened_and_nothing_else():
    first_turn = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}
    score = lambda path: first_turn[path[0][0]][path[0][1]] if len(path) == 1 else 0  # noqa: E731
    roles = path_roles(score)
    seen = []

    def bonus(state, actions):
        seen.append([a.choice for a in actions])
        return [0.0, -10.0, 10.0]  # a stays, b drops, c comes in

    roles.rank_bonus = bonus
    engine = PathEngine()
    values = search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1)
    assert [a.choice for a, _ in values] == ["a", "c"]
    assert seen == [["a", "b", "c"]]  # called once, at the root
    assert {s for s in engine.steps if len(s) == 1} == {(("a", "x"),), (("a", "y"),), (("c", "x"),), (("c", "y"),)}


def test_centered_scores():
    assert centered_scores(np.array([1.0, 3.0, 5.0]), [0, 2, None]) == [-2.0, 2.0, 0.0]
    assert centered_scores(np.array([1.0]), [None]) == [0.0]


def test_it_loads_the_checkpoint_and_scores_the_legal_candidates(tmp_path):
    bot = ArceusRank(checkpoint=save_checkpoint(tmp_path / "rank_net.pt"), lam=0.5)
    assert isinstance(bot.net, RankNet) and not bot.net.training
    state = states(1)[0]
    legal = state.get_legal_actions()
    scores = bot.scores(state, legal)
    assert len(scores) == len(legal) and all(np.isfinite(scores))
    assert abs(sum(scores)) < 1e-4  # centred over the candidates
    bonus = bot.rank_bonus()
    assert bonus is not None and bonus(state, legal) == pytest.approx([0.5 * s for s in scores])


def test_a_missing_or_wrong_checkpoint_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        ArceusRank(checkpoint=tmp_path / "none.pt")
    torch.save({"kind": "value_net_v0"}, str(tmp_path / "other.pt"))
    with pytest.raises(ValueError):
        ArceusRank(checkpoint=tmp_path / "other.pt")


def test_the_environment_sets_the_checkpoint_and_lambda(tmp_path, monkeypatch):
    path = save_checkpoint(tmp_path / "rank_net.pt")
    monkeypatch.setenv(rank_agent.CHECKPOINT_ENV, str(path))
    monkeypatch.setenv(rank_agent.LAMBDA_ENV, "0.25")
    bot = ArceusRank()
    assert bot.checkpoint == path and bot.lam == 0.25
    assert (bot.depth, bot.top_k, bot.top_k_replies, bot.samples, bot.samples2) == (2, 2, 2, 8, 2)


def test_at_lambda_0_it_plays_plain_arceuss_move(tmp_path):
    path = save_checkpoint(tmp_path / "rank_net.pt")
    for state in states():
        plain, ranked = Arceus(), ArceusRank(checkpoint=path, lam=0.0)
        assert ranked.rank_bonus() is None
        for bot in (plain, ranked):
            bot._engine = DeterministicEngine(seed=42)
        assert ranked.choose_action(state) == plain.choose_action(state)


def test_with_a_lambda_the_agent_asks_for_the_bonus_at_each_searched_root(tmp_path):
    path = save_checkpoint(tmp_path / "rank_net.pt", seed=3)
    calls = []
    for state in states():
        bot = ArceusRank(checkpoint=path, lam=1e6)
        bot._engine = DeterministicEngine(seed=42)
        original = bot.scores
        bot.scores = lambda s, a, original=original: calls.append(len(a)) or original(s, a)
        bot.choose_action(state)
    assert calls and all(n >= 2 for n in calls)
