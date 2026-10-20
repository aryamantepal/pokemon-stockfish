"""Engine fidelity: how often the fast engine agrees with real Showdown battles (#44).

    python -m arena.fidelity                       # measure on the recorded fixture
    python -m arena.fidelity --engine showdown-sim # the same, for Showdown's own sim as the model
    python -m arena.fidelity --record --port 8001  # re-record the fixture from a local server

Each fixture turn holds both sides' own view of the battle before the turn (exact
stats and HP), the actions both played, which side moved first, and every Pokémon's
HP afterwards, all as Showdown resolved it. The turn is replayed through the engine's
``step`` (``DeterministicEngine``, or ``ShowdownSimEngine`` with ``--engine showdown-sim``)
with ``SAMPLES`` seeds and compared on three metrics:

- **HP after turn:** each active Pokémon's HP after Showdown's turn (end-of-turn
  effects included) is within ``HP_TOLERANCE`` of max HP of some sampled engine outcome.
- **Faints:** which sides lost a Pokémon matches the engine's most common outcome.
- **Move order:** on turns where both sides chose a move, the side that acted first
  (``|move|`` or ``|cant|``) matches ``DeterministicEngine.p1_moves_first``, or the
  side that moved first most often in Showdown's sim.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import gzip
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from tabulate import tabulate

from pkmn_engine.action import Action, ActionType
from pkmn_engine.agent import BaseAgent
from pkmn_engine.deterministic import DeterministicEngine, select_move
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, _move_from_poke_env

FIXTURE = Path(__file__).parent / "fixtures" / "fidelity-gen9randombattle.json.gz"
SAMPLES = 32
HP_TOLERANCE = 0.02  # fraction of max HP; covers rounding and percentage HP displays


def state_to_dict(state: BattleState) -> Dict[str, Any]:
    """Our own side only: the opponent fields are estimates the engine replaces anyway."""
    d = dataclasses.asdict(state)
    for key in ("opponent_active", "opponent_revealed_team", "available_actions", "available_actions_key"):
        d.pop(key)
    return d


def _move(m: Dict[str, Any]) -> MoveInfo:
    """Fixtures recorded before a MoveInfo field existed get it from poke-env's move data."""
    from poke_env.battle import Move

    data = dataclasses.asdict(_move_from_poke_env(Move(m["id"], gen=9)))
    return MoveInfo(**{**{k: data[k] for k in ("priority", "status", "status_chance")}, **m})


def state_from_dict(d: Dict[str, Any]) -> BattleState:
    def mon(p: Dict[str, Any]) -> PokemonState:
        return PokemonState(**{**p, "types": tuple(p["types"]), "moves": [_move(m) for m in p["moves"]]})

    team = [mon(p) for p in d["team"]]
    active = d["active_pokemon"]
    return BattleState(
        battle_id=d["battle_id"],
        turn_number=d["turn_number"],
        active_pokemon=next((m for m in team if m.species == active["species"]), None) if active else None,
        team=team,
        opponent_active=None,
        opponent_revealed_team=[],
        field=BattleField(**d["field"]),
        can_terastallize=d["can_terastallize"],
        force_switch=d["force_switch"],
    )


