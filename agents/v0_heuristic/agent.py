"""HeuristicBot (v0): Rule-based baseline agent.

Evaluates type effectiveness, speed tiers, expected damage calculations,
KO-range greedy checks, and defensive/tactical switches as specified in AGENTS.md.
"""

from __future__ import annotations

import logging
from typing import Optional

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import (
    calculate_expected_damage,
    calculate_stat_with_boost,
    is_guaranteed_ko,
)
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import BattleState, PokemonState

logger = logging.getLogger(__name__)


class HeuristicBot(BaseAgent):
    """Tier 0 reference bot for the Pokémon Stockfish benchmark."""

    def __init__(self, name: str = "HeuristicBot-v0"):
        super().__init__(name=name)

    def _get_effective_speed(self, pokemon: PokemonState) -> float:
        spe = pokemon.stats.get("spe", 100)
        boost = pokemon.boosts.get("spe", 0)
        eff = calculate_stat_with_boost(spe, boost)
        if pokemon.status == "par":
            eff *= 0.5
        return eff

    def _score_switch(self, candidate: PokemonState, opp: PokemonState) -> float:
        """Score switching into a bench Pokémon candidate."""
        if candidate.is_fainted:
            return -1000.0

        score = candidate.hp_fraction * 50.0

        # Defensive synergy: does candidate resist opponent's types?
        defensive_multiplier = 1.0
        for opp_type in opp.effective_types:
            mult = get_type_multiplier(opp_type, candidate.effective_types)
            if mult < 1.0:
                score += 30.0 * (1.0 - mult)  # Resists opponent
            elif mult > 1.0:
                score -= 40.0 * (mult - 1.0)  # Weak to opponent

        # Offensive synergy: does candidate threaten opponent?
        best_offense_mult = 1.0
        for move in candidate.moves:
            mult = get_type_multiplier(move.type, opp.effective_types)
            if mult > best_offense_mult:
                best_offense_mult = mult

        score += (best_offense_mult - 1.0) * 25.0

        # Speed comparison
        cand_spe = self._get_effective_speed(candidate)
        opp_spe = self._get_effective_speed(opp)
        if cand_spe > opp_spe:
            score += 15.0

        return score

    def choose_action(self, state: BattleState) -> Action:
        legal_actions = state.get_legal_actions()
        if not legal_actions:
            return Action.create_move("struggle")

        # Handle forced switch (e.g. active Pokémon fainted)
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            switch_actions = [a for a in legal_actions if a.is_switch]
            if not switch_actions:
                return legal_actions[0]

            opp = state.opponent_active
            if opp is None:
                return switch_actions[0]

            best_switch = switch_actions[0]
            best_score = -9999.0
            for action in switch_actions:
                candidate = next((p for p in state.team if p.species.lower() == action.choice), None)
                if candidate:
                    score = self._score_switch(candidate, opp)
                    if score > best_score:
                        best_score = score
                        best_switch = action
            return best_switch

        active = state.active_pokemon
        opp = state.opponent_active

        # If opponent state is unavailable, default to first move
        if opp is None:
            move_actions = [a for a in legal_actions if a.is_move]
            return move_actions[0] if move_actions else legal_actions[0]

        active_spe = self._get_effective_speed(active)
        opp_spe = self._get_effective_speed(opp)
        we_outspeed = active_spe >= opp_spe

        # 1. Evaluate Damaging / Legal Moves
        move_actions = [a for a in legal_actions if a.is_move]
        best_move_action: Optional[Action] = None
        best_move_score = -100.0

        for action in move_actions:
            move_info = next((m for m in active.moves if m.id == action.choice), None)
            if not move_info:
                continue

            expected_dmg = calculate_expected_damage(
                attacker=active,
                defender=opp,
                move=move_info,
                weather=state.field.weather,
            )
            dmg_fraction = expected_dmg / max(1.0, opp.current_hp)

            score = dmg_fraction * 100.0

            # Massive priority bonus for guaranteed or expected KO
            guaranteed_ko = is_guaranteed_ko(active, opp, move_info, state.field.weather)
            if guaranteed_ko or expected_dmg >= opp.current_hp:
                if we_outspeed:
                    score += 500.0  # Safe KO
                else:
                    score += 300.0  # Contested KO

            # Accuracy weighting
            score *= move_info.accuracy

            # Penalty for low base-power moves if not effective
            if move_info.category == "status":
                # Basic status evaluation
                if opp.status is None and move_info.id in ("thunderwave", "willowisp", "toxic", "spore", "glare"):
                    score = 65.0
                elif active.hp_fraction > 0.7 and move_info.id in ("swordsdance", "nastyplot", "calmmind", "dragondance"):
                    score = 70.0
                elif active.hp_fraction < 0.5 and move_info.id in ("recover", "roost", "slackoff", "softboiled"):
                    score = 80.0
                else:
                    score = 10.0

            # Slight penalty for spending Terastallization unless securing a game-changing KO
            if action.terastallize:
                if guaranteed_ko:
                    score += 50.0
                else:
                    score -= 20.0

            if score > best_move_score:
                best_move_score = score
                best_move_action = action

        # 2. Check if we should switch out defensively
        # Conditions to consider switching:
        # - We are outsped AND current matchup is heavily disfavored
        # - We deal negligible damage (< 20%) and opponent resists our attacks
        switch_actions = [a for a in legal_actions if a.is_switch]
        if switch_actions and len(state.team) > 1:
            worst_type_disadvantage = any(
                get_type_multiplier(ot, active.effective_types) >= 2.0
                for ot in opp.effective_types
            )
            low_offensive_output = best_move_score < 30.0

            if (worst_type_disadvantage or low_offensive_output) and not we_outspeed:
                best_switch_action = None
                best_switch_score = -9999.0
                for action in switch_actions:
                    candidate = next((p for p in state.team if p.species.lower() == action.choice), None)
                    if candidate and not candidate.is_fainted:
                        switch_score = self._score_switch(candidate, opp)
                        if switch_score > best_switch_score:
                            best_switch_score = switch_score
                            best_switch_action = action

                # Only switch if candidate has a significantly favorable matchup (+35 threshold)
                if best_switch_action and best_switch_score > (best_move_score + 35.0):
                    return best_switch_action

        return best_move_action if best_move_action else legal_actions[0]
