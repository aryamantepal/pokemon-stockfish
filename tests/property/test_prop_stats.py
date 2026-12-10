"""Properties of arena.stats (Wilson, z-test, Newcombe) and arena.cross_eval (Bradley-Terry fit, report)."""

import itertools
import math

import pytest
from hypothesis import assume, given, settings, strategies as st

from arena.cross_eval import fit_ratings, report, wilson as wilson_text
from arena.stats import difference_interval, two_proportion_z, wilson_interval

counts = st.integers(1, 5000).flatmap(lambda n: st.tuples(st.integers(0, n), st.just(n)))


@given(counts)
def test_wilson_contains_the_point_estimate_and_stays_in_unit_interval(wn):
    w, n = wn
    lo, hi = wilson_interval(w, n)
    assert 0.0 <= lo <= w / n + 1e-12 and w / n - 1e-12 <= hi <= 1.0
    assert lo <= hi


@given(counts)
def test_wilson_is_monotone_in_wins(wn):
    w, n = wn
    assume(w < n)
    lo, hi = wilson_interval(w, n)
    lo2, hi2 = wilson_interval(w + 1, n)
    assert lo2 >= lo - 1e-12 and hi2 >= hi - 1e-12


@given(counts, st.sampled_from([1.0, 1.645, 1.96, 2.576]))
def test_wilson_narrows_with_more_data_at_the_same_rate(wn, z):
    w, n = wn
    lo, hi = wilson_interval(w, n, z)
    lo4, hi4 = wilson_interval(4 * w, 4 * n, z)
    assert hi4 - lo4 <= hi - lo + 1e-12


def test_wilson_with_no_data_is_the_whole_interval():
    assert wilson_interval(0, 0) == (0.0, 1.0) and wilson_interval(0, -3) == (0.0, 1.0)


@given(counts, counts)
def test_z_test_is_antisymmetric_and_p_is_a_probability(a, b):
    z, p = two_proportion_z(*a, *b)
    z2, p2 = two_proportion_z(*b, *a)
    assert math.isclose(z, -z2, abs_tol=1e-9) and math.isclose(p, p2, abs_tol=1e-9)
    assert 0.0 <= p <= 1.0
    assert (z > 0) == (a[0] / a[1] > b[0] / b[1]) or abs(z) < 1e-9


@given(counts, counts)
def test_difference_interval_contains_the_difference_and_stays_in_range(a, b):
    lo, hi = difference_interval(*a, *b)
    d = a[0] / a[1] - b[0] / b[1]
    assert -1.0 - 1e-12 <= lo <= d + 1e-12 and d - 1e-12 <= hi <= 1.0 + 1e-12
    lo_r, hi_r = difference_interval(*b, *a)
    assert math.isclose(lo, -hi_r, abs_tol=1e-9) and math.isclose(hi, -lo_r, abs_tol=1e-9)


@given(counts)
def test_cross_eval_wilson_text_agrees_with_stats(wn):
    """Two implementations of Wilson (1.96 vs 1.95996...) must agree to the printed 0.1 point."""
    w, n = wn
    lo, hi = wilson_interval(w, n)
    text = wilson_text(w, n)
    nums = [float(x.strip("%[](n=)")) for x in text.replace(",", " ").split() if x[0] in "0123456789["][:3]
    assert abs(nums[0] - 100 * w / n) <= 0.05 + 1e-9
    assert abs(nums[1] - 100 * lo) <= 0.15 and abs(nums[2] - 100 * hi) <= 0.15


def test_cross_eval_wilson_text_with_no_games():
    assert wilson_text(0, 0) == "n/a"


# --- Bradley-Terry fit ----------------------------------------------------------------------------

NAMES = ["a", "b", "c", "d"]


@st.composite
def game_sets(draw, min_games=1):
    n = draw(st.integers(2, 4))
    names = NAMES[:n]
    pairs = list(itertools.permutations(names, 2))
    games = [{"a": x, "b": y, "score": draw(st.sampled_from([0, 0.5, 1]))}
             for x, y in draw(st.lists(st.sampled_from(pairs), min_size=min_games, max_size=30))]
    return names, games


@given(game_sets())
@settings(max_examples=40)
def test_bt_ratings_are_finite_centred_and_permutation_equivariant(ng):
    names, games = ng
    r = fit_ratings(names, games)
    assert all(math.isfinite(v) for v in r.values())
    assert math.isclose(sum(r.values()) / len(r), 1000.0, abs_tol=1e-6)
    perm = {n: f"z{i}" for i, n in enumerate(reversed(names))}
    r2 = fit_ratings([perm[n] for n in names], [{"a": perm[g["a"]], "b": perm[g["b"]], "score": g["score"]} for g in games])
    assert all(math.isclose(r[n], r2[perm[n]], abs_tol=1e-4) for n in names)
    # game order does not matter
    r3 = fit_ratings(names, list(reversed(games)))
    assert all(math.isclose(r[n], r3[n], abs_tol=1e-4) for n in names)


@given(game_sets())
@settings(max_examples=40)
def test_bt_flipping_every_result_flips_the_ratings_around_1000(ng):
    names, games = ng
    flipped = [{"a": g["b"], "b": g["a"], "score": 1 - g["score"]} for g in games]
    r, rf = fit_ratings(names, games), fit_ratings(names, flipped)
    assert all(math.isclose(r[n], rf[n], abs_tol=1e-4) for n in names)  # the same results, written from the other side
    inverted = [{"a": g["a"], "b": g["b"], "score": 1 - g["score"]} for g in games]
    ri = fit_ratings(names, inverted)
    assert all(math.isclose(r[n] - 1000, -(ri[n] - 1000), abs_tol=1e-4) for n in names)


@given(st.integers(1, 30), st.integers(1, 30))
def test_bt_more_wins_means_a_higher_rating(w, l):
    games = [{"a": "x", "b": "y", "score": 1}] * w + [{"a": "x", "b": "y", "score": 0}] * l
    r = fit_ratings(["x", "y"], games)
    if w == l:
        assert math.isclose(r["x"], r["y"], abs_tol=1e-6)
    else:
        assert (r["x"] > r["y"]) == (w > l)


def test_bt_with_no_games_is_all_1000_and_an_undefeated_agent_stays_finite():
    assert fit_ratings(["a", "b"], []) == {"a": 1000.0, "b": 1000.0}
    r = fit_ratings(["a", "b"], [{"a": "a", "b": "b", "score": 1}] * 500)
    assert 1000 < r["a"] < 2500 and math.isclose(r["a"] + r["b"], 2000.0)


@given(game_sets())
@settings(max_examples=25)
def test_report_never_raises_and_lists_every_agent(ng):
    names, games = ng
    split = [{**g, "split": "fit" if i % 3 else "held-out", "clocks": [{"forfeited": False, "timeouts": 0}] * 2,
              "challenger_fallbacks": 0, "benchmark_fallbacks": 0,
              "challenger_fallback_reasons": {}, "benchmark_fallback_reasons": {}}
             for i, g in enumerate(games)]
    text = report(names, split, {})
    assert all(f"| {n} |" in text for n in names)