def measure(turns: List[Dict[str, Any]], samples: int = SAMPLES, engine: str = "fast") -> Dict[str, Any]:
    """Replays every fixture turn through the engine; returns agreement counts and speed."""
    hp = faints = order = order_turns = steps = 0
    elapsed = 0.0
    sim = None
    if engine == "showdown-sim":
        from pkmn_engine.showdown_sim import ShowdownSimEngine

        sim = ShowdownSimEngine(seed=0)  # one Node process; each step draws a new seed
    for t in turns:
        s1, s2 = state_from_dict(t["s1"]), state_from_dict(t["s2"])
        a1, a2 = (Action(ActionType(a["type"]), a["choice"], a["terastallize"]) for a in (t["a1"], t["a2"]))
        after = (t["after1"], t["after2"])  # HP per team slot (species can change form mid-battle)
        before = [[p.current_hp for p in s.team] for s in (s1, s2)]

        outcomes = []  # per sample: (active's team slot, HP and max HP) per side, then fainted per side
        firsts = Counter()
        for seed in range(samples):
            model = sim or DeterministicEngine(seed=seed)
            start = time.perf_counter()
            res = model.step(s1, s2, a1, a2)
            elapsed += time.perf_counter() - start
            steps += 1
            sides = (res.state1, res.state2)
            actives = tuple((s.team.index(s.active_pokemon), s.active_pokemon.current_hp, s.active_pokemon.max_hp) for s in sides)
            fainted = tuple(any(p.is_fainted and hp0 > 0 for p, hp0 in zip(s.team, before[i])) for i, s in enumerate(sides))
            outcomes.append((actives, fainted))
            firsts[getattr(res, "first", None)] += 1

        # HP: every sample's active is the same Pokémon (switches are deterministic)
        for side in (0, 1):
            slot, _, max_hp = outcomes[0][0][side]
            hp += any(abs(o[0][side][1] - after[side][slot]) <= HP_TOLERANCE * max_hp for o in outcomes)

        real_fainted = tuple(any(hp0 > 0 and hp1 == 0 for hp0, hp1 in zip(before[i], after[i])) for i in (0, 1))
        faints += Counter(o[1] for o in outcomes).most_common(1)[0][0] == real_fainted

        if a1.is_move and a2.is_move and t["first"]:
            order_turns += 1
            m1, m2 = select_move(s1.active_pokemon, a1), select_move(s2.active_pokemon, a2)
            if sim:
                p1_first = firsts["p1"] >= firsts["p2"]
            else:
                p1_first = DeterministicEngine(seed=0).p1_moves_first(s1.active_pokemon, s2.active_pokemon, m1.priority, m2.priority)
            order += (1 if p1_first else 2) == t["first"]

    if sim:
        sim.close()
    return {
        "turns": len(turns),
        "hp": hp / max(1, 2 * len(turns)),
        "faints": faints / max(1, len(turns)),
        "order": order / max(1, order_turns),
        "order_turns": order_turns,
        "turns_per_sec": steps / elapsed if elapsed else 0.0,
    }


def load_fixture(path: Path = FIXTURE) -> List[Dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)["turns"]


class _Recorder(BaseAgent):
    """Passes decisions through to ``agent`` and keeps every (state, action) it saw."""

    def __init__(self, agent: BaseAgent):
        super().__init__(name=agent.name)
        self.agent = agent
        self.log: List[tuple] = []

    def reset(self, battle_id: str) -> None:
        self.agent.reset(battle_id)

    def choose_action(self, state: BattleState) -> Action:
        action = self.agent.choose_action(state)
        self.log.append((copy.deepcopy(state), action))
        return action


def _first_movers(battle: Any) -> Dict[int, str]:
    """Turn -> 'p1'/'p2', the side whose ``|move|`` or ``|cant|`` came first that turn."""
    first: Dict[int, str] = {}
    turn = 0
    for msg in battle._replay_data:  # poke-env keeps every protocol message here
        if len(msg) > 2 and msg[1] == "turn":
            turn = int(msg[2])
        elif len(msg) > 2 and msg[1] in ("move", "cant") and turn not in first:
            first[turn] = msg[2][:2]
    return first


