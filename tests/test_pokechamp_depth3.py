"""Pruned search deeper than two turns, and the separate reply count (``search._deepen``). Free, no engine needed."""

import pytest

from agents.pokechamp import search
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from tests.test_pokechamp import lethal_position
from tests.test_pokechamp_depth2 import Clock, PathEngine, path_roles


def score(path):  # arbitrary, and not symmetric in actions or turns
    return sum((ord(a) * 7 + ord(b) * 3) % 11 * (k + 1) for k, (a, b) in enumerate(path))


FIRST_TURN = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}


def first_turn_roles():
    return path_roles(lambda path: FIRST_TURN[path[0][0]][path[0][1]] if len(path) == 1 else 0)


def legacy_pruned_values(engine, state, opp_state, roles, reduce, samples, top_k, samples2):
    """``_pruned_values`` as it was before depth 3 (the budget and trace bookkeeping left out)."""
    keep = {}
    first = search._action_values(engine, state, opp_state, 1, roles, reduce, samples, keep=keep)
    if not keep:
        return first
    pair_values, rounds, pairs = keep["pair_values"], keep["rounds"], keep["pairs"]
    index = {pair: k for k, pair in enumerate(pairs)}
    ranked = sorted(range(len(first)), key=lambda i: -first[i][1])
    values = {}
    for i in ranked[:top_k]:
        worst_first = sorted(range(len(keep["replies"])), key=lambda j: pair_values[i][j])
        per_reply = []
        for j in worst_first[:top_k]:
            outcomes = [r[index[i, j]] for r in rounds[:samples2]]
            per_reply.append(sum(
                search._terminal_value(o.winner, 2) if o.winner
                else search.search(engine, o.state1, o.state2, 1, roles, reduce, samples2, interruptible=True)
                for o in outcomes) / len(outcomes))
        values[i] = reduce(per_reply)
    return [(keep["candidates"][i], values[i]) for i in sorted(values)]


@pytest.mark.parametrize("top_k,samples,samples2", [(1, 1, 1), (2, 1, 1), (3, 1, 1), (2, 3, 2), (2, 2, 3)])
def test_depth_2_is_the_old_search_step_for_step(top_k, samples, samples2):
    winners = {(("a", "x"), ("b", "y")): "p1", (("b", "y"),): "p2", (("c", "x"), ("a", "x")): "p2"}
    old_engine, new_engine = PathEngine(winners), PathEngine(winners)
    old = legacy_pruned_values(old_engine, (), (), path_roles(score), min, samples, top_k, samples2)
    new = search._pruned_values(new_engine, (), (), path_roles(score), min, samples, top_k=top_k, samples2=samples2)
    assert new == old
    assert new_engine.steps == old_engine.steps


def test_top_k_replies_defaults_to_top_k():
    old_engine, new_engine = PathEngine(), PathEngine()
    search._pruned_values(old_engine, (), (), first_turn_roles(), min, 1, top_k=2, samples2=1)
    search._pruned_values(new_engine, (), (), first_turn_roles(), min, 1, top_k=2, samples2=1, top_k_replies=2)
    assert new_engine.steps == old_engine.steps


def test_top_k_replies_is_kept_separately_from_top_k():
    engine = PathEngine()
    values = search._pruned_values(engine, (), (), first_turn_roles(), min, 1, top_k=2, samples2=1, top_k_replies=1)
    assert [a.choice for a, _ in values] == ["a", "b"]
    assert len(engine.steps) == 6 + 2 * 1 * 6  # 2 actions x 1 reply x 6 pairs after the first turn
    assert {s for s in engine.steps if s} == {(("a", "y"),), (("b", "y"),)}  # each against its worst reply

    engine = PathEngine()
    search._pruned_values(engine, (), (), first_turn_roles(), min, 1, top_k=1, samples2=1, top_k_replies=2)
    assert {s for s in engine.steps if s} == {(("b", "y"),), (("b", "x"),)}  # one action, both replies


