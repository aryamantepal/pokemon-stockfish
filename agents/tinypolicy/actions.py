"""The tiny policy's fixed action space (#171): 13 slots, mapped to and from ``Action`` with a legal mask.

Slots 0-3 are the active Pokémon's four moves, 4-7 the same moves with Terastallization, and 8-12 switches to the
five bench Pokémon.

- Move slot ``i`` holds the active Pokémon's ``i``-th move, in the order of ``active_pokemon.moves`` (the order of
  Showdown's request). A legal move that is not one of those (Struggle, or ``recharge`` after Hyper Beam) takes the first
  slot whose move is not legal, so every legal move has a slot.
- Switch slot ``j`` holds the ``j``-th Pokémon of ``state.team`` once the active Pokémon is left out. ``team`` keeps the
  order of the battle's first request for the whole battle, so the bench order is deterministic. Fainted Pokémon keep
  their slot and are masked out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import numpy.typing as npt

from pkmn_engine.action import Action
from pkmn_engine.state import BattleState, PokemonState

N_MOVES = 4
N_SWITCHES = 5
MOVE, TERA, SWITCH = 0, N_MOVES, 2 * N_MOVES  # the first slot of each kind
N_SLOTS = SWITCH + N_SWITCHES
SLOT_NAMES = tuple(
    [f"move {i + 1}" for i in range(N_MOVES)] + [f"tera {i + 1}" for i in range(N_MOVES)]
    + [f"switch {j + 1}" for j in range(N_SWITCHES)]
)


@dataclass
class Slots:
    """One position's action space."""

    moves: List[Optional[str]]  # the move id in each move slot (None: empty)
    bench: List[Optional[PokemonState]]  # the Pokémon in each switch slot (None: empty)
    actions: List[Optional[Action]]  # the action each of the 13 slots stands for (None: empty)
    mask: npt.NDArray[np.bool_]  # which slots are legal now
    unmapped: List[Action] = field(default_factory=list)  # legal actions with no slot (none in a Showdown position)

    def slot_of(self, action: Action) -> Optional[int]:
        """The slot that plays ``action``, or None."""
        for k, a in enumerate(self.actions):
            if a == action:
                return k
        return None

    def legal_actions(self) -> List[Action]:
        return [a for a, ok in zip(self.actions, self.mask) if ok and a is not None]


def _bench(state: BattleState, legal_switches: List[str]) -> List[Optional[PokemonState]]:
    active = state.active_pokemon
    bench = [p for p in state.team if active is None or (p is not active and p.species != active.species)]
    if len(bench) > N_SWITCHES:  # no active Pokémon to leave out: keep the legal switch-ins first
        bench = sorted(bench, key=lambda p: Action.create_switch(p.species).choice not in legal_switches)[:N_SWITCHES]
    return [*bench, *[None] * (N_SWITCHES - len(bench))]


def _moves(state: BattleState, legal_moves: List[str]) -> List[Optional[str]]:
    active = state.active_pokemon
    ids: List[Optional[str]] = []
    for move in active.moves if active is not None else []:
        mid = Action.create_move(move.id).choice
        if mid not in ids:
            ids.append(mid)
    ids = ids[:N_MOVES]
    ids += [None] * (N_MOVES - len(ids))
    for mid in legal_moves:
        if mid in ids:
            continue
        free = next((i for i, m in enumerate(ids) if m is None or m not in legal_moves), None)
        if free is not None:
            ids[free] = mid
    return ids


def slots(state: BattleState) -> Slots:
    """The 13 slots of ``state``, which of them are legal, and any legal action left without one."""
    legal = state.get_legal_actions()
    legal_moves = list(dict.fromkeys(a.choice for a in legal if a.is_move))
    moves = _moves(state, legal_moves)
    bench = _bench(state, [a.choice for a in legal if a.is_switch])
    actions: List[Optional[Action]] = [None] * N_SLOTS
    for i, mid in enumerate(moves):
        if mid is not None:
            actions[MOVE + i] = Action.create_move(mid)
            actions[TERA + i] = Action.create_move(mid, terastallize=True)
    for j, mon in enumerate(bench):
        if mon is not None:
            actions[SWITCH + j] = Action.create_switch(mon.species)
    mask = np.zeros(N_SLOTS, dtype=np.bool_)
    index = {a: k for k, a in enumerate(actions) if a is not None}
    unmapped: List[Action] = []
    for action in legal:
        k = index.get(action)
        if k is None:
            unmapped.append(action)
        else:
            mask[k] = True
    return Slots(moves=moves, bench=bench, actions=actions, mask=mask, unmapped=unmapped)


def legal_mask(state: BattleState) -> npt.NDArray[np.bool_]:
    return slots(state).mask


def action_to_slot(state: BattleState, action: Action) -> Optional[int]:
    return slots(state).slot_of(action)


def slot_to_action(state: BattleState, slot: int) -> Optional[Action]:
    return slots(state).actions[slot]
