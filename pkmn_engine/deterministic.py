"""Seeded, reproducible battle model: pure turn transitions for lookahead search."""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass
from typing import Optional

from pkmn_engine.action import Action
from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

STRUGGLE = MoveInfo(id="struggle", name="Struggle", type="normal", base_power=50, accuracy=1.0, category="physical")


def select_move(mon: PokemonState, action: Action) -> MoveInfo:
    """The move an action names, falling back to the first move, then Struggle."""
    move = next((m for m in mon.moves if m.id == action.choice), None)
    return move or (mon.moves[0] if mon.moves else STRUGGLE)


@dataclass
class StepResult:
    state1: BattleState
    state2: BattleState
    winner: Optional[str] = None  # "p1", "p2" or "draw" once the battle is over


class DeterministicEngine:
    """Pure, deterministic state transition engine driven by a seeded PRNG."""

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)

    def p1_moves_first(self, p1: PokemonState, p2: PokemonState) -> bool:
        """Faster Pokémon moves first; speed ties are broken by the seeded RNG."""
        p1_spe, p2_spe = effective_speed(p1), effective_speed(p2)
        if p1_spe != p2_spe:
            return p1_spe > p2_spe
        return self.rng.random() < 0.5

    def attack(self, attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> Optional[int]:
        """Rolls accuracy and damage for one move and applies it. Returns the HP lost, or None on a miss."""
        if self.rng.random() > move.accuracy:
            return None
        hp_before = defender.current_hp
        defender.current_hp = max(0, hp_before - int(calculate_damage(attacker, defender, move, weather, rng=self.rng)))
        return hp_before - defender.current_hp

    def step(self, s1: BattleState, s2: BattleState, action1: Action, action2: Action) -> StepResult:
        """Executes a single simultaneous turn. Does not mutate s1 or s2; returns new copies."""
        st1 = copy.deepcopy(s1)
        st2 = copy.deepcopy(s2)
        st1.turn_number = st2.turn_number = max(st1.turn_number, st2.turn_number) + 1

        # 1. Switches resolve first
        for st, act in ((st1, action1), (st2, action2)):
            if act.is_switch:
                target = next((p for p in st.team if p.species.lower() == act.choice and not p.is_fainted), None)
                if target:
                    st.active_pokemon = target
                    st.force_switch = False
        st1.opponent_active = st2.active_pokemon
        st2.opponent_active = st1.active_pokemon

        # 2. Moves, in speed order
        p1_mon, p2_mon = st1.active_pokemon, st2.active_pokemon
        if p1_mon and p2_mon and not p1_mon.is_fainted and not p2_mon.is_fainted:
            order = [(st1, st2, action1, p1_mon, p2_mon), (st2, st1, action2, p2_mon, p1_mon)]
            if not self.p1_moves_first(p1_mon, p2_mon):
                order.reverse()

            for src_state, opp_state, act, attacker, defender in order:
                if attacker.is_fainted or not act.is_move:
                    continue
                if act.terastallize:
                    attacker.terastallized = True
                self.attack(attacker, defender, select_move(attacker, act), src_state.field.weather)
                if defender.is_fainted:
                    opp_state.force_switch = True
                    break

        # 3. Game over?
        p1_alive = any(not p.is_fainted for p in st1.team)
        p2_alive = any(not p.is_fainted for p in st2.team)
        winner = None
        if not (p1_alive and p2_alive):
            winner = "p1" if p1_alive else "p2" if p2_alive else "draw"
        return StepResult(state1=st1, state2=st2, winner=winner)
