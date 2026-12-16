"""ArceusFitted: Arceus whose leaf score has a few weights fitted to battle outcomes (#140).

The search is Arceus's, unchanged. Only the leaf score differs: SearchBot's evaluation is split into nine terms
(``features.TERMS``) and each gets a weight from a logistic regression of the battle's outcome on the terms at the
search's own leaves, shrunk toward the hand-tuned weights (``scripts/fit_leaf_weights.py``). The weights live in
``weights.json`` next to this file, in the hand-tuned score's units, so the 1000-point terminal scores and the
search's pruning compare as before.

Two environment variables, both off by default:

* ``ARCEUS_FITTED_WEIGHTS``: a path to another weights file, or ``none`` for the hand-tuned score (plain Arceus).
  With no ``weights.json`` the agent is plain Arceus too.
* ``ARCEUS_FITTED_LOG``: a directory. Each decision then appends a line to ``<dir>/<pid>.jsonl`` with the root state,
  the action played and ``LEAVES_LOGGED`` of the leaves the search scored, as feature rows. Logging does not change
  what is played (the leaf score is whatever the weights say).
"""

from __future__ import annotations

import json
import os
import random
import zlib
from pathlib import Path
from typing import Dict, List, Optional

from agents.arceus.agent import Arceus
from agents.pokechamp.search import Budget, Engine, heuristic_roles, minimax
from agents.v1_search.agent import SearchBot
from arena.decision_log import action_to_json, state_to_dict
from agents.arceus_fitted.features import COLUMNS, TERMS, leaf_features
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

WEIGHTS_PATH = Path(__file__).with_name("weights.json")
LEAVES_LOGGED = 60


def load_weights(path: Optional[str] = None) -> Optional[Dict[str, float]]:
    """The fitted weights on ``TERMS``, or None for the hand-tuned score (no file, or ``none``)."""
    choice = os.environ.get("ARCEUS_FITTED_WEIGHTS", "").strip() if path is None else path
    if choice.lower() == "none":
        return None
    file = Path(choice) if choice else WEIGHTS_PATH
    if not file.exists():
        return None
    weights = json.loads(file.read_text(encoding="utf-8"))["weights"]
    return {term: float(weights[term]) for term in TERMS}


class ArceusFitted(Arceus):
    def __init__(self, name: str = "ArceusFitted"):
        super().__init__(name=name)
        self.weights = load_weights()
        self.leaf_log = os.environ.get("ARCEUS_FITTED_LOG", "").strip()
        self._leaves: List[List[float]] = []

    def choose_action(self, state: BattleState) -> Action:
        self._leaves = []
        action = super().choose_action(state)
        if self.leaf_log and self._leaves:
            self._write_log(state, action)
        return action

    def _search(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        if self.weights is not None or self.leaf_log:
            bot = SearchBot(engine=engine, monotone_eval=self.monotone_eval)
            hand, weights, log = roles.evaluate, self.weights, bool(self.leaf_log)

            def evaluate(my_state: BattleState, opp_state: BattleState) -> float:
                row = leaf_features(bot, my_state, opp_state)
                if log:
                    self._leaves.append(row)
                if weights is None:
                    return hand(my_state, opp_state)
                return sum(weights[term] * value for term, value in zip(TERMS, row))

            roles.evaluate = evaluate
        return minimax(state, self.depth, roles, engine, reduce=self.reduce,
                       samples=self.samples, top_k=self.top_k, samples2=self.samples2,
                       top_k_replies=self.top_k_replies)

    def _write_log(self, state: BattleState, action: Action) -> None:
        rng = random.Random(zlib.crc32(f"{state.battle_id}/{state.turn_number}".encode()))
        leaves = self._leaves if len(self._leaves) <= LEAVES_LOGGED else rng.sample(self._leaves, LEAVES_LOGGED)
        line = {"battle_id": state.battle_id, "turn": state.turn_number, "state": state_to_dict(state),
                "chosen": action_to_json(action), "n_leaves": len(self._leaves), "columns": list(COLUMNS),
                "leaves": [[round(v, 5) for v in row] for row in leaves]}
        os.makedirs(self.leaf_log, exist_ok=True)
        with open(os.path.join(self.leaf_log, f"{os.getpid()}.jsonl"), "a") as f:
            f.write(json.dumps(line) + "\n")
