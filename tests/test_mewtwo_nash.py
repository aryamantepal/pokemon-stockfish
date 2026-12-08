from agents.v1_search_nash.agent import SearchBotNash
from pkmn_engine.action import Action


def _values(matrix):
    bot = SearchBotNash()
    actions = [Action.create_move(f"m{i}") for i in range(len(matrix))]
    replies = list(range(len(matrix[0])))
    totals = {(i, j): v for i, row in enumerate(matrix) for j, v in enumerate(row)}
    counts = {key: 1 for key in totals}
    return actions, bot._values(actions, replies, totals, counts)


def test_dominant_action_wins() -> None:
    actions, values = _values([[3.0, 2.0], [1.0, 0.0]])
    assert max(values, key=values.get) == actions[0]


def test_hedge_beats_gamble_against_best_reply() -> None:
    # m0 is great against reply 0 and terrible against reply 1; m1 is safe. The opponent's Nash reply punishes m0.
    actions, values = _values([[10.0, -10.0], [1.0, 1.0]])
    assert max(values, key=values.get) == actions[1]


def test_incomplete_rows_are_dropped() -> None:
    bot = SearchBotNash()
    actions = [Action.create_move("a"), Action.create_move("b")]
    totals = {(0, 0): 1.0, (0, 1): 1.0, (1, 0): 5.0}
    counts = {key: 1 for key in totals}
    assert list(bot._values(actions, [0, 1], totals, counts)) == [actions[0]]