def test_depth_3_searches_every_kept_pair_two_more_turns():
    engine = PathEngine()
    search._pruned_values(engine, (), (), path_roles(score), min, 1, top_k=2, samples2=1, depth=3)
    by_length = {}
    for position in engine.steps:
        by_length[len(position)] = by_length.get(len(position), 0) + 1
    # Root: 6 pairs. 2 actions x 2 replies = 4 kept pairs, each a depth-2 search: its own 6 pairs, then 4 kept
    # pairs, each a depth-1 search of 6 pairs. Rounds: 1 + 4 * (1 + 4) = 21, so 126 steps.
    assert by_length == {0: 6, 1: 4 * 6, 2: 16 * 6}
    assert len(engine.steps) == 21 * 6
    second_turn = {p for p in engine.steps if len(p) == 1}
    assert len(second_turn) == 4  # only the kept pairs' positions were searched again
    third_turn = {p for p in engine.steps if len(p) == 2}
    assert len(third_turn) == 16 and all(p[:1] in second_turn for p in third_turn)


def test_depth_3_cost_follows_the_formula_in_the_docstring():
    engine = PathEngine()
    search._pruned_values(engine, (), (), path_roles(score, ours="abcd", theirs="xyz"), min, 4, top_k=2, samples2=2,
                          depth=3, top_k_replies=2)
    pairs = 12
    rounds = 4 + (2 * 2) * 2 * (2 + (2 * 2) * 2 * 2)  # R(3, 4) with k = 4 and samples2 = 2
    assert len(engine.steps) == rounds * pairs


def test_depth_3_with_room_for_every_pair_equals_the_full_search_with_samples2_below_the_root():
    full = search._action_values(PathEngine(), (), (), 3, path_roles(score))
    pruned = search._pruned_values(PathEngine(), (), (), path_roles(score), min, 1, top_k=3, samples2=1, depth=3)
    assert pruned == full


def test_depth_3_split_k_keeps_fewer_replies_at_every_level():
    engine = PathEngine()
    search._pruned_values(engine, (), (), path_roles(score), min, 1, top_k=2, samples2=1, depth=3, top_k_replies=1)
    # Root keeps 2 pairs; each depth-2 search keeps 2 pairs: 1 + 2 * (1 + 2) = 7 rounds
    assert len(engine.steps) == 7 * 6


def test_a_win_scores_by_the_turns_left_at_depth_3():
    roles = path_roles(lambda path: 0, ours="ab", theirs="x")
    engine = PathEngine({(("a", "x"),): "p1",
                         (("b", "x"), ("a", "x")): "p1",
                         (("b", "x"), ("b", "x"), ("a", "x")): "p1"})
    values = {a.choice: v for a, v in search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1, depth=3)}
    assert values["a"] == search._terminal_value("p1", 3) == 1003
    assert values["b"] == search._terminal_value("p1", 2) == 1002  # b's best line wins a turn later


def test_a_win_on_the_last_turn_scores_depth_1():
    roles = path_roles(lambda path: 0, ours="ab", theirs="x")
    engine = PathEngine({(("b", "x"), ("b", "x"), ("a", "x")): "p1"})
    values = {a.choice: v for a, v in search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1, depth=3)}
    assert values["b"] == search._terminal_value("p1", 1) == 1001
    assert values["a"] == 0.0


def test_a_loss_on_the_second_turn_of_a_depth_3_search_scores_depth_2():
    roles = path_roles(lambda path: 0, ours="ab", theirs="x")
    engine = PathEngine({(("a", "x"), ("a", "x")): "p2", (("a", "x"), ("b", "x")): "p2"})
    values = {a.choice: v for a, v in search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1, depth=3)}
    assert values["a"] == search._terminal_value("p2", 2) == -1002
    assert values["b"] == 0.0


def budgeted(ms, tick, trace=None):
    roles = path_roles(lambda path: {"a": 3, "b": 2, "c": 1}[path[0][0]] if len(path) == 1 else 0)
    roles.budget = search.Budget(deadline=ms / 1000.0, clock=Clock(tick))
    roles.trace = trace
    return roles


def test_unlimited_budget_at_depth_3_gives_the_same_values_and_reports_done():
    trace = search.DecisionTrace()
    roles = budgeted(10**9, 0.001, trace)
    values = search._pruned_values(PathEngine(), (), (), roles, min, 1, top_k=2, samples2=1, depth=3)
    plain = search._pruned_values(PathEngine(), (), (), path_roles(lambda p: {"a": 3, "b": 2, "c": 1}[p[0][0]] if len(p) == 1 else 0),
                                  min, 1, top_k=2, samples2=1, depth=3)
    assert values == plain
    assert roles.budget.depth2_completed is True and trace.depth2_completed is True


