"""Depth-2 search pruned to the best few actions and replies (``search._pruned_values``). Free, no engine needed."""

import pytest

from agents.pokechamp import search
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from tests.test_pokechamp import lethal_position


class PathEngine:
    """A position is the tuple of (ours, theirs) choices played so far. ``winners`` maps a path to who wins there."""

    def __init__(self, winners=None):
        self.steps = []
        self.winners = winners or {}

    def step(self, s1, s2, a1, a2):
        self.steps.append(s1)
        path = s1 + ((a1.choice, a2.choice),)
        return StepResult(state1=path, state2=path, winner=self.winners.get(path))


def path_roles(score, ours="abc", theirs="xy"):
    return search.Roles(
        propose=lambda state: [Action.create_move(c) for c in ours],
        predict=lambda opp: [Action.create_move(c) for c in theirs],
        evaluate=lambda state, opp: float(score(state)),
    )


def test_pruned_search_with_room_for_every_pair_equals_the_full_depth_2_search():
    def score(path):  # arbitrary, and not symmetric in actions or turns
        return sum((ord(a) * 7 + ord(b) * 3) % 11 * (k + 1) for k, (a, b) in enumerate(path))

    full = search._action_values(PathEngine(), (), (), 2, path_roles(score))
    pruned = search._pruned_values(PathEngine(), (), (), path_roles(score), min, 1, top_k=3, samples2=1)
    assert pruned == full


def test_pruning_expands_only_the_best_actions_and_their_worst_replies():
    engine = PathEngine()
    # After one turn (worst case over replies) b scores 3, a 2, c 0. Against a and b, y is the opponent's better reply.
    first_turn = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}
    roles = path_roles(lambda path: first_turn[path[0][0]][path[0][1]] if len(path) == 1 else 0)
    values = search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1)
    assert [a.choice for a, _ in values] == ["a", "b"]  # c never gets a second turn
    assert len(engine.steps) == 6 + 2 * 2 * 6  # the first turn's 6 pairs, then 2 actions x 2 replies x 6 pairs
    assert {s for s in engine.steps if s} == {(("a", "x"),), (("a", "y"),), (("b", "x"),), (("b", "y"),)}


def test_top_k_1_expands_one_reply_per_action():
    engine = PathEngine()
    first_turn = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}
    roles = path_roles(lambda path: first_turn[path[0][0]][path[0][1]] if len(path) == 1 else 0)
    search._pruned_values(engine, (), (), roles, min, 1, top_k=1, samples2=1)
    assert {s for s in engine.steps if s} == {(("b", "y"),)}  # the best action, against its worst reply, and nothing else


def test_pruning_can_drop_the_action_a_full_search_would_pick():
    """The limit of pruning: an action that looks worst after one turn never gets a second."""
    def score(path):
        if len(path) == 1:
            return {"a": 3, "b": 2, "c": 1}[path[0][0]]
        return 10 if path[0][0][0] == "c" else 0  # c sets up a second turn that beats the rest

    full = search._action_values(PathEngine(), (), (), 2, path_roles(score))
    assert max(full, key=lambda p: p[1])[0] == Action.create_move("c")
    pruned = search._pruned_values(PathEngine(), (), (), path_roles(score), min, 1, top_k=2, samples2=1)
    assert [a.choice for a, _ in pruned] == ["a", "b"]


def test_a_win_on_the_first_turn_scores_above_the_same_win_on_the_second():
    roles = path_roles(lambda path: 0, ours="ab", theirs="xy")
    engine = PathEngine({(("a", "x"),): "p1", (("a", "y"),): "p1", (("b", "x"), ("a", "x")): "p1",
                         (("b", "x"), ("a", "y")): "p1", (("b", "y"), ("a", "x")): "p1", (("b", "y"), ("a", "y")): "p1"})
    values = {a.choice: v for a, v in search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1)}
    assert values["a"] == search._terminal_value("p1", 2) > values["b"] == search._terminal_value("p1", 1)


