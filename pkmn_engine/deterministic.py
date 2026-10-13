"""Seeded, reproducible deterministic battle simulation engine.

Provides pure step transitions without side-effects, suitable for tree search (MCTS,
Expectimax) and deterministic daily challenge seeds.
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.damage_calc import calculate_stat_with_boost
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


@dataclass
class StepResult:
    state1: BattleState
    state2: BattleState
    events: List[str]
    is_game_over: bool
    winner: Optional[str] = None  # "p1", "p2", or "draw"
    # Machine-readable twin of ``events`` (switch/tera/move/miss/faint dicts), e.g. for UI animation
    details: List[Dict[str, Any]] = field(default_factory=list)


class DeterministicEngine:
    """Pure, deterministic state transition engine driven by a seeded PRNG."""

    def __init__(self, seed: Optional[int] = None):
        self.seed = seed
        self.rng = random.Random(seed)

    def set_seed(self, seed: int) -> None:
        self.seed = seed
        self.rng = random.Random(seed)

    def get_effective_speed(self, pokemon: PokemonState) -> float:
        spe = pokemon.stats.get("spe", 100)
        boost = pokemon.boosts.get("spe", 0)
        eff = calculate_stat_with_boost(spe, boost)
        if pokemon.status == "par":
            eff *= 0.5
        return eff

    def calculate_damage(
        self,
        attacker: PokemonState,
        defender: PokemonState,
        move: MoveInfo,
        weather: Optional[str] = None,
    ) -> Tuple[int, float]:
        """Calculates deterministic damage using the engine's PRNG for the damage roll."""
        if move.category == "status" or move.base_power <= 0:
            return 0, 1.0

        if move.category == "physical":
            atk_stat = attacker.stats.get("atk", 100)
            atk_boost = attacker.boosts.get("atk", 0)
            def_stat = defender.stats.get("def", 100)
            def_boost = defender.boosts.get("def", 0)
        else:
            atk_stat = attacker.stats.get("spa", 100)
            atk_boost = attacker.boosts.get("spa", 0)
            def_stat = defender.stats.get("spd", 100)
            def_boost = defender.boosts.get("spd", 0)

        effective_atk = calculate_stat_with_boost(atk_stat, atk_boost)
        effective_def = max(1.0, calculate_stat_with_boost(def_stat, def_boost))

        level = attacker.level
        base = ((((2 * level / 5) + 2) * move.base_power * effective_atk / effective_def) / 50) + 2

        # STAB
        move_type = move.type.lower()
        attacker_types = [t.lower() for t in attacker.effective_types]
        stab = 1.5 if move_type in attacker_types else 1.0

        # Type effectiveness
        type_mult = get_type_multiplier(move_type, defender.effective_types)
        if type_mult == 0.0:
            return 0, 0.0

        # Burn
        burn_mult = 0.5 if (attacker.status == "brn" and move.category == "physical") else 1.0

        # Weather
        weather_mult = 1.0
        if weather:
            w = weather.lower()
            if "sun" in w:
                if move_type == "fire":
                    weather_mult = 1.5
                elif move_type == "water":
                    weather_mult = 0.5
            elif "rain" in w:
                if move_type == "water":
                    weather_mult = 1.5
                elif move_type == "fire":
                    weather_mult = 0.5

        # Seeded random roll between 0.85 and 1.00
        roll = self.rng.uniform(0.85, 1.00)
        damage = base * stab * type_mult * burn_mult * weather_mult * roll
        return max(1, int(damage)), type_mult

    def step(
        self,
        s1: BattleState,
        s2: BattleState,
        action1: Action,
        action2: Action,
    ) -> StepResult:
        """Executes a single simultaneous turn transition.

        Does not mutate s1 or s2; returns new state copies.
        """
        st1 = copy.deepcopy(s1)
        st2 = copy.deepcopy(s2)
        events: List[str] = []
        details: List[Dict[str, Any]] = []

        turn_num = max(st1.turn_number, st2.turn_number) + 1
        st1.turn_number = turn_num
        st2.turn_number = turn_num

        # 1. Resolve Switches first
        if action1.is_switch:
            target = next((p for p in st1.team if p.species.lower() == action1.choice and not p.is_fainted), None)
            if target:
                st1.active_pokemon = target
                st1.force_switch = False
                events.append(f"P1 switched to {target.species}")
                details.append({"type": "switch", "side": "p1", "species": target.species})

        if action2.is_switch:
            target = next((p for p in st2.team if p.species.lower() == action2.choice and not p.is_fainted), None)
            if target:
                st2.active_pokemon = target
                st2.force_switch = False
                events.append(f"P2 switched to {target.species}")
                details.append({"type": "switch", "side": "p2", "species": target.species})

        # Update opponent active views
        st1.opponent_active = st2.active_pokemon
        st2.opponent_active = st1.active_pokemon

        # 2. Determine move order
        p1_mon = st1.active_pokemon
        p2_mon = st2.active_pokemon

        if p1_mon and p2_mon and not p1_mon.is_fainted and not p2_mon.is_fainted:
            p1_spe = self.get_effective_speed(p1_mon)
            p2_spe = self.get_effective_speed(p2_mon)

            if p1_spe > p2_spe:
                p1_first = True
            elif p2_spe > p1_spe:
                p1_first = False
            else:
                p1_first = self.rng.random() < 0.5  # Deterministic speed tie

            order = [
                (1, st1, st2, action1, p1_mon, p2_mon),
                (2, st2, st1, action2, p2_mon, p1_mon),
            ] if p1_first else [
                (2, st2, st1, action2, p2_mon, p1_mon),
                (1, st1, st2, action1, p1_mon, p2_mon),
            ]

            for pid, src_state, opp_state, act, attacker, defender in order:
                if attacker.is_fainted or not act.is_move:
                    continue

                move_info = next((m for m in attacker.moves if m.id == act.choice), None)
                if not move_info and attacker.moves:
                    move_info = attacker.moves[0]
                if not move_info:
                    move_info = MoveInfo(id="struggle", name="Struggle", type="normal", base_power=50, accuracy=1.0, category="physical")

                # Terastallize
                if act.terastallize and not attacker.terastallized:
                    attacker.terastallized = True
                    events.append(f"P{pid}'s {attacker.species} terastallized into {attacker.tera_type}!")
                    details.append({"type": "tera", "side": f"p{pid}", "species": attacker.species, "tera_type": attacker.tera_type})

                # Accuracy check
                acc_roll = self.rng.random()
                if acc_roll > move_info.accuracy:
                    events.append(f"P{pid}'s {attacker.species} used {move_info.name} but it missed!")
                    details.append({"type": "miss", "side": f"p{pid}", "species": attacker.species, "move": move_info.name})
                    continue

                # Damage
                dmg, mult = self.calculate_damage(attacker, defender, move_info, src_state.field.weather)
                defender.current_hp = max(0, defender.current_hp - dmg)

                eff_str = " (Super effective!)" if mult > 1.0 else (" (Not very effective...)" if 0 < mult < 1.0 else (" (No effect!)" if mult == 0 else ""))
                events.append(f"P{pid}'s {attacker.species} used {move_info.name}{eff_str} dealing {dmg} dmg ({defender.current_hp}/{defender.max_hp} HP left)")
                details.append({
                    "type": "move",
                    "side": f"p{pid}",
                    "species": attacker.species,
                    "move": move_info.name,
                    "category": move_info.category,
                    "target": f"p{3 - pid}",
                    "damage": dmg,
                    "multiplier": mult,
                    "hp": defender.current_hp,
                    "max_hp": defender.max_hp,
                })

                if defender.is_fainted:
                    events.append(f"P{3 - pid}'s {defender.species} fainted!")
                    details.append({"type": "faint", "side": f"p{3 - pid}", "species": defender.species})
                    opp_state.force_switch = True
                    break

        # 3. Assess Game Over status
        p1_has_alive = any(not p.is_fainted for p in st1.team)
        p2_has_alive = any(not p.is_fainted for p in st2.team)

        is_game_over = not p1_has_alive or not p2_has_alive
        winner: Optional[str] = None
        if is_game_over:
            if p1_has_alive and not p2_has_alive:
                winner = "p1"
            elif p2_has_alive and not p1_has_alive:
                winner = "p2"
            else:
                winner = "draw"

        return StepResult(
            state1=st1,
            state2=st2,
            events=events,
            is_game_over=is_game_over,
            winner=winner,
            details=details,
        )
