"""SearchBot (Tier 1): one-turn lookahead with sampled rollouts.

For each of its legal actions and each candidate opponent reply, steps a battle
model (by default the fast sim, ``DeterministicEngine``) several times with fresh
randomness, evaluates the resulting positions and averages them. An action's value
mixes the worst case and the average over opponent replies. Sampling runs in
rounds until a time budget runs out, so the bot never misses its deadline.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Dict, List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

# Value lost per status, as a fraction of a healthy Pokémon (burn hurts physical attackers more)
STATUS_PENALTY = {"brn": 0.15, "par": 0.2, "psn": 0.1, "tox": 0.25, "slp": 0.35, "frz": 0.45}
GUESSED_MOVE_POWER = 85  # stand-in base power for an opponent's unrevealed STAB moves


class SearchBot(BaseAgent):
    """Tier 1 reference bot: one turn of sampled lookahead over its actions and the opponent's replies.

    ``engine`` is anything with ``step(s1, s2, action1, action2) -> StepResult`` that draws
    fresh randomness on each call (``DeterministicEngine`` by default). ``worst_case_weight``
    is how much an action's value is its worst reply rather than the average reply.
    """

    def __init__(
        self,
        name: str = "SearchBot-v1",
        engine: Optional[object] = None,
        budget_ms: float = 250.0,
        max_samples: int = 16,
        worst_case_weight: float = 0.5,
    ):
        super().__init__(name=name)
        self.engine = engine if engine is not None else DeterministicEngine(seed=42)
        self.budget_ms = budget_ms
        self.max_samples = max_samples
        self.worst_case_weight = worst_case_weight

    # --- Evaluation ---------------------------------------------------------

    @staticmethod
    def _mon_value(mon: PokemonState) -> float:
        """A Pokémon is worth 1 for being alive plus its HP fraction, less its status."""
        if mon.is_fainted:
            return 0.0
        penalty = STATUS_PENALTY.get(mon.status or "", 0.0)
        if mon.status == "brn" and mon.stats.get("atk", 0) > mon.stats.get("spa", 0):
            penalty *= 2
        return 1.0 + mon.hp_fraction - penalty

    @staticmethod
    def _turns_to_ko(attacker: PokemonState, defender: PokemonState) -> float:
        """Hits of ``attacker``'s best move (expected damage, accuracy included) to KO ``defender``."""
        best = max((calculate_damage(attacker, defender, m) * m.accuracy for m in attacker.moves), default=0.0)
        return math.ceil(defender.current_hp / best) if best > 0 else math.inf

    def _matchup(self, me: PokemonState, opp: PokemonState) -> float:
        """Who wins the race to KO the other active Pokémon: +1 for us, -1 for them, 0 if neither soon."""
        mine, theirs = self._turns_to_ko(me, opp), self._turns_to_ko(opp, me)
        if mine == theirs == math.inf:
            return 0.0
        if mine == theirs:
            return 1.0 if effective_speed(me) > effective_speed(opp) else -1.0
        return 1.0 if mine < theirs else -1.0

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState) -> float:
        """Material and HP (with status) for each side, plus who wins the active matchup."""
        score = sum(map(self._mon_value, my_state.team)) - sum(map(self._mon_value, opp_state.team))
        me, opp = my_state.active_pokemon, opp_state.active_pokemon
        if me and opp and not me.is_fainted and not opp.is_fainted:
            score += 0.3 * self._matchup(me, opp)
        return score

    # --- Opponent model -----------------------------------------------------

    @staticmethod
    def _with_guessed_moves(mon: PokemonState) -> PokemonState:
        """Adds a stand-in attack of each of ``mon``'s types it hasn't revealed one of yet."""
        if len(mon.moves) >= 4:
            return mon
        mon = copy.deepcopy(mon)
        category = "physical" if mon.stats.get("atk", 0) >= mon.stats.get("spa", 0) else "special"
        known = {m.type for m in mon.moves if m.base_power > 0}
        for t in mon.types:
            if t not in known and len(mon.moves) < 4:
                mon.moves.append(MoveInfo(id=f"guess{t}", name=f"{t} STAB", type=t, base_power=GUESSED_MOVE_POWER, accuracy=1.0, category=category))
        return mon

    def _opponent_view(self, state: BattleState) -> BattleState:
        """The battle from the opponent's side, as far as we know it."""
        revealed = state.opponent_revealed_team or [state.opponent_active]
        team = [self._with_guessed_moves(p) for p in revealed]
        active = next((p for p, orig in zip(team, revealed) if orig is state.opponent_active), None)
        if active is None:
            active = self._with_guessed_moves(state.opponent_active)
            team.append(active)
        return BattleState(
            battle_id=state.battle_id,
            turn_number=state.turn_number,
            active_pokemon=active,
            team=team,
            opponent_active=state.active_pokemon,
            opponent_revealed_team=state.team,
            field=state.field,
        )

    # --- Search -------------------------------------------------------------

    def _search(self, state: BattleState, opp_state: BattleState, actions: List[Action], deadline: float) -> Dict[Action, float]:
        """Each action's value: sampled outcomes averaged per opponent reply, then mixed worst/average."""
        # No replies when the opponent's active has fainted and we know no bench for it
        replies = opp_state.get_legal_actions() or [Action.create_move("struggle")]
        totals: Dict[Tuple[int, int], float] = {}
        counts: Dict[Tuple[int, int], int] = {}
        for _ in range(self.max_samples):
            for i, mine in enumerate(actions):
                for j, theirs in enumerate(replies):
                    if time.perf_counter() > deadline:
                        return self._values(actions, replies, totals, counts)
                    result: StepResult = self.engine.step(state, opp_state, mine, theirs)
                    totals[i, j] = totals.get((i, j), 0.0) + self.evaluate_state(result.state1, result.state2)
                    counts[i, j] = counts.get((i, j), 0) + 1
        return self._values(actions, replies, totals, counts)

    def _values(self, actions, replies, totals, counts) -> Dict[Action, float]:
        values = {}
        for i, action in enumerate(actions):
            means = [totals[i, j] / counts[i, j] for j in range(len(replies)) if (i, j) in counts]
            if len(means) == len(replies):  # only actions tried against every reply
                w = self.worst_case_weight
                values[action] = w * min(means) + (1 - w) * sum(means) / len(means)
        return values

    def choose_action(self, state: BattleState) -> Action:
        deadline = time.perf_counter() + self.budget_ms / 1000.0
        legal = state.get_legal_actions()
        if not legal:
            return Action.create_move("struggle")
        if state.opponent_active is None:
            return legal[0]
        opp_state = self._opponent_view(state)

        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            # A forced switch is free: value each switch-in by its best move next turn
            switches = [a for a in legal if a.is_switch] or legal
            values = {}
            for k, action in enumerate(switches):
                after = copy.deepcopy(state)
                after.active_pokemon = next((p for p in after.team if p.species.lower() == action.choice), None)
                after.force_switch, after.available_actions = False, None
                opp_state.opponent_active = after.active_pokemon
                share = (deadline - time.perf_counter()) / (len(switches) - k)
                moves = [a for a in after.get_legal_actions() if a.is_move and not a.terastallize]
                found = self._search(after, opp_state, moves, time.perf_counter() + share)
                values[action] = max(found.values(), default=-math.inf)
        else:
            values = self._search(state, opp_state, legal, deadline)
        return max(values, key=values.get) if values else legal[0]