def test_samples2_caps_the_first_turn_outcomes_that_get_a_second_turn():
    class Counting:
        def __init__(self):
            self.calls = []

        def step_many(self, s1, s2, pairs):
            self.calls.append(len(pairs))
            return [StepResult(state1=s1, state2=s2, winner=None) for _ in pairs]

    engine = Counting()
    roles = search.Roles(
        propose=lambda state: [Action.create_move("a"), Action.create_move("b")],
        predict=lambda opp: [Action.create_move("x"), Action.create_move("y")],
        evaluate=lambda state, opp: 0.0,
    )
    search._pruned_values(engine, object(), object(), roles, min, 6, top_k=1, samples2=2)
    # 6 first-turn rounds of 4 pairs; then 1 action x 1 reply x 2 kept outcomes, each searched in 2 rounds of 4 pairs
    assert engine.calls == [4] * 6 + [4] * 4


def test_depth_settings_default_to_the_one_turn_search(monkeypatch):
    for name in ("POKECHAMP_DEPTH", "POKECHAMP_TOPK", "POKECHAMP_SAMPLES2"):
        monkeypatch.delenv(name, raising=False)
    assert search.depth_settings() == (1, 3, 2)
    monkeypatch.setenv("POKECHAMP_DEPTH", "2")
    monkeypatch.setenv("POKECHAMP_TOPK", "4")
    monkeypatch.setenv("POKECHAMP_SAMPLES2", "1")
    assert search.depth_settings() == (2, 4, 1)


def test_minimax_depth_2_with_pruning_finds_the_ko_with_heuristic_roles():
    engine = DeterministicEngine(seed=42)
    action = search.minimax(lethal_position(), 2, search.heuristic_roles(engine), engine, top_k=2, samples2=1)
    assert action == Action.create_move("shadowball")


class Clock:
    """A fake clock: it advances ``tick`` seconds each time it is read, and never sleeps."""

    def __init__(self, tick):
        self.now, self.tick = 0.0, tick

    def __call__(self):
        self.now += self.tick
        return self.now


def budgeted(ms, tick, trace=None):
    roles = path_roles(lambda path: {"a": 3, "b": 2, "c": 1}[path[0][0]] if len(path) == 1 else 0)
    roles.budget = search.Budget(deadline=ms / 1000.0, clock=Clock(tick))
    roles.trace = trace
    return roles


def test_budget_unlimited_in_effect_gives_the_same_values_and_reports_depth_2_done():
    trace = search.DecisionTrace()
    roles = budgeted(10**9, 0.001, trace)
    values = search._pruned_values(PathEngine(), (), (), roles, min, 1, top_k=2, samples2=1)
    plain = search._pruned_values(PathEngine(), (), (), path_roles(lambda p: {"a": 3, "b": 2, "c": 1}[p[0][0]] if len(p) == 1 else 0),
                                  min, 1, top_k=2, samples2=1)
    assert values == plain
    assert roles.budget.depth2_completed is True and trace.depth2_completed is True


def test_budget_that_runs_out_returns_the_depth_1_values_of_every_action():
    trace = search.DecisionTrace()
    # The clock reads 1 ms more each time; the deadline is 3 ms, so it expires during the second turn.
    roles = budgeted(3, 0.001, trace)
    engine = PathEngine()
    values = search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1)
    assert [(a.choice, v) for a, v in values] == [("a", 3.0), ("b", 2.0), ("c", 1.0)]  # depth-1 values, all three actions
    assert roles.budget.depth2_completed is False and trace.depth2_completed is False


def test_budget_already_spent_after_depth_1_skips_the_second_turn():
    roles = budgeted(0, 0.001)
    engine = PathEngine()
    search._pruned_values(engine, (), (), roles, min, 1, top_k=2, samples2=1)
    assert len(engine.steps) == 6  # only the first turn's pairs
    assert roles.budget.depth2_completed is False


