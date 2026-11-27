"""SetupSweeper: a test opponent that plays the style that beat the hosted bots on 2026-11-27.

It is not a reference agent and is not hosted. It sets up (Swords Dance, Nasty Plot, Dragon Dance, Curse and the like) while the
opponent cannot punish it, then attacks with its best move, and Terastallizes once it is boosted or the move KOs. It never switches
except when forced. Use it to measure how a bot handles a stat-boosting sweep (``results/setup-sweeper-eval-2026-11-27/``).
"""

from __future__ import annotations

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import AVG_ROLL, calculate_damage
from pkmn_engine.state import BattleState, PokemonState

# move id -> the stats it raises
SETUP_MOVES = {
    "swordsdance": ("atk",), "dragondance": ("atk", "spe"), "bulkup": ("atk",), "curse": ("atk",),
    "nastyplot": ("spa",), "calmmind": ("spa",), "quiverdance": ("spa",), "shellsmash": ("atk", "spa"),
    "bellydrum": ("atk",), "howl": ("atk",), "workup": ("atk",), "growth": ("atk", "spa"), "agility": ("spe",),
    "tailglow": ("spa",), "coil": ("atk",), "honeclaws": ("atk",), "victorydance": ("atk",), "tidyup": ("atk",),
}
MAX_STAGE = 2  # stops setting up at +2 in any stat it wants
SAFE_FRACTION = 0.35  # sets up only when the opponent's best hit takes less than this share of its HP


class SetupSweeper(BaseAgent):
    def __init__(self, name: str = "SetupSweeper"):
        super().__init__(name=name)

    @staticmethod
    def _expected(attacker: PokemonState, defender: PokemonState, move) -> float:
        return calculate_damage(attacker, defender, move) * move.accuracy

    def choose_action(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        active, opp = state.active_pokemon, state.opponent_active
        if not legal:
            return Action.create_move("struggle")
        if state.force_switch or active is None or active.is_fainted or opp is None:
            switches = [a for a in legal if a.is_switch]
            if not switches:
                return legal[0]

            def key(a: Action) -> float:
                mon = next((p for p in state.team if p.species.lower() == a.choice), None)
                has_setup = mon is not None and any(m.id in SETUP_MOVES for m in mon.moves)
                return (mon.hp_fraction if mon else 0.0) + (1.0 if has_setup else 0.0)

            return max(switches, key=key)

        moves = [m for m in active.moves if m.current_pp is None or m.current_pp > 0]
        if not moves:
            return legal[0]
        damaging = [m for m in moves if m.base_power > 0]
        best = max(damaging, key=lambda m: self._expected(active, opp, m) * AVG_ROLL, default=None)
        best_dmg = self._expected(active, opp, best) if best else 0.0
        threat = max((self._expected(opp, active, m) for m in opp.moves if m.base_power > 0), default=0.0)
        safe = threat < SAFE_FRACTION * active.current_hp and active.hp_fraction > 0.6
        ko = best is not None and best_dmg >= opp.current_hp

        setup = [m for m in moves if m.id in SETUP_MOVES and any(active.boosts.get(s, 0) < MAX_STAGE for s in SETUP_MOVES[m.id])]
        if setup and safe and not ko:
            return Action.create_move(setup[0].id)
        if best is None:
            return Action.create_move(moves[0].id)
        boosted = any(active.boosts.get(s, 0) >= MAX_STAGE for s in ("atk", "spa"))
        tera = state.can_terastallize and not active.terastallized and (boosted or ko)
        return Action.create_move(best.id, terastallize=tera)
