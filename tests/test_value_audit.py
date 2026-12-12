"""The decision-change audit's helpers (agents/tinypolicy/value_audit.py). The searches themselves need Showdown."""

import json

import numpy as np
import pytest

from agents.tinypolicy.value_audit import decision_seed, pooled_demeaned_spearman, safe_name, spearman, summarize, unseen
from agents.tinypolicy.value_leaf import agent_view
from agents.v1_search.agent import SearchBot
from tests.test_tinypolicy import hand_state, move


def test_agent_view_drops_sampled_opponent_moves_and_keeps_aliasing():
    state = hand_state()
    opp = state.opponent_active
    drawn = move("shadowball", "ghost", 80, "special")
    drawn.sampled = True
    opp.moves.append(drawn)
    view = agent_view(state)
    assert [m.id for m in view.opponent_active.moves] == ["makeitrain"]
    assert view.opponent_active is view.opponent_revealed_team[0]
    assert [m.id for m in state.opponent_active.moves] == ["makeitrain", "shadowball"]  # the input is not changed
    assert view.team is state.team


def test_agent_view_is_the_state_itself_with_nothing_sampled():
    state = hand_state()
    assert agent_view(state) is state


def test_unseen_counts_as_the_dataset_does():
    state = hand_state()  # three opponent Pokémon, one seen
    assert unseen(state, SearchBot()._opponent_view(state)) == 2


def test_spearman_ties_and_constant_input():
    assert spearman(np.array([1.0, 2.0, 3.0, 4.0]), np.array([10.0, 20.0, 30.0, 40.0])) == 1.0
    assert spearman(np.array([1.0, 2.0, 3.0]), np.array([3.0, 2.0, 1.0])) == -1.0
    assert spearman(np.array([1.0, 1.0, 1.0]), np.array([1.0, 2.0, 3.0])) is None
    assert spearman(np.array([1.0, 2.0]), np.array([1.0, 2.0])) is None


def test_seeds_are_fixed_per_decision_and_differ_when_reseeded():
    key = "run/battle-1#3"
    assert decision_seed(key) == decision_seed(key) != decision_seed(key, "/reseeded")
    assert 0 <= decision_seed(key) < 2 ** 31


def test_pooled_correlation_removes_each_decisions_mean(tmp_path):
    # Within each decision the two scores agree perfectly, but the decisions' levels run opposite ways
    for i, (h_level, n_level) in enumerate([(0.0, 100.0), (100.0, 0.0)]):
        h = np.arange(5.0) + h_level
        np.savez(tmp_path / f"{safe_name(f'r/b#{i}')}.npz", heuristic=h, net_logit=np.arange(5.0) + n_level,
                 depth=np.array([1, 1, 1, 2, 2], dtype=np.int8))
    keys = ["r/b#0", "r/b#1"]
    assert pooled_demeaned_spearman(tmp_path, keys) == 1.0
    assert pooled_demeaned_spearman(tmp_path, keys, turn1=True) == 1.0


def test_summary_rates_and_intervals(tmp_path):
    rows = []
    for i in range(10):
        net = "move:b" if i < 2 else "move:a"
        np.savez(tmp_path / f"{safe_name(f'r/b{i}#0')}.npz", heuristic=np.arange(4.0), net_logit=np.arange(4.0),
                 depth=np.array([1, 1, 2, 2], dtype=np.int8))
        rows.append({"key": f"r/b{i}", "index": 0, "opponent": "Mewtwo", "own": True, "logged": "move:a",
                     "current": "move:a", "unseen_adj": "move:a", "value_net": net, "current_reseeded": "move:a",
                     "seconds": {v: 1.0 for v in ("current", "unseen_adj", "value_net", "current_reseeded")},
                     "leaves": 4, "spearman": 1.0, "spearman_turn1": 1.0})
    rows.append({"key": "r/bad", "index": 0, "error": "RuntimeError: no"})
    s = summarize(rows, {"searched_pool": 11}, tmp_path)
    assert s["searched"] == 10 and s["errors"] == 1
    net = s["differs_from_current"]["value_net"]
    assert (net["k"], net["n"], net["rate"]) == (2, 10, 0.2)
    assert net["wilson95"][0] < 0.2 < net["wilson95"][1]
    assert s["differs_from_current"]["unseen_adj"]["k"] == 0
    assert s["current_differs_from_logged"]["k"] == 0
    json.dumps(s)  # the summary is written as JSON


def test_arceus_value_refuses_to_start_without_a_checkpoint(monkeypatch):
    from agents.arceus_value.agent import ArceusValue

    monkeypatch.delenv("ARCEUS_VALUE_NET", raising=False)
    with pytest.raises(RuntimeError, match="ARCEUS_VALUE_NET"):
        ArceusValue()


def test_value_leaf_scores_in_leaf_units(tmp_path):
    import torch

    from agents.tinypolicy import encoder as enc
    from agents.tinypolicy.value_leaf import ValueLeaf
    from agents.tinypolicy.value_net import ValueNet
    from agents.tinypolicy.vocab import Vocabs

    sizes = Vocabs.load().sizes()
    net = ValueNet(sizes, d_embed=0, hidden=(8,))
    torch.save({"encoder": enc.layout(), "vocab_sizes": sizes,
                "config": {"d_embed": 0, "hidden": (8,), "dropout": 0.0},
                "state_dict": net.state_dict()}, str(tmp_path / "value_net.pt"))
    leaf = ValueLeaf(tmp_path / "value_net.pt", fit=(0.5, -1.0))
    state = hand_state()
    logit = float(leaf.logits(leaf.encode([state]))[0])
    assert leaf.score(state, state) == pytest.approx((logit + 1.0) / 0.5, rel=1e-6)
    assert leaf.scores([]) == []
