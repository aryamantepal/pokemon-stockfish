"""Win-rate statistics for A/B comparisons: Wilson intervals and a two-proportion z-test."""

from __future__ import annotations

import math
from typing import Tuple

Z95 = 1.959963984540054


def wilson_interval(wins: int, n: int, z: float = Z95) -> Tuple[float, float]:
    """Wilson score interval for ``wins`` out of ``n`` (fractions). (0, 1) when n is 0."""
    if n <= 0:
        return 0.0, 1.0
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def two_proportion_z(wins_a: int, n_a: int, wins_b: int, n_b: int) -> Tuple[float, float]:
    """Pooled two-proportion z-test of a against b: ``(z, two-sided p)``. z > 0 means a is higher.

    (0, 1) when either side has no battles or both rates are 0 or 1 (no variance to test)."""
    if n_a <= 0 or n_b <= 0:
        return 0.0, 1.0
    pooled = (wins_a + wins_b) / (n_a + n_b)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    if se == 0:
        return 0.0, 1.0
    z = (wins_a / n_a - wins_b / n_b) / se
    return z, math.erfc(abs(z) / math.sqrt(2))


def difference_interval(wins_a: int, n_a: int, wins_b: int, n_b: int, z: float = Z95) -> Tuple[float, float]:
    """Newcombe's hybrid-score interval for the difference of two proportions, a minus b (fractions).

    It combines each side's Wilson interval, so it stays inside [-1, 1] and behaves at small n."""
    if n_a <= 0 or n_b <= 0:
        return -1.0, 1.0
    pa, pb = wins_a / n_a, wins_b / n_b
    la, ua = wilson_interval(wins_a, n_a, z)
    lb, ub = wilson_interval(wins_b, n_b, z)
    lower = (pa - pb) - math.sqrt((pa - la) ** 2 + (ub - pb) ** 2)
    upper = (pa - pb) + math.sqrt((ua - pa) ** 2 + (pb - lb) ** 2)
    return lower, upper
