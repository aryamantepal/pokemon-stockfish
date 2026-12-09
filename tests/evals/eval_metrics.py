"""Scores and custom assertions for the decision-level evals. No model judges anything: every check compares an
output with a saved, checkable answer."""

from __future__ import annotations

import math
from typing import Iterable, List, Optional, Sequence, Tuple

from pkmn_engine.action import Action

Z95 = 1.959963984540054


def wilson(successes: int, n: int, z: float = Z95) -> Tuple[float, float]:
    """The Wilson score interval for a pass rate. (0, 1) when there are no cases."""
    if n == 0:
        return 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def action_key(action: Action) -> str:
    """``move:earthquake`` or ``switch:garchomp``. A Tera move and the plain move share a key: whether to Tera is a
    separate question these evals don't score."""
    return f"{action.type.value}:{action.choice}"


def collapse_keys(actions: Iterable[Action]) -> List[str]:
    """The distinct keys, in order."""
    seen: List[str] = []
    for a in actions:
        k = action_key(a)
        if k not in seen:
            seen.append(k)
    return seen


# --- assertions (each raises AssertionError with a reason the report prints) ---


def assert_legal(actions: Sequence[Action], legal: Sequence[Action], what: str = "output") -> None:
    legal_keys = {action_key(a) for a in legal}
    assert actions, f"{what} is empty"
    illegal = [action_key(a) for a in actions if action_key(a) not in legal_keys]
    assert not illegal, f"{what} has illegal actions: {illegal}"


def assert_recall_at_k(candidates: Sequence[Action], good: Iterable[str], k: Optional[int] = None) -> None:
    """At least one of the first ``k`` candidates (all of them when ``k`` is None) is a good action."""
    keys = collapse_keys(candidates)[:k]
    good = set(good)
    assert good & set(keys), f"none of {keys} is among the good actions {sorted(good)}"


def assert_first_is(candidates: Sequence[Action], right: Iterable[str]) -> None:
    keys = collapse_keys(candidates)
    right = set(right)
    assert keys and keys[0] in right, f"first candidate is {keys[:1]}, the agreed answer is one of {sorted(right)}"


def assert_predicted(replies: Sequence[Action], actual: str) -> None:
    keys = collapse_keys(replies)
    assert actual in keys, f"the opponent played {actual}, not among the predicted replies {keys}"


def assert_ordered(better: float, worse: float) -> None:
    assert better > worse, f"scored the better position {better:.3f} and the worse one {worse:.3f}"


def assert_repeatable(scores: Sequence[float], tolerance: float) -> None:
    spread = max(scores) - min(scores)
    assert spread <= tolerance, f"the same position scored {[round(s, 3) for s in scores]} (spread {spread:.3f} > {tolerance})"


def chance_recall(n_actions: int, k: int) -> float:
    """Recall of ``k`` actions drawn at random when one of ``n_actions`` is the answer."""
    return min(1.0, k / n_actions) if n_actions else 0.0


def chance_recall_set(n_actions: int, n_good: int, k: int) -> float:
    """Chance that ``k`` random actions out of ``n_actions`` include at least one of ``n_good`` good ones."""
    if n_actions <= 0 or n_good <= 0:
        return 0.0
    k = min(k, n_actions)
    if n_actions - n_good < k:
        return 1.0
    miss = 1.0
    for i in range(k):
        miss *= (n_actions - n_good - i) / (n_actions - i)
    return 1.0 - miss


def assert_first_is_not(candidates: Sequence[Action], played: str) -> None:
    """The first candidate is not the action a losing bot played (an unreviewed loss turn)."""
    keys = collapse_keys(candidates)
    assert keys, "no candidates"
    assert keys[0] != played, f"first candidate is {keys[0]}, the action played in the lost game"


def assert_first_with_tera(candidates: Sequence[Action], right: Iterable[str], tera: bool) -> None:
    """The first candidate is one of ``right`` and does (``tera`` True) or does not (False) Terastallize."""
    assert candidates, "no candidates"
    first = candidates[0]
    key = action_key(first)
    assert key in set(right), f"first candidate is {key}, the agreed answer is one of {sorted(right)}"
    assert first.terastallize == tera, f"first candidate {key} {'terastallizes' if first.terastallize else 'does not terastallize'}, " \
                                       f"the agreed answer {'does' if tera else 'does not'}"


def assert_predicted_with_tera(replies: Sequence[Action], actual: str, tera: bool) -> None:
    """Some reply is this move with (``tera`` True) or without (False) Terastallization."""
    found = {(action_key(a), a.terastallize) for a in replies}
    shown = sorted(k + (" tera" if t else "") for k, t in found)
    assert (actual, tera) in found, f"the opponent played {actual}{' with Tera' if tera else ''}, not among the replies {shown}"