def test_deadline_is_checked_inside_a_pair_between_sample_rounds():
    class Rounds:
        """``step_many`` engine that makes time run out once ``expire_after`` rounds have been played."""

        def __init__(self, clock, expire_after):
            self.calls, self.clock, self.expire_after = 0, clock, expire_after

        def step_many(self, s1, s2, pairs):
            self.calls += 1
            if self.calls == self.expire_after:
                self.clock.now = 1.0
            return [StepResult(state1=s1, state2=s2, winner=None) for _ in pairs]

    clock = type("C", (), {"now": 0.0, "__call__": lambda self: self.now})()
    engine = Rounds(clock, expire_after=3)
    roles = search.Roles(
        propose=lambda state: [Action.create_move("a"), Action.create_move("b")],
        predict=lambda opp: [Action.create_move("x"), Action.create_move("y")],
        evaluate=lambda state, opp: 0.0,
        budget=search.Budget(deadline=0.5, clock=clock),
    )
    values = search._pruned_values(engine, object(), object(), roles, min, 2, top_k=1, samples2=2)
    assert engine.calls == 3  # 2 first-turn rounds, 1 round of the first second-turn pair, then it stopped
    assert roles.budget.depth2_completed is False and len(values) == 2  # both actions, depth-1 values


def test_minimax_depth_2_with_a_budget_still_finds_the_ko(monkeypatch):
    engine = DeterministicEngine(seed=42)
    roles = search.heuristic_roles(engine)
    roles.budget = search.Budget.start(10_000)
    action = search.minimax(lethal_position(), 2, roles, engine, top_k=2, samples2=1)
    assert action == Action.create_move("shadowball")
    assert roles.budget.depth2_completed is True


class RoundEngine:
    """``step_many`` whose outcomes change with the round, so each round moves the values. ``seen`` keeps the budget's
    ``first_turn`` as each round starts: the report on the rounds before it."""

    def __init__(self, budget=None, wins=()):
        self.round, self.budget, self.wins, self.seen = 0, budget, set(wins), []

    def step_many(self, s1, s2, pairs):
        self.round += 1
        if self.budget is not None:
            self.seen.append(self.budget.first_turn)
        outcomes = [(a1.choice, a2.choice, self.round) for a1, a2 in pairs]
        return [StepResult(state1=o, state2=None, winner="p1" if o in self.wins else None) for o in outcomes]


def round_score(outcome):
    ours, theirs, played = outcome
    return float((ord(ours) * 7 + ord(theirs) * 3 + played * 5) % 11)


def round_roles(budget=None):
    return search.Roles(
        propose=lambda state: [Action.create_move(c) for c in "abc"],
        predict=lambda opp: [Action.create_move(c) for c in "xy"],
        evaluate=lambda state, opp: round_score(state),
        budget=budget,
    )


def test_the_first_turn_is_reported_after_each_round_with_the_values_so_far():
    wins = {("a", "x", 2)}  # a battle won in round 2: the report mixes a terminal value with scored leaves
    budget = search.Budget(deadline=float("inf"))
    engine = RoundEngine(budget, wins)
    values = search._action_values(engine, None, None, 1, round_roles(budget), min, samples=4, report=budget)
    assert values == search._action_values(RoundEngine(wins=wins), None, None, 1, round_roles(), min, samples=4)
    assert budget.first_turn == (4, values)
    assert engine.seen[0] is None
    assert engine.seen[1] == (1, [(Action.create_move(a), min(round_score((a, r, 1)) for r in "xy")) for a in "abc"])
    for played in (2, 3):  # exactly what the search with that many samples gives
        fewer = search._action_values(RoundEngine(wins=wins), None, None, 1, round_roles(), min, samples=played)
        assert engine.seen[played] == (played, fewer)


def test_a_cancelled_budget_stops_even_the_first_turn():
    """Once the agent has answered without it, the search stops before its next round, wherever it is."""
    engine = RoundEngine()
    budget = search.Budget(deadline=float("inf"), cancelled=True)
    with pytest.raises(search.SearchTimeout):
        search._pruned_values(engine, None, None, round_roles(budget), min, 2, top_k=1, samples2=1)
    assert engine.round == 0
