"""Fixed positions and golden outputs for checking that a speed-up changes no result (``tests/test_perf_equivalence.py``).

``positions.json`` holds real positions (what an agent was shown in seeded local Showdown battles) as plain JSON,
so the file does not depend on how the state classes are laid out in memory. ``compute(positions)`` runs the hot
paths on them with fixed seeds and returns a JSON-ready dict of results (hashes of whole post-turn states, the
evaluation's floats, the actions and values the search agents pick, and full battle protocols). The checked-in
``golden.json`` was recorded from the code before any optimisation.

    python scripts/perf_golden.py positions tests/golden/perf_positions.json   # sample positions (needs Showdown)
    python scripts/perf_golden.py record tests/golden/perf_golden.json         # record the golden outputs
    python scripts/perf_golden.py check tests/golden/perf_golden.json          # compare the current code to it
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LANGFUSE_HOST", "")

from pkmn_engine.action import Action, ActionType  # noqa: E402
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState  # noqa: E402

GOLDEN_DIR = ROOT / "tests" / "golden"
POSITIONS = GOLDEN_DIR / "perf_positions.json"
GOLDEN = GOLDEN_DIR / "perf_golden.json"


# --- positions as JSON ---------------------------------------------------------------------------


def _field_names(cls) -> List[str]:
    import dataclasses

    return [f.name for f in dataclasses.fields(cls)]


def mon_to_dict(p: PokemonState) -> Dict[str, Any]:
    d = {name: getattr(p, name) for name in _field_names(PokemonState) if name not in ("moves", "types", "stats", "boosts", "speed_obs")}  # speed_obs: agent evidence, no simulator reads it
    d.update(types=list(p.types), stats=dict(p.stats), boosts=dict(p.boosts), moves=[{n: getattr(m, n) for n in _field_names(MoveInfo)} for m in p.moves])
    return d


def mon_from_dict(d: Dict[str, Any]) -> PokemonState:
    d = dict(d)
    d["types"] = tuple(d["types"])
    d["moves"] = [MoveInfo(**m) for m in d["moves"]]
    return PokemonState(**d)


def _index(mon: Optional[PokemonState], mons: List[PokemonState]):
    """Where ``mon`` sits in ``mons`` by identity (the aliasing a state keeps), else the Pokémon itself."""
    if mon is None:
        return None
    for i, p in enumerate(mons):
        if p is mon:
            return i
    return mon_to_dict(mon)


def state_to_dict(s: BattleState) -> Dict[str, Any]:
    return {
        "battle_id": s.battle_id, "turn_number": s.turn_number,
        "team": [mon_to_dict(p) for p in s.team], "active": _index(s.active_pokemon, s.team),
        "opponent_revealed_team": [mon_to_dict(p) for p in s.opponent_revealed_team],
        "opponent_active": _index(s.opponent_active, s.opponent_revealed_team),
        "field": {"weather": s.field.weather, "terrain": s.field.terrain,
                  "side_conditions": dict(s.field.side_conditions), "opponent_side_conditions": dict(s.field.opponent_side_conditions)},
        "can_terastallize": s.can_terastallize, "force_switch": s.force_switch, "opponent_team_size": s.opponent_team_size,
        "available_actions": None if s.available_actions is None else [[a.type.value, a.choice, a.terastallize] for a in s.available_actions],
        "available_actions_key": None if s.available_actions_key is None else list(s.available_actions_key),
    }


def state_from_dict(d: Dict[str, Any]) -> BattleState:
    team = [mon_from_dict(p) for p in d["team"]]
    revealed = [mon_from_dict(p) for p in d["opponent_revealed_team"]]
    pick = lambda ref, mons: mons[ref] if isinstance(ref, int) else mon_from_dict(ref) if ref is not None else None
    f = d["field"]
    state = BattleState(
        battle_id=d["battle_id"], turn_number=d["turn_number"], active_pokemon=pick(d["active"], team), team=team,
        opponent_active=pick(d["opponent_active"], revealed), opponent_revealed_team=revealed,
        field=BattleField(f["weather"], f["terrain"], dict(f["side_conditions"]), dict(f["opponent_side_conditions"])),
        can_terastallize=d["can_terastallize"], force_switch=d["force_switch"], opponent_team_size=d["opponent_team_size"],
    )
    if d["available_actions"] is not None:
        state.available_actions = [Action(ActionType(t), c, tera) for t, c, tera in d["available_actions"]]
        state.available_actions_key = tuple(d["available_actions_key"])
    return state


def load_positions(path: Path = POSITIONS) -> List[BattleState]:
    return [state_from_dict(d) for d in json.loads(Path(path).read_text())]


# --- snapshots -------------------------------------------------------------------------------------


def snap(state: BattleState) -> Dict[str, Any]:
    """Everything a result state holds that the searches read, plus its aliasing, as JSON-ready data."""
    return state_to_dict(state)


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=repr).encode()).hexdigest()[:16]


def result_digest(r) -> str:
    return digest({
        "s1": snap(r.state1), "s2": snap(r.state2), "winner": r.winner,
        "first": getattr(r, "first", None), "defaulted": list(getattr(r, "defaulted", ())),
    })


# --- position sampling (needs a built Showdown) -------------------------------------------------------


def sample_positions(count: int = 16, seed: int = 5) -> List[Dict[str, Any]]:
    """States a heuristic bot was shown in seeded local battles: the opening, mid-game, and forced switches."""
    from agents.v0_heuristic.agent import HeuristicBot
    from arena.local import BattleHost, play_battle
    from arena.runner import TimedAgentWrapper
    from concurrent.futures import ThreadPoolExecutor

    seen: List[BattleState] = []

    class Recorder(HeuristicBot):
        def choose_action(self, state):
            seen.append(state_from_dict(state_to_dict(state)))  # a copy: the battle goes on mutating its own objects
            return super().choose_action(state)

    chosen: List[BattleState] = []
    with BattleHost() as host, ThreadPoolExecutor(max_workers=2) as pool:
        for index in range(6):
            seen.clear()
            ours, theirs = TimedAgentWrapper(Recorder(), 5.0, seed=seed), TimedAgentWrapper(HeuristicBot(), 5.0, seed=seed + 1)
            play_battle(host, ours, theirs, index=index, seed=seed, pool=pool)
            # the opening, then a spread of later turns, and every forced switch up to two
            picks = [seen[0]] + [s for s in seen[1:] if s.force_switch][:2] + seen[3::5][:2]
            chosen.extend(picks)
    forced = [s for s in chosen if s.force_switch]
    rest = [s for s in chosen if not s.force_switch]
    out = forced[:3] + rest[: count - min(3, len(forced))]
    return [state_to_dict(s) for s in out]


# --- golden outputs --------------------------------------------------------------------------------


def _round_values(values: Dict[Action, float]) -> List[Any]:
    return [[repr(a), v] for a, v in values.items()]


def _narrow_arceus() -> Any:
    """Arceus deepening 2 actions against 2 replies, the setting ``golden.json`` was recorded at."""
    from agents.arceus.agent import Arceus

    agent = Arceus()
    agent.top_k = agent.top_k_replies = 2
    return agent


def compute(positions: List[BattleState], *, battles: bool = True, quiet: bool = True, heavy: Optional[int] = None) -> Dict[str, Any]:
    """Runs the hot paths on ``positions`` with fixed seeds; returns JSON-ready results. ``heavy`` limits the
    slow Showdown-backed agent runs (SearchBot and Arceus) to the first positions: each engine's seed stream is
    sequential, so the results are a prefix of the full run's."""
    import agents.pokechamp.search as search
    import agents.v1_search.agent as v1
    from agents.v1_search.agent import SearchBot
    from pkmn_engine.deterministic import DeterministicEngine
    from pkmn_engine.showdown_sim import ShowdownSimEngine, available

    if quiet:
        logging.disable(logging.CRITICAL)
    out: Dict[str, Any] = {}
    states = [state_from_dict(state_to_dict(p)) for p in positions]  # fresh copies, so no run sees another's edits

    # 1. DeterministicEngine.step over every legal action against every reply, one engine across all calls
    # (so RNG consumption order is checked too), and SearchBot's evaluation of each result.
    bot = SearchBot(engine=DeterministicEngine(seed=1))
    engine = DeterministicEngine(seed=7)
    step_digests, eval_values, position_evals = [], [], []
    for state in states:
        opp = bot._opponent_view(state)
        position_evals.append(bot.evaluate_state(state, opp))
        position_evals.append(sorted(bot.evaluation_components(state, opp).items()))
        replies = SearchBot._replies(engine, opp)
        for a in state.get_legal_actions():
            for b in replies:
                r = engine.step(state, opp, a, b)
                step_digests.append(result_digest(r))
                eval_values.append(bot.evaluate_state(r.state1, r.state2))
    out["det_step"] = step_digests
    out["evaluate_state"] = eval_values
    out["evaluate_positions"] = position_evals
    out["det_rng_after"] = engine.rng.random()

    # 2. SearchBot on the fast sim: the values and the chosen action. A huge budget and no round cap, so the
    # time budget cannot change how many samples are taken.
    def run_searchbot(shared_engine, max_samples=4, only=None):
        records = []
        for state in states[:only]:  # one engine across positions, so its seed stream is checked too
            sb = SearchBot(engine=shared_engine, budget_ms=1e7, max_samples=max_samples)
            captured = []
            real = sb._search
            sb._search = lambda *a, _real=real, **k: captured.append(_real(*a, **k)) or captured[-1]
            action = sb.choose_action(state)
            records.append({"action": repr(action), "values": [_round_values(v) for v in captured]})
        return records

    old_cap = v1.ROUND_CAP_S
    v1.ROUND_CAP_S = float("inf")
    try:
        out["searchbot_det"] = run_searchbot(DeterministicEngine(seed=42))

        if available():
            # 3. ShowdownSimEngine.step_many (seeded and unseeded rounds), then SearchBot and Arceus on it.
            with ShowdownSimEngine(seed=42) as sd:
                sm = []
                for k, state in enumerate(states):
                    opp = search.opponent_view(state, sd)
                    replies = SearchBot._replies(sd, opp)
                    pairs = [(a, b) for a in state.get_legal_actions() for b in replies]
                    for r in sd.step_many(state, opp, pairs, seed=1000 + k):
                        sm.append(result_digest(r))
                    for r in sd.step_many(state, opp, pairs[:6]):  # the engine's own seed stream
                        sm.append(result_digest(r))
                    sm.append(digest([snap(opp)]))  # the sampled opponent sets
                out["showdown_step_many"] = sm
            with ShowdownSimEngine(seed=42) as sd2:
                out["searchbot_showdown"] = run_searchbot(sd2, only=heavy)

            arceus = []
            agent = _narrow_arceus()
            agent._engine = ShowdownSimEngine(seed=42, workers=1)
            real_pruned = search._pruned_values
            captured: List[Any] = []

            def spy(*a, **k):
                values = real_pruned(*a, **k)
                captured.append([[repr(act), v] for act, v in values])
                return values

            search._pruned_values = spy
            try:
                for state in states[:heavy]:
                    captured.clear()
                    arceus.append({"action": repr(agent.choose_action(state)), "values": list(captured)})
            finally:
                search._pruned_values = real_pruned
                agent._engine.close()
            out["arceus"] = arceus

            if battles:
                out["battles_showdown"] = _local_battles()
    finally:
        v1.ROUND_CAP_S = old_cap

    if battles:
        out["battles_fast"] = _fast_battles()
    if quiet:
        logging.disable(logging.NOTSET)
    return out


