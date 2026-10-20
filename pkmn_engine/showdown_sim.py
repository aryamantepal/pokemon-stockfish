"""Lookahead on Pokémon Showdown's own simulator (#44, #69).

``ShowdownSimEngine.step`` has the same contract as ``DeterministicEngine.step`` but
plays the turn on Showdown's sim in a persistent Node subprocess (``showdown_sim.js``),
using the checkout from ``scripts/setup_showdown.sh``. Each step builds a fresh
``Battle`` from the two views:

- Whatever a ``BattleState`` knows is used as is: species, level, stats, HP, status
  (sleep turns, Toxic stage), the active's boosts, Tera, moves and PP, item and ability,
  weather, terrain and side conditions (all read from ``s1``).
- What it doesn't know (an opponent's item ``"unknown_item"``, a missing ability or Tera
  type, unrevealed moves) is filled from a seeded gen9 random-battle set for the species,
  preferring sets that contain the moves already revealed.
- The sampled moves a view doesn't list come back on each result as ``hidden_moves``, so
  a searcher can judge a position with the set the rollout actually used.
- Lost: volatiles (Substitute, Choice lock, Encore, confusion, Leech Seed...), turns left
  on weather, terrain and screens, first-turn state (Fake Out always works), unrevealed
  opponent bench Pokémon (a side's team is only what its view lists).

A forced switch is played as a switch-in only, with no turn. A mid-turn switch (U-turn,
Eject Button) takes Showdown's default replacement so the turn can finish.
"""

from __future__ import annotations

import copy
import json
import os
import random
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pkmn_engine.action import Action
from pkmn_engine.deterministic import StepResult
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

SHOWDOWN_DIR = Path(os.environ.get("SHOWDOWN_DIR", Path(__file__).resolve().parent.parent / ".showdown"))
HELPER = Path(__file__).with_name("showdown_sim.js")


def available() -> bool:
    """Node is on the PATH and Showdown is installed and built."""
    return shutil.which("node") is not None and (SHOWDOWN_DIR / "dist" / "sim" / "battle.js").exists()


@dataclass
class ShowdownStepResult(StepResult):
    first: Optional[str] = None  # "p1" or "p2", the side that moved (or couldn't) first
    # Per side, team index -> the sampled moves its view doesn't list (shared by a step_many's results)
    hidden_moves: Tuple[Dict[int, List[MoveInfo]], ...] = ()


def _mon(mon: PokemonState) -> Dict[str, Any]:
    return {
        "species": mon.species,
        "level": mon.level,
        "hp": max(0, mon.current_hp),
        "maxhp": mon.max_hp,
        "stats": mon.stats,
        "status": None if mon.status == "fnt" else mon.status,
        "statusTurns": mon.status_turns,
        "boosts": mon.boosts,
        "terastallized": mon.terastallized,
        "teraType": mon.tera_type,
        "moves": [{"id": m.id, "pp": m.current_pp} for m in mon.moves],
        "ability": mon.ability,
        "item": None if mon.item == "unknown_item" else mon.item or "",  # None means sample one
    }


def _side(state: BattleState, conditions: Dict[str, int]) -> Dict[str, Any]:
    return {
        "team": [_mon(m) for m in state.team],
        "active": next((i for i, m in enumerate(state.team) if m is state.active_pokemon), 0),
        "canTera": state.can_terastallize,
        "forceSwitch": state.force_switch,
        "conditions": conditions,
    }


def _choice(state: BattleState, action: Action) -> Dict[str, Any]:
    if action.is_switch:
        return {"switch": next((i for i, m in enumerate(state.team) if m.species.lower() == action.choice), 0)}
    return {"move": action.choice, "tera": action.terastallize}


def _hidden(side: Dict[str, List[Dict[str, Any]]]) -> Dict[int, List[MoveInfo]]:
    return {
        int(i): [
            MoveInfo(id=m["id"], name=m["id"], type=m["type"], base_power=m["basePower"], accuracy=m["accuracy"],
                     category=m["category"], current_pp=m["pp"], max_pp=m["pp"], priority=m["priority"])
            for m in moves
        ]
        for i, moves in side.items()
    }