def record(matches: int, host: str, port: int, challenger: str, benchmark: str) -> List[Dict[str, Any]]:
    """Plays ``matches`` gen9randombattle games on a Showdown server and returns fixture turns."""
    import asyncio
    import uuid

    from poke_env import AccountConfiguration

    from arena.runner import load_agent_from_path, showdown_username
    from arena.server import server_configuration
    from pkmn_engine.agent import PokeEnvAgentAdapter

    config = server_configuration(host, port)
    tag = uuid.uuid4().hex[:4]
    recorders = [_Recorder(load_agent_from_path(name)) for name in (challenger, benchmark)]
    adapters = [
        # A generous deadline: a timed-out decision would play a move we didn't record
        PokeEnvAgentAdapter(
            agent=rec, timeout_seconds=5.0, server_configuration=config, battle_format="gen9randombattle",
            account_configuration=AccountConfiguration(showdown_username(rec.name, f"{tag}{i}"), None),
            max_concurrent_battles=1,
        )
        for i, rec in enumerate(recorders)
    ]
    asyncio.run(adapters[0].player.battle_against(adapters[1].player, n_battles=matches))

    turns = []
    for battle_tag, battle in adapters[0].player.battles.items():
        role = battle.player_role  # our s1 is the challenger, whichever Showdown side it got
        first = _first_movers(battle)
        # Each side's decisions in order, then its final position, as (state, action)
        logs = []
        for rec, adapter in zip(recorders, adapters):
            log = [(s, a) for s, a in rec.log if s.battle_id == battle_tag]
            logs.append(log + [(BattleState.from_poke_env(adapter.player.battles[battle_tag]), None)])

        def after(log: List[tuple], turn: int) -> List[int]:
            state = next(s for s, a in log if s.turn_number > turn or a is None)
            return [p.current_hp for p in state.team]

        moves = [{s.turn_number: (s, a) for s, a in log if a is not None and not s.force_switch} for log in logs]
        for turn in sorted(set(moves[0]) & set(moves[1])):
            (s1, a1), (s2, a2) = moves[0][turn], moves[1][turn]
            mover = first.get(turn)
            turns.append({
                "battle": battle_tag, "turn": turn,
                "s1": state_to_dict(s1), "s2": state_to_dict(s2),
                "a1": dataclasses.asdict(a1), "a2": dataclasses.asdict(a2),
                "first": None if mover is None else 1 if mover == role else 2,
                "after1": after(logs[0], turn), "after2": after(logs[1], turn),
            })
    return turns


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure how often the fast engine agrees with Showdown.")
    parser.add_argument("--fixture", type=Path, default=FIXTURE, help="Recorded battles (gzipped JSON).")
    parser.add_argument("--engine", choices=["fast", "showdown-sim"], default="fast", help="Model to measure. Default: %(default)s.")
    parser.add_argument("--samples", type=int, default=SAMPLES, help="Engine seeds per turn. Default: %(default)s.")
    parser.add_argument("--record", action="store_true", help="Re-record the fixture from a Showdown server.")
    parser.add_argument("--matches", type=int, default=20, help="Battles to record. Default: %(default)s.")
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--challenger", default="v0-heuristic", help="Agent for side 1 when recording.")
    parser.add_argument("--benchmark", default="max-power", help="Agent for side 2 when recording.")
    args = parser.parse_args()

    if args.record:
        turns = record(args.matches, args.host, args.port, args.challenger, args.benchmark)
        args.fixture.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(args.fixture, "wt", encoding="utf-8") as f:
            json.dump({"format": "gen9randombattle", "turns": turns}, f, separators=(",", ":"))
        print(f"Recorded {len(turns)} turns from {args.matches} battles to {args.fixture}")

    r = measure(load_fixture(args.fixture), args.samples, args.engine)
    print(tabulate(
        [
            ["Turns replayed", r["turns"]],
            ["HP after turn", f"{r['hp']:.1%}"],
            ["Faints", f"{r['faints']:.1%}"],
            ["Move order", f"{r['order']:.1%} (of {r['order_turns']} turns)"],
            ["Engine speed", f"{r['turns_per_sec']:,.0f} turns/s"],
        ],
        headers=["Engine vs Showdown", "Agreement"],
    ))


if __name__ == "__main__":
    main()