class ExpiringEngine(PathEngine):
    """Makes time run out the first time a step starts from a position ``expire_at`` turns in."""

    def __init__(self, clock, expire_at):
        super().__init__()
        self.clock, self.expire_at = clock, expire_at

    def step(self, s1, s2, a1, a2):
        if len(s1) == self.expire_at:
            self.clock.now = 1.0
        return super().step(s1, s2, a1, a2)


@pytest.mark.parametrize("expire_at", [1, 2])
def test_budget_running_out_during_a_deeper_turn_returns_the_depth_1_values(expire_at):
    trace = search.DecisionTrace()
    roles = path_roles(lambda path: {"a": 3, "b": 2, "c": 1}[path[0][0]] if len(path) == 1 else 0)
    clock = type("C", (), {"now": 0.0, "__call__": lambda self: self.now})()
    roles.budget = search.Budget(deadline=0.5, clock=clock)
    roles.trace = trace
    engine = ExpiringEngine(clock, expire_at)
    values = search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1, depth=3)
    assert [(a.choice, v) for a, v in values] == [("a", 3.0), ("b", 2.0), ("c", 1.0)]  # depth-1 values, every action
    assert roles.budget.depth2_completed is False and trace.depth2_completed is False
    # It stopped soon after the clock ran out rather than finishing the 126-step search
    assert len(engine.steps) < 126


def test_budget_already_spent_after_depth_1_skips_every_deeper_turn_at_depth_3():
    roles = budgeted(0, 0.001)
    engine = PathEngine()
    search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1, depth=3)
    assert len(engine.steps) == 6
    assert roles.budget.depth2_completed is False


def test_settings_read_the_reply_count_from_the_environment(monkeypatch):
    for name in ("POKECHAMP_DEPTH", "POKECHAMP_TOPK", "POKECHAMP_TOPK_REPLIES", "POKECHAMP_SAMPLES2"):
        monkeypatch.delenv(name, raising=False)
    assert search.depth_settings() == (1, 3, 2)  # unchanged: still a triple
    assert search.replies_setting(3) == 3
    monkeypatch.setenv("POKECHAMP_TOPK", "2")
    monkeypatch.setenv("POKECHAMP_TOPK_REPLIES", "4")
    monkeypatch.setenv("POKECHAMP_DEPTH", "3")
    assert search.depth_settings() == (3, 2, 2)
    assert search.replies_setting(2) == 4
    monkeypatch.setenv("POKECHAMP_TOPK_REPLIES", "0")
    assert search.replies_setting(2) == 1  # at least one reply, or the reduce would be empty


def test_minimax_passes_depth_and_reply_count_to_the_pruned_search(monkeypatch):
    monkeypatch.setattr(search, "opponent_view", lambda state, engine=None: ())
    direct, via_minimax = PathEngine(), PathEngine()
    search._pruned_values(direct, (), (), path_roles(score), min, 1, top_k=2, samples2=1, depth=3, top_k_replies=1)
    search.minimax((), 3, path_roles(score), via_minimax, top_k=2, samples2=1, top_k_replies=1)
    assert via_minimax.steps == direct.steps


def test_minimax_depth_3_without_pruning_searches_every_pair(monkeypatch):
    monkeypatch.setattr(search, "opponent_view", lambda state, engine=None: ())
    engine = PathEngine()
    search.minimax((), 3, path_roles(score, ours="ab", theirs="xy"), engine, top_k=0)
    assert len(engine.steps) == 4 + 16 + 64  # 4 pairs, each searched 4 more, each searched 4 more


def test_minimax_depth_3_with_pruning_finds_the_ko_with_heuristic_roles():
    engine = DeterministicEngine(seed=42)
    roles = search.heuristic_roles(engine)
    roles.budget = search.Budget.start(60_000)
    action = search.minimax(lethal_position(), 3, roles, engine, top_k=2, samples2=1, top_k_replies=1)
    assert action == Action.create_move("shadowball")
    assert roles.budget.depth2_completed is True