def _apply(state: BattleState, side: Dict[str, Any], field: BattleField) -> None:
    """Writes Showdown's side of the result onto (a copy of) the view it came from."""
    for mon, p in zip(state.team, side["team"]):
        mon.current_hp = round(p["hp"] / p["maxhp"] * mon.max_hp) if p["maxhp"] else 0
        mon.status = p["status"]
        mon.status_turns = p["statusTurns"]
        mon.boosts = dict(p["boosts"])
        mon.terastallized = p["terastallized"]
        for m in mon.moves:
            m.current_pp = p["pp"].get(m.id, m.current_pp)
    state.active_pokemon = state.team[side["active"]]
    state.force_switch = side["forceSwitch"]
    state.field = field


class ShowdownSimEngine:
    """Seeded turn transitions on Showdown's simulator. Close it (or use ``with``) to stop Node.

    A move choice ``unrevealedK`` (K = 1..4) plays the Kth move of the active's sampled set that
    the view doesn't list, so a searcher can reply with moves it hasn't seen.
    """

    fills_hidden_info = True  # samples unknown sets itself: callers needn't guess moves

    def __init__(self, seed: Optional[int] = None):
        if not available():
            raise RuntimeError(f"needs node and a built Showdown in {SHOWDOWN_DIR} (scripts/setup_showdown.sh)")
        self.rng = random.Random(seed)
        self.proc = subprocess.Popen(
            ["node", str(HELPER), str(SHOWDOWN_DIR)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
        )
        self._lock = threading.Lock()  # one request at a time on the pipe (agents can run in threads)

    def step(self, s1: BattleState, s2: BattleState, action1: Action, action2: Action) -> ShowdownStepResult:
        """Executes a single simultaneous turn. Does not mutate s1 or s2; returns new copies."""
        return self.step_many(s1, s2, [(action1, action2)])[0]

    def step_many(self, s1: BattleState, s2: BattleState, pairs: Sequence[Tuple[Action, Action]]) -> List[ShowdownStepResult]:
        """``step`` for several action pairs from the same position in one round trip. The pairs
        share one seed (same sampled sets and rolls), so they differ only by the actions."""
        if not all(any(not m.is_fainted for m in s.team) for s in (s1, s2)):
            # A side has no Pokémon left that we know of (its next one is unrevealed): no turn to play
            return [ShowdownStepResult(state1=copy.deepcopy(s1), state2=copy.deepcopy(s2), winner=None) for _ in pairs]
        field = s1.field
        request = {
            "seed": self.rng.getrandbits(31),
            "field": {"weather": field.weather, "terrain": field.terrain},
            "sides": [_side(s1, field.side_conditions), _side(s2, field.opponent_side_conditions)],
            "pairs": [[_choice(s1, a1), _choice(s2, a2)] for a1, a2 in pairs],
        }
        with self._lock:
            try:
                self.proc.stdin.write(json.dumps(request) + "\n")
                self.proc.stdin.flush()
                reply = json.loads(self.proc.stdout.readline() or '{"error": "the Showdown sim process exited"}')
            except (OSError, ValueError) as e:  # a dead process (broken pipe) or a garbled reply
                raise RuntimeError(f"the Showdown sim process failed: {e!r}") from e
        if "error" in reply or len(reply.get("results", ())) != len(pairs):
            raise RuntimeError(reply.get("error", "the Showdown sim returned the wrong number of results"))

        hidden = tuple(_hidden(side) for side in reply.get("hidden", ()))
        results = []
        for r in reply["results"]:
            st1, st2 = copy.deepcopy(s1), copy.deepcopy(s2)
            sides = r["sides"]
            _apply(st1, sides[0], BattleField(r["weather"], r["terrain"], sides[0]["conditions"], sides[1]["conditions"]))
            _apply(st2, sides[1], BattleField(r["weather"], r["terrain"], sides[1]["conditions"], sides[0]["conditions"]))
            st1.opponent_active, st2.opponent_active = st2.active_pokemon, st1.active_pokemon
            st1.turn_number = st2.turn_number = max(s1.turn_number, s2.turn_number) + 1
            results.append(ShowdownStepResult(state1=st1, state2=st2, winner=r["winner"], first=r["first"], hidden_moves=hidden))
        return results

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def close(self) -> None:
        try:
            self.proc.stdin.close()  # Node exits at the end of its input
        except OSError:  # it already died, with a request still buffered
            pass
        self.proc.wait(timeout=5)

    def __enter__(self) -> ShowdownSimEngine:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
