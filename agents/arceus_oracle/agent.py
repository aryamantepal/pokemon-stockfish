"""OracleArceus: Arceus with the true sets of the opponent Pokémon it has seen. A ceiling test, local runner only (#198).

It is ``agents.arceus.agent.Arceus`` at the same settings. The one difference: when the local runner hands it the
opponent's true team (``arena.run --engine local --oracle-teams``, ``pkmn_engine.oracle.OracleBattleState``), each
opponent Pokémon it has seen gets its true item, ability, Tera type, moves and stats (EVs, IVs, level) in place of a
sampled set. Opponent Pokémon it has not seen are not in its search at all, so this tests set prediction and not team
prediction. Given a plain ``BattleState`` (the server path, the hosted Arena, the runner without the flag) it plays
exactly as Arceus does. It is not a hosted bot and is not in ``arena.bots``.

Set ``ORACLE_SET_LOG`` to a file to append one JSON line per decision: how many seen Pokémon got a true set and which
species matched no Pokémon of the true team.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict

from agents.arceus.agent import Arceus
from pkmn_engine.action import Action
from pkmn_engine.oracle import apply_true_sets
from pkmn_engine.state import BattleState


class OracleArceus(Arceus):
    def __init__(self, name: str = "OracleArceus"):
        super().__init__(name=name)
        self.oracle_decisions = 0
        self.oracle_sets_applied = 0
        self.oracle_unmatched = 0

    def choose_action(self, state: BattleState) -> Action:
        team = getattr(state, "oracle_opponent_team", None)
        if team:
            state, applied, missed = apply_true_sets(state, team)
            self.oracle_decisions += 1
            self.oracle_sets_applied += applied
            self.oracle_unmatched += len(missed)
            log = os.environ.get("ORACLE_SET_LOG", "").strip()
            if log:
                row: Dict[str, Any] = {"battle": state.battle_id, "turn": state.turn_number, "applied": applied,
                                       "unmatched": missed}
                with open(log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
        return super().choose_action(state)
