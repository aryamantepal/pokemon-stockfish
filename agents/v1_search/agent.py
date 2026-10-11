"""SearchBot (Tier 1): Lookahead Expectimax/Minimax agent.

Uses DeterministicEngine step rollouts to evaluate turn outcomes against
opponent candidate responses as specified in AGENTS.md.
"""

from __future__ import annotations

import copy
import time
from typing import List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, PokemonState


class SearchBot(BaseAgent):
    """Tier 1 reference bot performing lookahead rollouts over candidate action matrices."""

    def __init__(self, name: str = "SearchBot-v1", depth: int = 1, timeout_ms: float = 200.0):
        super().__init__(name=name)
        self.depth = depth
        self.timeout_ms = timeout_ms
        self.engine = DeterministicEngine(seed=42)

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState) -> float:
        """Heuristic leaf evaluation measuring board advantage, HP differentials, and faints."""
        my_alive = [p for p in my_state.team if not p.is_fainted]
        opp_alive = [p for p in opp_state.team if not p.is_fainted]

        if not opp_alive:
            return 10000.0  # Decisive victory
        if not my_alive:
            return -10000.0  # Decisive loss

        # Material advantage (alive Pokémon difference)
        score = (len(my_alive) - len(opp_alive)) * 300.0

        # Remaining HP percentage comparison
        my_total_hp_pct = sum(p.hp_fraction for p in my_alive) * 100.0
        opp_total_hp_pct = sum(p.hp_fraction for p in opp_alive) * 100.0
        score += (my_total_hp_pct - opp_total_hp_pct) * 2.0

        # Active Pokémon positioning
        if my_state.active_pokemon and opp_state.active_pokemon:
            my_act = my_state.active_pokemon
            opp_act = opp_state.active_pokemon

            # Type advantage
            defensive_leverage = 1.0
            for ot in opp_act.effective_types:
                mult = get_type_multiplier(ot, my_act.effective_types)
                if mult < 1.0:
                    score += 25.0
                elif mult > 1.0:
                    score -= 30.0

            # Offensive leverage
            for move in my_act.moves:
                mult = get_type_multiplier(move.type, opp_act.effective_types)
                if mult > 1.0:
                    score += 35.0

        return score

    def _get_candidate_opp_actions(self, opp_state: BattleState) -> List[Action]:
        """Infers candidate opponent actions to test during lookahead search."""
        legal = opp_state.get_legal_actions()
        if not legal:
            return [Action.create_move("struggle")]

        # Prioritize moves, and include viable switches
        moves = [a for a in legal if a.is_move]
        switches = [a for a in legal if a.is_switch]
        return moves[:4] + switches[:2]

    def choose_action(self, state: BattleState) -> Action:
        t0 = time.perf_counter()
        legal_actions = state.get_legal_actions()

        if not legal_actions:
            return Action.create_move("struggle")

        # Handle forced switch
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            switch_actions = [a for a in legal_actions if a.is_switch]
            return switch_actions[0] if switch_actions else legal_actions[0]

        opp = state.opponent_active
        if opp is None:
            move_actions = [a for a in legal_actions if a.is_move]
            return move_actions[0] if move_actions else legal_actions[0]

        # Construct opponent perspective state
        opp_team = state.opponent_revealed_team if state.opponent_revealed_team else [opp]
        opp_state = BattleState(
            battle_id=state.battle_id,
            turn_number=state.turn_number,
            active_pokemon=opp,
            team=opp_team,
            opponent_active=state.active_pokemon,
            opponent_revealed_team=state.team,
            field=state.field,
        )

        opp_candidates = self._get_candidate_opp_actions(opp_state)

        best_action: Optional[Action] = None
        best_minimax_value = -float("inf")

        for my_act in legal_actions:
            # Check elapsed budget
            if (time.perf_counter() - t0) * 1000.0 > self.timeout_ms:
                break

            # Minimax value across opponent candidate replies
            worst_case_payoff = float("inf")

            for opp_act in opp_candidates:
                step_res = self.engine.step(state, opp_state, my_act, opp_act)
                payoff = self.evaluate_state(step_res.state1, step_res.state2)

                if payoff < worst_case_payoff:
                    worst_case_payoff = payoff

            if worst_case_payoff > best_minimax_value:
                best_minimax_value = worst_case_payoff
                best_action = my_act

        return best_action if best_action else legal_actions[0]
