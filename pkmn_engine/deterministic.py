"""Seeded, reproducible battle model: pure turn transitions for lookahead search."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Optional

from pkmn_engine.action import Action
from pkmn_engine.damage_calc import CRIT_CHANCE, calculate_damage, effective_speed
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, _clone_mon

STRUGGLE = MoveInfo(id="struggle", name="Struggle", type="normal", base_power=50, accuracy=1.0, category="physical")

STATUS_IMMUNE_TYPES = {"brn": {"fire"}, "par": {"electric"}, "psn": {"poison", "steel"}, "tox": {"poison", "steel"}, "frz": {"ice"}}
RESIDUAL_DIVISOR = {"brn": 16, "psn": 8, "tox": 16}  # end-of-turn damage is max HP / divisor (x stage for Toxic)


def select_move(mon: PokemonState, action: Action) -> MoveInfo:
    """The move an action names, falling back to the first move, then Struggle."""
    move = next((m for m in mon.moves if m.id == action.choice), None)
    return move or (mon.moves[0] if mon.moves else STRUGGLE)


def apply_status(mon: PokemonState, move: MoveInfo) -> bool:
    """Gives ``mon`` the major status ``move`` inflicts unless it has one already or is immune."""
    if not move.status or mon.status or mon.is_fainted or STATUS_IMMUNE_TYPES.get(move.status, set()) & set(mon.effective_types):
        return False
    if get_type_multiplier(move.type, mon.effective_types) == 0.0:  # e.g. Thunder Wave on a Ground type
        return False
    mon.status, mon.status_turns = move.status, 0
    return True


def apply_residual(mon: PokemonState) -> int:
    """End-of-turn burn and poison damage. Returns the HP lost."""
    if mon.is_fainted or mon.status not in RESIDUAL_DIVISOR:
        return 0
    stage = 1
    if mon.status == "tox":
        mon.status_turns = stage = min(15, mon.status_turns + 1)
    hp_before = mon.current_hp
    mon.current_hp = max(0, hp_before - max(1, mon.max_hp // RESIDUAL_DIVISOR[mon.status]) * stage)
    return hp_before - mon.current_hp


def switch_out(mon: Optional[PokemonState]) -> None:
    """Switching out resets Toxic's damage stage (sleep turns carry over)."""
    if mon and mon.status == "tox":
        mon.status_turns = 0


def link_views(st1: BattleState, st2: BattleState, copy_unseen: bool = False, share_moves: bool = False) -> None:
    """Points each stepped view's opponent active and revealed roster at the other view's post-turn
    Pokémon, so the two agree on HP, status and boosts. A roster keeps to the species it held before
    the turn, plus the opponent's active (a switch-in shows itself). A rostered Pokémon the other side's team doesn't
    hold stays as it is, or is copied first when ``copy_unseen`` (the view was cloned without its opponent fields; the
    copy shares its ``MoveInfo`` objects when ``share_moves``)."""
    for view, other in ((st1, st2), (st2, st1)):
        after = {p.species: p for p in other.team}
        known = view.opponent_revealed_team or [p for p in (view.opponent_active,) if p is not None]
        roster = [after.get(p.species) or (_clone_mon(p, share_moves) if copy_unseen else p) for p in known]
        if other.active_pokemon is not None and all(p is not other.active_pokemon for p in roster):
            roster.append(other.active_pokemon)
        view.opponent_active, view.opponent_revealed_team = other.active_pokemon, roster


def _clone_for_step(state: BattleState, action: Action) -> BattleState:
    """A copy of ``state`` for ``step`` to play a turn on: new objects for the only Pokémon the turn can change (the
    active one, and the one switching in), the rest shared with ``state``, and no copy of the opponent fields, which
    ``link_views`` replaces. The fast sim never changes a move, so moves are shared too. A stepped state therefore
    shares its bench Pokémon and its moves with its input: treat both as read-only."""
    mutable = {}
    active = state.active_pokemon
    if active is not None:
        mutable[id(active)] = active
    if action.is_switch:
        target = next((p for p in state.team if p.species.lower() == action.choice and not p.is_fainted), None)
        if target is not None:
            mutable[id(target)] = target
    copies = {key: _clone_mon(p, True) for key, p in mutable.items()}
    c = object.__new__(BattleState)
    c.__dict__ = state.__dict__.copy()
    c.team = [copies.get(id(p), p) for p in state.team]
    if active is not None:
        c.active_pokemon = copies[id(active)]
    c.opponent_revealed_team = list(state.opponent_revealed_team)
    f = state.field
    c.field = BattleField(f.weather, f.terrain, dict(f.side_conditions), dict(f.opponent_side_conditions))
    if state.available_actions is not None:
        c.available_actions = list(state.available_actions)
    return c


