"""Loads the saved positions and their ground truth, and counts the model calls a run would make.

``fixtures/ground_truth.json`` is readable: one entry per case, with the answer and (for propose) the playout win
rates it came from. ``fixtures/fixtures.pkl`` holds the positions, as pickled ``BattleState`` pairs. Rebuild both
with ``build_fixtures.py``; the harness tests fail loudly if a change to ``BattleState`` makes the pickle stale.
"""

from __future__ import annotations

import copy
import json
import pickle
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
TAGS = ("propose", "predict", "evaluate", "legality", "known-failures")


def load_truth() -> Dict[str, dict]:
    return json.loads((FIXTURES / "ground_truth.json").read_text())


TRUTH = load_truth()


def case_ids(tag: str, **where) -> List[str]:
    """Case ids with this tag (and the given field values), in a stable order."""
    return sorted(cid for cid, t in TRUTH.items()
                  if t["tag"] == tag and all(t.get(k) == v for k, v in where.items()))


class Fixtures:
    """The positions, loaded once. ``position(id)`` hands out a fresh copy: a role may not change the fixture."""

    def __init__(self) -> None:
        with open(FIXTURES / "fixtures.pkl", "rb") as f:
            self._positions: Dict[str, dict] = pickle.load(f)

    def position(self, position_id: str) -> SimpleNamespace:
        p = self._positions[position_id]
        return SimpleNamespace(state=copy.deepcopy(p["state"]), opp_state=copy.deepcopy(p["opp_state"]))

    def __contains__(self, position_id: str) -> bool:
        return position_id in self._positions

    def __len__(self) -> int:
        return len(self._positions)


def estimate_calls(repeats: int = 2) -> Dict[str, int]:
    """Model calls an LLM-backed run makes, per tag, with ``repeats`` scores per evaluated position.
    Propose and predict are one call each; evaluate is one call per score."""
    out = {tag: 0 for tag in TAGS}
    for cid, t in TRUTH.items():
        tag = t["tag"]
        if tag in ("propose", "predict"):
            out[tag] += 1
        elif tag == "evaluate":
            out[tag] += 2 * repeats  # both positions of a sibling pair, ``repeats`` times each
        elif tag == "legality":
            out[tag] += 1 if t.get("forced_switch") else 3  # propose; a position with a move to make adds predict and evaluate
        elif tag == "known-failures":
            out[tag] += 1 if t["role"] == "propose" else 2
    return out
