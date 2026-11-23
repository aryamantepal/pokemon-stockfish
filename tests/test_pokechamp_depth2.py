"""Depth-2 search pruned to the best few actions and replies (``search._pruned_values``). Free, no engine needed."""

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
