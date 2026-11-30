import math

from arena.cross_eval import fit_ratings


def test_bt_fit_converges_on_21_wins_and_27_losses():
    """The Newton step tolerance (1e-8) was below what the objective can resolve, so the line search
    rejected every step and the fit raised "did not converge" on this plain two-agent record."""
    games = [{"a": "x", "b": "y", "score": 1}] * 21 + [{"a": "x", "b": "y", "score": 0}] * 27
    r = fit_ratings(["x", "y"], games)
    assert r["x"] < r["y"] and math.isclose(r["x"] + r["y"], 2000.0)