@dataclass
class StepResult:
    state1: BattleState
    state2: BattleState
    winner: Optional[str] = None  # "p1", "p2" or "draw" once the battle is over


def _has_pokemon_left(side: BattleState, team_size: Optional[int]) -> bool:
    return any(not p.is_fainted for p in side.team) or (team_size or 0) > len(side.team)


def battle_winner(s1: BattleState, s2: BattleState) -> Optional[str]:
    """``"p1"``, ``"p2"`` or ``"draw"`` once a side has no Pokémon left, else None. Pokémon a side
    hasn't shown yet (its opponent's ``opponent_team_size`` beyond those it lists) are still
    standing, so knocking out the last revealed one doesn't end the battle."""
    p1 = _has_pokemon_left(s1, s2.opponent_team_size)
    p2 = _has_pokemon_left(s2, s1.opponent_team_size)
    if p1 and p2:
        return None
    return "p1" if p1 else "p2" if p2 else "draw"


class DeterministicEngine:
    """Pure, deterministic state transition engine driven by a seeded PRNG."""

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)

    def p1_moves_first(self, p1: PokemonState, p2: PokemonState, priority1: int = 0, priority2: int = 0) -> bool:
        """The higher-priority move goes first, then the faster Pokémon; speed ties are broken by the seeded RNG."""
        if priority1 != priority2:
            return priority1 > priority2
        p1_spe, p2_spe = effective_speed(p1), effective_speed(p2)
        if p1_spe != p2_spe:
            return p1_spe > p2_spe
        return self.rng.random() < 0.5

    def can_move(self, mon: PokemonState) -> bool:
        """Rolls sleep, freeze and full paralysis before a move; may wake or thaw ``mon``."""
        if mon.status == "slp":
            # Sleep lasts 1-3 turns: after n turns asleep, wake with chance 1 / (4 - n)
            if mon.status_turns and self.rng.random() * (4 - mon.status_turns) < 1:
                mon.status, mon.status_turns = None, 0
                return True
            mon.status_turns += 1
            return False
        if mon.status == "frz":
            if self.rng.random() < 0.2:
                mon.status = None
                return True
            return False
        return not (mon.status == "par" and self.rng.random() < 0.25)

    def attack(self, attacker: PokemonState, defender: PokemonState, move: MoveInfo, weather: Optional[str]) -> Optional[int]:
        """Rolls accuracy, crit and damage for one move and applies it, plus any status it
        inflicts. Returns the HP lost, or None on a miss."""
        if self.rng.random() > move.accuracy:
            return None
        hp_before = defender.current_hp
        crit = self.rng.random() < CRIT_CHANCE
        defender.current_hp = max(0, hp_before - int(calculate_damage(attacker, defender, move, weather, rng=self.rng, crit=crit)))
        if move.status and self.rng.random() < move.status_chance:
            apply_status(defender, move)
        return hp_before - defender.current_hp

    def step(self, s1: BattleState, s2: BattleState, action1: Action, action2: Action) -> StepResult:
        """Executes a single simultaneous turn. Does not mutate s1 or s2; returns new copies."""
        st1, st2 = _clone_for_step(s1, action1), _clone_for_step(s2, action2)
        st1.turn_number = st2.turn_number = max(st1.turn_number, st2.turn_number) + 1

        for st, act in ((st1, action1), (st2, action2)):
            if act.is_switch:
                target = next((p for p in st.team if p.species.lower() == act.choice and not p.is_fainted), None)
                if target:
                    switch_out(st.active_pokemon)
                    st.active_pokemon = target
                    st.force_switch = False
        link_views(st1, st2)  # the turn below changes both views' Pokémon in place

        p1_mon, p2_mon = st1.active_pokemon, st2.active_pokemon
        if p1_mon and p2_mon and not p1_mon.is_fainted and not p2_mon.is_fainted:
            move1, move2 = select_move(p1_mon, action1), select_move(p2_mon, action2)
            order = [(st1, st2, action1, p1_mon, p2_mon, move1), (st2, st1, action2, p2_mon, p1_mon, move2)]
            if not self.p1_moves_first(p1_mon, p2_mon, move1.priority, move2.priority):
                order.reverse()

            for src_state, opp_state, act, attacker, defender, move in order:
                if attacker.is_fainted or not act.is_move:
                    continue
                if act.terastallize:
                    attacker.terastallized = True
                if self.can_move(attacker):
                    self.attack(attacker, defender, move, src_state.field.weather)
                if defender.is_fainted:
                    opp_state.force_switch = True
                    break

            for st in (st1, st2):
                active = st.active_pokemon
                if active is not None and apply_residual(active) and active.is_fainted:
                    st.force_switch = True

        return StepResult(state1=st1, state2=st2, winner=battle_winner(st1, st2))