def _fast_battles() -> List[Dict[str, Any]]:
    """Seeded battles on the fast sim (agents and engine seeded; a huge search budget so time can't matter)."""
    from agents.max_power.agent import MaxPowerBot
    from agents.v0_heuristic.agent import HeuristicBot
    from agents.v1_search.agent import SearchBot
    from arena.sim import BattleSimulator
    from pkmn_engine.deterministic import DeterministicEngine

    res = []
    for seed in (3, 4):
        searcher = SearchBot(engine=DeterministicEngine(seed=42), budget_ms=1e7, max_samples=4)
        r = BattleSimulator(seed=seed).run_battle(searcher, HeuristicBot())
        res.append({"winner": r.winner, "turns": r.turns, "protocol": digest(r.protocol)})
        r = BattleSimulator(seed=seed).run_battle(HeuristicBot(), MaxPowerBot())
        res.append({"winner": r.winner, "turns": r.turns, "protocol": digest(r.protocol)})
    return res


def _local_battles() -> List[Dict[str, Any]]:
    """Seeded local Showdown battles with the search agents given budgets that cannot expire."""
    import agents.v1_search.agent as v1
    from agents.v0_heuristic.agent import HeuristicBot
    from agents.v1_search.agent import SearchBot
    from arena.local import BattleHost, play_battle
    from arena.runner import TimedAgentWrapper
    from concurrent.futures import ThreadPoolExecutor

    res = []
    with BattleHost() as host, ThreadPoolExecutor(max_workers=2) as pool:
        for name, make, seed in (("mewtwo", lambda: SearchBot(budget_ms=1e7, max_samples=4), 11), ("arceus", _narrow_arceus, 12)):
            challenger = make()
            ta, tb = TimedAgentWrapper(challenger, 600.0, reset_timeout_seconds=600.0, seed=seed), TimedAgentWrapper(HeuristicBot(), 600.0, seed=seed + 1)
            r = play_battle(host, ta, tb, index=0, seed=seed, pool=pool, keep_protocol=True)
            challenger.close() if hasattr(challenger, "close") else None
            engine = getattr(challenger, "_engine", None)
            if engine is not None and hasattr(engine, "close"):
                engine.close()
            res.append({"agent": name, "outcome": r.record["outcome"], "turns": r.record["turns"], "protocol": digest(r.protocol)})
    return res


def main(argv: List[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "positions":
        Path(argv[2]).write_text(json.dumps(sample_positions(), indent=0) + "\n")
        return 0
    if cmd in ("record", "check"):
        import agents.v1_search.agent as v1

        old = v1.ROUND_CAP_S
        result = compute(load_positions())
        v1.ROUND_CAP_S = old
        path = Path(argv[2])
        if cmd == "record":
            path.write_text(json.dumps(result, indent=0) + "\n")
            print(f"recorded {path}")
            return 0
        golden = json.loads(path.read_text())
        bad = [k for k in golden if json.loads(json.dumps(result.get(k))) != golden[k]]
        print("equal" if not bad else f"DIFFERENT: {bad}")
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
