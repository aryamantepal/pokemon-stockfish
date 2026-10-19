"""Fast, self-contained battle simulator for testing and local benchmarking.

Allows running thousands of match simulations per second without external dependencies.
Randomness (damage rolls, accuracy, speed ties) comes from a seeded DeterministicEngine.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import List, Optional

from pkmn_engine.agent import BaseAgent
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.deterministic import DeterministicEngine, apply_residual, select_move, switch_out
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState
from arena.replay import DEFAULT_AVATARS, DEFAULT_FORMAT, ProtocolLog


@dataclass
class MatchResult:
    winner: str  # Name of winning agent or "draw"
    turns: int
    p1_fainted: int
    p2_fainted: int
    # Pokémon Showdown battle protocol, renderable with arena.replay.render_replay_html
    protocol: List[str]
    forfeited_by: Optional[str] = None  # Name of the agent that forfeited, if any


SIDES = {1: "p1", 2: "p2"}


class AgentForfeit(Exception):
    """Raised by an agent wrapper to concede the current battle (e.g. repeated timeouts)."""

    def __init__(self, agent: BaseAgent, reason: str):
        super().__init__(f"{agent.name} forfeited: {reason}")
        self.agent = agent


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

    Damage rolls, accuracy, crits, status and speed ties are drawn from a seeded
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
    ) -> MatchResult:
        agents = {1: agent1, 2: agent2}
        teams = {
            1: copy.deepcopy(team1 if team1 is not None else create_sample_team("P1")),
            2: copy.deepcopy(team2 if team2 is not None else create_sample_team("P2")),
        }
        active = {1: teams[1][0], 2: teams[2][0]}
        tera_used = {1: False, 2: False}
        fields = {1: BattleField(), 2: BattleField()}  # each side's own view
        turn = 0

        proto = ProtocolLog(
            agent1.name, agent2.name, teams[1], teams[2],
            battle_format=battle_format, p1_avatar=p1_avatar, p2_avatar=p2_avatar,
        )
        for pid in (1, 2):
            proto.switch(SIDES[pid], active[pid])

        def view(pid: int, force_switch: bool = False) -> BattleState:
            opp = active[3 - pid]
            return BattleState(
                battle_id=battle_id,
                turn_number=turn,
                active_pokemon=None if force_switch else active[pid],
                team=teams[pid],
                opponent_active=opp,
                opponent_revealed_team=[p for p in teams[3 - pid] if p.species == opp.species],
                field=fields[pid],
                can_terastallize=not force_switch and not tera_used[pid],
                force_switch=force_switch,
            )

        forfeited_by: Optional[BaseAgent] = None
        try:
            self._reset_agents(battle_id, agent1, agent2)

            while turn < self.max_turns:
                turn += 1
                alive = {pid: [p for p in teams[pid] if not p.is_fainted] for pid in (1, 2)}
                if not alive[1] or not alive[2]:
                    break

                # Replace fainted actives
                for pid in (1, 2):
                    if active[pid].is_fainted:
                        act = agents[pid].choose_action(view(pid, force_switch=True))
                        active[pid] = next((p for p in alive[pid] if p.species.lower() == act.choice), alive[pid][0])
                        proto.switch(SIDES[pid], active[pid])

                proto.turn(turn)
                actions = {pid: agents[pid].choose_action(view(pid)) for pid in (1, 2)}

                # Switches resolve first
                for pid in (1, 2):
                    if actions[pid].is_switch:
                        target = next((p for p in alive[pid] if p.species.lower() == actions[pid].choice), None)
                        if target:
                            switch_out(active[pid])
                            active[pid] = target
                            proto.switch(SIDES[pid], target)

                moves = {pid: select_move(active[pid], actions[pid]) for pid in (1, 2)}
                p1_first = self.engine.p1_moves_first(active[1], active[2], moves[1].priority, moves[2].priority)
                order = (1, 2) if p1_first else (2, 1)
                for pid in order:
                    attacker, defender, act, move = active[pid], active[3 - pid], actions[pid], moves[pid]
                    if attacker.is_fainted or not act.is_move:
                        continue
                    side, target_side = SIDES[pid], SIDES[3 - pid]

                    # Tera: once per side per battle
                    if act.terastallize and not tera_used[pid] and not attacker.terastallized:
                        attacker.terastallized = True
                        tera_used[pid] = True
                        proto.terastallize(side, attacker)

                    if not self.engine.can_move(attacker):
                        proto.cant(side, attacker)
                        continue
                    status_before = defender.status
                    damage = self.engine.attack(attacker, defender, move, fields[1].weather)
                    if damage is None:
                        proto.miss(side, attacker, move.name, target_side, defender)
                        continue
                    proto.move(
                        side,
                        attacker,
                        move.name,
                        target_side,
                        defender,
                        damage=damage,
                        type_multiplier=get_type_multiplier(move.type, defender.effective_types),
                        is_status=move.category == "status" or move.base_power <= 0,
                        inflicted=defender.status if defender.status != status_before else None,
                    )
                    if defender.is_fainted:
                        break  # Defender fainted, cannot act this turn

                for pid in order:
                    if apply_residual(active[pid]):
                        proto.residual(SIDES[pid], active[pid])
        except AgentForfeit as e:
            forfeited_by = e.agent
            proto.lines.append(f"|-message|{e}")

        p1_fainted = sum(1 for p in teams[1] if p.is_fainted)
        p2_fainted = sum(1 for p in teams[2] if p.is_fainted)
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
            protocol=proto.lines,
            forfeited_by=forfeited_by.name if forfeited_by else None,
        )
