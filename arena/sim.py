"""Fast, self-contained battle simulator for testing and local benchmarking.

Allows running thousands of match simulations per second without external dependencies.
Randomness (damage rolls, accuracy, speed ties) comes from a seeded DeterministicEngine.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import List, Optional

from pkmn_engine.agent import BaseAgent
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState
from arena.replay import DEFAULT_AVATARS, DEFAULT_FORMAT, ProtocolLog


@dataclass
class MatchResult:
    winner: str  # Name of winning agent or "draw"
    turns: int
    p1_fainted: int
    p2_fainted: int
    log: List[str]
    # Pokémon Showdown battle protocol, renderable with arena.replay.render_replay_html
    protocol: List[str] = field(default_factory=list)
    forfeited_by: Optional[str] = None  # Name of the agent that forfeited, if any


class AgentForfeit(Exception):
    """Raised by an agent wrapper to concede the current battle (e.g. repeated timeouts)."""

    def __init__(self, agent: BaseAgent, reason: str):
        super().__init__(f"{agent.name} forfeited: {reason}")
        self.agent = agent
        self.reason = reason


def create_sample_team(prefix: str = "P") -> List[PokemonState]:
    """Generates a balanced sample 3-mon team for Gen 9 battle testing."""
    # 1. Fire-type fast attacker
    cinderace = PokemonState(
        species=f"{prefix}-Cinderace",
        types=("fire",),
        current_hp=301,
        max_hp=301,
        stats={"hp": 301, "atk": 331, "def": 186, "spa": 165, "spd": 186, "spe": 337},
        moves=[
            MoveInfo(id="pyroball", name="Pyro Ball", type="fire", base_power=120, accuracy=0.90, category="physical"),
            MoveInfo(id="highjumpkick", name="High Jump Kick", type="fighting", base_power=130, accuracy=0.90, category="physical"),
            MoveInfo(id="gunkshot", name="Gunk Shot", type="poison", base_power=120, accuracy=0.80, category="physical"),
            MoveInfo(id="uturn", name="U-turn", type="bug", base_power=70, accuracy=1.00, category="physical"),
        ],
        tera_type="fire",
    )

    # 2. Water/Ground bulky attacker
    swampert = PokemonState(
        species=f"{prefix}-Swampert",
        types=("water", "ground"),
        current_hp=341,
        max_hp=341,
        stats={"hp": 341, "atk": 319, "def": 216, "spa": 185, "spd": 216, "spe": 156},
        moves=[
            MoveInfo(id="earthquake", name="Earthquake", type="ground", base_power=100, accuracy=1.00, category="physical"),
            MoveInfo(id="waterfall", name="Waterfall", type="water", base_power=80, accuracy=1.00, category="physical"),
            MoveInfo(id="icepunch", name="Ice Punch", type="ice", base_power=75, accuracy=1.00, category="physical"),
            MoveInfo(id="stealthrock", name="Stealth Rock", type="rock", base_power=0, accuracy=1.00, category="status"),
        ],
        tera_type="water",
    )

    # 3. Electric/Flying special speedster
    zapdos = PokemonState(
        species=f"{prefix}-Zapdos",
        types=("electric", "flying"),
        current_hp=321,
        max_hp=321,
        stats={"hp": 321, "atk": 194, "def": 206, "spa": 349, "spd": 216, "spe": 299},
        moves=[
            MoveInfo(id="thunderbolt", name="Thunderbolt", type="electric", base_power=90, accuracy=1.00, category="special"),
            MoveInfo(id="hurricane", name="Hurricane", type="flying", base_power=110, accuracy=0.70, category="special"),
            MoveInfo(id="heatwave", name="Heat Wave", type="fire", base_power=95, accuracy=0.90, category="special"),
            MoveInfo(id="roost", name="Roost", type="flying", base_power=0, accuracy=1.00, category="status"),
        ],
        tera_type="electric",
    )

    return [cinderace, swampert, zapdos]


class BattleSimulator:
    """Executes stochastic Pokémon matches between two agents, reproducible via a seed.

    Damage rolls, accuracy checks and speed ties are drawn from a seeded
    DeterministicEngine, so the same seed and agents replay the same battle.
    """

    def __init__(self, max_turns: int = 100, seed: Optional[int] = None):
        self.max_turns = max_turns
        self.engine = DeterministicEngine(seed=seed)

    @staticmethod
    def _reset_agents(battle_id: str, *agents: BaseAgent) -> None:
        """Resets every agent even if one forfeits, then re-raises the first forfeit."""
        forfeit: Optional[AgentForfeit] = None
        for agent in agents:
            try:
                agent.reset(battle_id)
            except AgentForfeit as e:
                forfeit = forfeit or e
        if forfeit:
            raise forfeit

    def run_battle(
        self,
        agent1: BaseAgent,
        agent2: BaseAgent,
        team1: Optional[List[PokemonState]] = None,
        team2: Optional[List[PokemonState]] = None,
        battle_id: str = "sim-battle-0",
        p1_avatar: str = DEFAULT_AVATARS[0],
        p2_avatar: str = DEFAULT_AVATARS[1],
        battle_format: str = DEFAULT_FORMAT,
        seed: Optional[int] = None,
    ) -> MatchResult:
        if seed is not None:
            self.engine.set_seed(seed)

        t1 = copy.deepcopy(team1 if team1 is not None else create_sample_team("P1"))
        t2 = copy.deepcopy(team2 if team2 is not None else create_sample_team("P2"))

        p1_active = t1[0]
        p2_active = t2[0]
        tera_used = {1: False, 2: False}

        proto = ProtocolLog(
            agent1.name, agent2.name, t1, t2,
            battle_format=battle_format, p1_avatar=p1_avatar, p2_avatar=p2_avatar,
        )
        proto.switch("p1", p1_active)
        proto.switch("p2", p2_active)

        field1 = BattleField()
        field2 = BattleField()

        log: List[str] = [f"Battle {battle_id} started: {agent1.name} vs {agent2.name}"]
        turn = 0
        forfeited_by: Optional[BaseAgent] = None

        try:
            self._reset_agents(battle_id, agent1, agent2)

            while turn < self.max_turns:
                turn += 1

                # Check win condition before turn
                p1_alive = [p for p in t1 if not p.is_fainted]
                p2_alive = [p for p in t2 if not p.is_fainted]

                if not p1_alive or not p2_alive:
                    break

                # Handle forced switches if active fainted
                if p1_active.is_fainted:
                    state1 = BattleState(
                        battle_id=battle_id,
                        turn_number=turn,
                        active_pokemon=None,
                        team=t1,
                        opponent_active=p2_active,
                        opponent_revealed_team=[p for p in t2 if p.species == p2_active.species],
                        field=field1,
                        force_switch=True,
                    )
                    act1 = agent1.choose_action(state1)
                    chosen = next((p for p in p1_alive if p.species.lower() == act1.choice), p1_alive[0])
                    p1_active = chosen
                    log.append(f"Turn {turn}: {agent1.name} sent out {p1_active.species}")
                    proto.switch("p1", p1_active)

                if p2_active.is_fainted:
                    state2 = BattleState(
                        battle_id=battle_id,
                        turn_number=turn,
                        active_pokemon=None,
                        team=t2,
                        opponent_active=p1_active,
                        opponent_revealed_team=[p for p in t1 if p.species == p1_active.species],
                        field=field2,
                        force_switch=True,
                    )
                    act2 = agent2.choose_action(state2)
                    chosen = next((p for p in p2_alive if p.species.lower() == act2.choice), p2_alive[0])
                    p2_active = chosen
                    log.append(f"Turn {turn}: {agent2.name} sent out {p2_active.species}")
                    proto.switch("p2", p2_active)

                proto.turn(turn)

                # Build states for current turn
                state1 = BattleState(
                    battle_id=battle_id,
                    turn_number=turn,
                    active_pokemon=p1_active,
                    team=t1,
                    opponent_active=p2_active,
                    opponent_revealed_team=[p for p in t2 if p.species == p2_active.species],
                    field=field1,
                    can_terastallize=not tera_used[1],
                )
                state2 = BattleState(
                    battle_id=battle_id,
                    turn_number=turn,
                    active_pokemon=p2_active,
                    team=t2,
                    opponent_active=p1_active,
                    opponent_revealed_team=[p for p in t1 if p.species == p1_active.species],
                    field=field2,
                    can_terastallize=not tera_used[2],
                )

                act1 = agent1.choose_action(state1)
                act2 = agent2.choose_action(state2)

                # Resolve switches first
                if act1.is_switch:
                    target = next((p for p in p1_alive if p.species.lower() == act1.choice), None)
                    if target:
                        p1_active = target
                        log.append(f"Turn {turn}: {agent1.name} switched to {p1_active.species}")
                        proto.switch("p1", p1_active)

                if act2.is_switch:
                    target = next((p for p in p2_alive if p.species.lower() == act2.choice), None)
                    if target:
                        p2_active = target
                        log.append(f"Turn {turn}: {agent2.name} switched to {p2_active.species}")
                        proto.switch("p2", p2_active)

                # Resolve moves by effective speed; ties are broken by the seeded RNG
                p1_spe = self.engine.get_effective_speed(p1_active)
                p2_spe = self.engine.get_effective_speed(p2_active)
                if p1_spe != p2_spe:
                    first_is_p1 = p1_spe > p2_spe
                else:
                    first_is_p1 = self.engine.rng.random() < 0.5

                # Move orders: (agent, actor_mon, target_mon, action)
                order = (
                    [(1, p1_active, p2_active, act1), (2, p2_active, p1_active, act2)]
                    if first_is_p1
                    else [(2, p2_active, p1_active, act2), (1, p1_active, p2_active, act1)]
                )

                for pid, attacker, defender, act in order:
                    if attacker.is_fainted or not act.is_move:
                        continue

                    move_info = next((m for m in attacker.moves if m.id == act.choice), None)
                    if not move_info and attacker.moves:
                        move_info = attacker.moves[0]

                    if not move_info:
                        continue

                    # Tera handling: once per side per battle
                    side, target_side = ("p1", "p2") if pid == 1 else ("p2", "p1")
                    if act.terastallize and not tera_used[pid] and not attacker.terastallized:
                        attacker.terastallized = True
                        tera_used[pid] = True
                        proto.terastallize(side, attacker)

                    actor_name = agent1.name if pid == 1 else agent2.name

                    if self.engine.rng.random() > move_info.accuracy:
                        log.append(f"Turn {turn}: {actor_name}'s {attacker.species} used {move_info.name} but it missed!")
                        proto.miss(side, attacker, move_info.name, target_side, defender)
                        continue

                    dmg, _ = self.engine.calculate_damage(attacker, defender, move_info, field1.weather)
                    hp_before = defender.current_hp
                    defender.current_hp = max(0, defender.current_hp - dmg)
                    proto.move(
                        side,
                        attacker,
                        move_info.name,
                        target_side,
                        defender,
                        damage=hp_before - defender.current_hp,
                        type_multiplier=get_type_multiplier(move_info.type, defender.effective_types),
                        is_status=move_info.category == "status" or move_info.base_power <= 0,
                    )
                    log.append(f"Turn {turn}: {actor_name}'s {attacker.species} used {move_info.name} ({dmg} dmg -> {defender.current_hp}/{defender.max_hp} HP)")

                    if defender.is_fainted:
                        log.append(f"{defender.species} fainted!")
                        break  # Defender fainted, cannot act this turn
        except AgentForfeit as e:
            forfeited_by = e.agent
            log.append(f"Turn {turn}: {e}")
            proto.lines.append(f"|-message|{e}")

        # Final victory assessment
        p1_fainted = sum(1 for p in t1 if p.is_fainted)
        p2_fainted = sum(1 for p in t2 if p.is_fainted)

        if forfeited_by is agent1:
            winner = agent2.name
        elif forfeited_by is agent2:
            winner = agent1.name
        elif p1_fainted < p2_fainted:
            winner = agent1.name
        elif p2_fainted < p1_fainted:
            winner = agent2.name
        else:
            winner = "draw"
        proto.win(winner)

        return MatchResult(
            winner=winner,
            turns=turn,
            p1_fainted=p1_fainted,
            p2_fainted=p2_fainted,
            log=log,
            protocol=proto.lines,
            forfeited_by=forfeited_by.name if forfeited_by else None,
        )
