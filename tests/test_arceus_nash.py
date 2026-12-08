import random

import pytest

from agents.arceus.nash import solve_game


def test_matching_pennies() -> None:
    x, v = solve_game([[1, -1], [-1, 1]])
    assert x == pytest.approx([0.5, 0.5]) and v == pytest.approx(0.0)


def test_rock_paper_scissors() -> None:
    x, v = solve_game([[0, -1, 1], [1, 0, -1], [-1, 1, 0]])
    assert x == pytest.approx([1 / 3] * 3) and v == pytest.approx(0.0)


def test_pure_saddle_and_dominated_row() -> None:
    x, v = solve_game([[3, 2], [1, 0], [4, 2]])
    assert v == pytest.approx(2.0) and x[1] == pytest.approx(0.0) and sum(x) == pytest.approx(1.0)


def test_constant_and_single_cell() -> None:
    assert solve_game([[5.0, 5.0], [5.0, 5.0]]) == ([0.5, 0.5], 5.0)
    assert solve_game([[7.0]]) == ([1.0], 7.0)


def test_value_is_guaranteed_on_random_games() -> None:
    rng = random.Random(1)
    for _ in range(200):
        n, m = rng.randint(1, 8), rng.randint(1, 8)
        a = [[rng.uniform(-1000, 1000) for _ in range(m)] for _ in range(n)]
        x, v = solve_game(a)
        assert sum(x) == pytest.approx(1.0) and min(x) >= 0
        worst = min(sum(x[i] * a[i][j] for i in range(n)) for j in range(m))
        assert worst == pytest.approx(v, abs=1e-6)
        assert v >= max(min(row) for row in a) - 1e-6  # no worse than the best pure maximin
