"""Builds the eval fixtures once. A normal eval run never calls this: it reads the files this writes.

Every step is free (local Showdown, no model). Run from the repo root:

    export SHOWDOWN_DIR=.showdown LANGFUSE_HOST=
    PYTHONPATH=$PWD python tests/evals/build_fixtures.py record   --battles 24 --seed 7 --out /tmp/recorded.pkl
    PYTHONPATH=$PWD python tests/evals/build_fixtures.py truth    --recorded /tmp/recorded.pkl --workers 4
    PYTHONPATH=$PWD python tests/evals/build_fixtures.py assemble --recorded /tmp/recorded.pkl

* ``record``: plays SearchBot against SearchBot on Showdown's simulator and keeps every decision's position and
  choice. Both sides are recorded, so each turn gives two predict cases (what each side did, from the other's view).
* ``truth``: for the positions picked as propose cases, plays ``--playouts`` HeuristicBot-vs-HeuristicBot games
  from the position per first action, and does the same for the hand-built known-failure positions. Writes
  ``fixtures/playouts.json``.
* ``assemble``: picks the cases, adds the evaluate cases from the leaf diagnostic
  (``results/pokechamp-leaf-diagnostic-2026-11-20``, whose playout truth is reused as is), and writes
  ``fixtures/fixtures.pkl`` (positions) and ``fixtures/ground_truth.json`` (readable answers).
"""

from __future__ import annotations

import argparse
import copy
import json
import multiprocessing as mp
import os
import pickle
import random
import sys
import threading
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ["LANGFUSE_HOST"] = ""
os.environ["LANGFUSE_BASE_URL"] = ""

FIXTURES = HERE / "fixtures"
DIAG = ROOT / "results" / "pokechamp-leaf-diagnostic-2026-11-20"

from agents.pokechamp import search  # noqa: E402
from agents.v0_heuristic.agent import HeuristicBot  # noqa: E402
from agents.v1_search.agent import SearchBot  # noqa: E402
from eval_metrics import action_key, collapse_keys  # noqa: E402
from pkmn_engine.agent import BaseAgent  # noqa: E402
from pkmn_engine.showdown_sim import ShowdownSimEngine  # noqa: E402

PROPOSE_N = 30
PREDICT_N = 30
EVAL_PAIRS_MAX = 40
LEGALITY_N = 30
PLAYOUT_TURNS = 40
_ENGINE = None


def engine():
    """One Showdown simulator per process, for sampling the opponent's unrevealed sets."""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = ShowdownSimEngine(seed=11)
    return _ENGINE


# --- record -----------------------------------------------------------------


class Recorder(BaseAgent):
    """Plays like ``inner`` and keeps each decision: (battle, turn, who, state, chosen action)."""

    def __init__(self, name: str, inner: BaseAgent, log: list, lock: threading.Lock):
        super().__init__(name=name)
        self.inner, self.log, self.lock = inner, log, lock

    def reset(self, battle_id: str) -> None:
        self.inner.reset(battle_id)

    def choose_action(self, state):
        action = self.inner.choose_action(state)
        with self.lock:
            self.log.append({"battle": state.battle_id, "turn": state.turn_number, "who": self.name,
                             "state": copy.deepcopy(state), "action": action})
        return action


def cmd_record(args) -> None:
    from arena.local import BattleHost, play_battle
    from arena.runner import TimedAgentWrapper

    log: list = []
    lock = threading.Lock()
    a = Recorder("RecA", SearchBot(), log, lock)
    b = Recorder("RecB", SearchBot(), log, lock)
    ta = TimedAgentWrapper(a, 30.0, reset_timeout_seconds=30.0, seed=args.seed)
    tb = TimedAgentWrapper(b, 30.0, reset_timeout_seconds=30.0, seed=args.seed + 1)
    with BattleHost() as host:
        for i in range(args.battles):
            result = play_battle(host, ta, tb, index=i, seed=args.seed, battle_timeout_seconds=900.0)
            print(f"battle {i + 1}/{args.battles}: {result.record.get('outcome')} turns={result.record.get('turns')} "
                  f"decisions={len(log)}", flush=True)
    for agent in (a.inner, b.inner):
        close = getattr(agent, "close", None)
        if close:
            close()
    with open(args.out, "wb") as f:
        pickle.dump(log, f)
    print(f"{len(log)} decisions in {args.out}")


# --- playouts ---------------------------------------------------------------


def playout(engine, bots, s1, s2) -> str:
    """One game to the end from (s1, s2): ``p1`` (us), ``p2``, ``draw``, or ``cap`` / ``unseen`` if unresolved."""
    for _ in range(PLAYOUT_TURNS):
        if not any(not m.is_fainted for m in s1.team) or not any(not m.is_fainted for m in s2.team):
            return "unseen"
        result = engine.step(s1, s2, bots[0].choose_action(s1), bots[1].choose_action(s2))
        if result.winner:
            return result.winner
        s1, s2 = result.state1, result.state2
    return "cap"


def fill_bench(s1, s2, pool, rng):
    """Copies of the position where unrevealed opponent slots hold stand-ins from ``pool`` (``(battle, mon)``)."""
    s1, s2 = copy.deepcopy(s1), copy.deepcopy(s2)
    need = (s1.opponent_team_size or len(s2.team)) - len(s2.team)
    taken = {m.species for m in s2.team}
    candidates = [m for battle, m in pool if battle != s1.battle_id and m.species not in taken]
    fillers = []
    for mon in rng.sample(candidates, min(max(need, 0), len(candidates))):
        mon = copy.deepcopy(mon)
        mon.current_hp, mon.status, mon.status_turns, mon.active_turns, mon.protect_counter = mon.max_hp, None, 0, 0, 0
        mon.boosts = {k: 0 for k in mon.boosts}
        mon.terastallized = False
        fillers.append(mon)
    s2.team.extend(fillers)
    s1.opponent_revealed_team = list(s1.opponent_revealed_team) + fillers
    s1.opponent_team_size = None
    return s1, s2


def action_playouts(job):
    """Win fraction of each first action (Tera variants collapsed onto the plain move), from one position."""
    case_id, state, opp_state, pool, playouts, our_policy = job
    from agents.setup_sweeper.agent import SetupSweeper

    engine = ShowdownSimEngine(seed=zlib.crc32(case_id.encode()) % 100_000)
    ours = SetupSweeper() if our_policy == "setup-sweeper" else HeuristicBot()
    bots = (ours, HeuristicBot())
    rows = {}
    try:
        seen, plain = set(), []
        for action in state.get_legal_actions():
            if not action.terastallize and action_key(action) not in seen:
                seen.add(action_key(action))
                plain.append(action)
        for action in plain:
            ends = []
            for k in range(playouts):
                rng = random.Random(f"{case_id}/{action_key(action)}/{k}")
                s1, s2 = fill_bench(state, opp_state, pool, rng) if state.opponent_team_size else (
                    copy.deepcopy(state), copy.deepcopy(opp_state))
                theirs = bots[1].choose_action(s2)
                result = engine.step(s1, s2, action, theirs)
                if result.winner:
                    ends.append(result.winner)
                else:
                    ends.append(playout(engine, bots, result.state1, result.state2))
            resolved = [e for e in ends if e in ("p1", "p2", "draw")]
            wins = sum(1 for e in resolved if e == "p1") + 0.5 * sum(1 for e in resolved if e == "draw")
            rows[action_key(action)] = {"win_rate": wins / len(resolved) if resolved else None,
                                        "resolved": len(resolved), "playouts": playouts}
    finally:
        engine.close()
    return case_id, rows


def pick_decisions(recorded: list) -> list[dict]:
    """Our-side decisions that are real choices (not forced, 3+ distinct plain actions), spread over battles."""
    out = []
    for r in recorded:
        s = r["state"]
        legal = s.get_legal_actions()
        if s.force_switch or s.active_pokemon is None or s.opponent_active is None:
            continue
        if len({action_key(a) for a in legal}) < 4:
            continue
        out.append(r)
    return out


def spread(items: list, n: int, rng: random.Random) -> list:
    """``n`` items, as even over battles as the list allows."""
    by_battle: dict = {}
    for r in items:
        by_battle.setdefault(r["battle"], []).append(r)
    for v in by_battle.values():
        rng.shuffle(v)
    picked = []
    while len(picked) < n and any(by_battle.values()):
        for v in by_battle.values():
            if v and len(picked) < n:
                picked.append(v.pop())
    return picked


def cmd_truth(args) -> None:
    import eval_known_failures as known_failures

    recorded = pickle.load(open(args.recorded, "rb"))
    rng = random.Random(1)
    pool = list({(r["battle"], m.species): (r["battle"], m)
                 for r in recorded for m in r["state"].opponent_revealed_team}.values())
    candidates = spread(pick_decisions(recorded), args.candidates, rng)
    jobs = []
    views = {}
    for i, r in enumerate(candidates):
        s = r["state"]
        views[f"rec{i:03d}"] = (s, search.opponent_view(s, engine()))  # drawn once: the playouts and the case share it
        jobs.append((f"rec{i:03d}", s, views[f"rec{i:03d}"][1], pool, args.playouts, "heuristic"))
    for case in known_failures.propose_cases():
        jobs.append((case["id"], case["state"], case["opp_state"], pool, args.playouts,
                     case.get("playout_policy", "heuristic")))
    rows = {}
    with mp.Pool(args.workers) as p:
        for n, (case_id, row) in enumerate(p.imap_unordered(action_playouts, jobs), 1):
            rows[case_id] = row
            print(f"{n}/{len(jobs)} {case_id}", flush=True)
    FIXTURES.mkdir(exist_ok=True)
    meta = {"playouts": args.playouts, "candidates": {f"rec{i:03d}": {"battle": r["battle"], "turn": r["turn"], "who": r["who"]}
                                                       for i, r in enumerate(candidates)}}
    (FIXTURES / "playouts.json").write_text(json.dumps({"meta": meta, "rows": rows}, indent=1))
    pickle.dump(views,
                open(FIXTURES / "propose_candidates.pkl", "wb"))


# --- assemble ---------------------------------------------------------------


GOOD_TOLERANCE = 0.10  # an action within this of the best playout win rate counts as good
DECISIVE_GAP = 0.15  # the best must beat the median action by this much for the case to be kept
MAX_GOOD = 3  # and at most this many actions may be good, or recall@3 is trivial


def cmd_assemble(args) -> None:
    import eval_known_failures as known_failures

    recorded = pickle.load(open(args.recorded, "rb"))
    play = json.loads((FIXTURES / "playouts.json").read_text())
    cands = pickle.load(open(FIXTURES / "propose_candidates.pkl", "rb"))
    rng = random.Random(2)
    positions: dict = {}
    truth: dict = {}

    # propose: the best action by playout win rate
    kept, dropped = 0, 0
    for case_id, (state, opp_state) in cands.items():
        rows = {k: v["win_rate"] for k, v in play["rows"][case_id].items() if v["win_rate"] is not None}
        if len(rows) < 4:
            dropped += 1
            continue
        best = max(rows.values())
        median = sorted(rows.values())[len(rows) // 2]
        good = sorted(k for k, v in rows.items() if v >= best - GOOD_TOLERANCE)
        if best - median < DECISIVE_GAP or len(good) > MAX_GOOD:
            dropped += 1
            continue
        positions[case_id] = {"state": state, "opp_state": opp_state}
        truth[case_id] = {"tag": "propose", "good": good, "win_rates": {k: round(v, 3) for k, v in rows.items()},
                          "n_actions": len(rows), "turn": state.turn_number, "playouts": play["meta"]["playouts"]}
        kept += 1
    print(f"propose: kept {kept}, dropped {dropped} (not decisive)")

    # predict: what the opponent did
    by_turn = {}
    for r in recorded:
        by_turn.setdefault((r["battle"], r["turn"], r["who"]), r)
    predict_pool = []
    skipped = 0
    for (battle, turn, who), r in by_turn.items():
        other = by_turn.get((battle, turn, "RecB" if who == "RecA" else "RecA"))
        s = r["state"]
        if other is None or s.force_switch or other["state"].force_switch or s.opponent_active is None:
            continue
        opp_state = search.opponent_view(s, engine())
        legal_keys = {action_key(a) for a in opp_state.get_legal_actions()}
        actual = action_key(other["action"])
        if actual not in legal_keys:  # the opponent used a move the view doesn't list: no role could name it
            skipped += 1
            continue
        predict_pool.append({"id": f"{battle}#t{turn}#{who}", "state": s, "opp_state": opp_state, "actual": actual,
                             "battle": battle, "turn": turn, "n_opp_actions": len(collapse_keys(opp_state.get_legal_actions()))})
    for r in spread([dict(p) for p in predict_pool], PREDICT_N, rng):
        cid = f"pred{len([k for k in truth if k.startswith('pred')]):03d}"
        positions[cid] = {"state": r["state"], "opp_state": r["opp_state"]}
        truth[cid] = {"tag": "predict", "actual": r["actual"], "source": r["id"], "n_opp_actions": r["n_opp_actions"]}
    print(f"predict: {sum(1 for k in truth if k.startswith('pred'))} cases, {skipped} unanswerable skipped")

    # evaluate: sibling pairs from the leaf diagnostic, ordered by saved playout truth
    sys.path.insert(0, str(DIAG))
    from common import load_positions, read_jsonl  # noqa: E402
    diag = load_positions()
    gt = {r["id"]: r for r in read_jsonl(DIAG / "ground_truth.jsonl")}
    by_decision: dict = {}
    for i, r in enumerate(diag):
        by_decision.setdefault(r["decision"], []).append((i, r))
    pairs = []
    for decision, items in by_decision.items():
        units = {}
        for i, r in items:
            key = r["group"] or f"single{i}"
            units.setdefault(key, []).append((i, r))
        unit_list = []
        for key, members in units.items():
            truths = [gt[f"p{i:04d}"]["truth_filled"] for i, _ in members if gt[f"p{i:04d}"]["truth_filled"] is not None]
            if truths and not members[0][1]["state"].force_switch:
                unit_list.append((key, members[0], sum(truths) / len(truths), len(truths)))
        for x in range(len(unit_list)):
            for y in range(x + 1, len(unit_list)):
                a, b = unit_list[x], unit_list[y]
                margin = 0.15 if (a[3] > 1 and b[3] > 1) else 0.20
                if abs(a[2] - b[2]) >= margin:
                    hi, lo = (a, b) if a[2] > b[2] else (b, a)
                    pairs.append((decision, hi, lo))
    rng.shuffle(pairs)
    used, n_pairs = set(), 0
    for decision, hi, lo in pairs:
        if n_pairs >= EVAL_PAIRS_MAX or hi[1][0] in used or lo[1][0] in used:
            continue
        used.update((hi[1][0], lo[1][0]))
        cid = f"eval{n_pairs:03d}"
        positions[cid + "-hi"] = {"state": hi[1][1]["state"], "opp_state": hi[1][1]["opp_state"]}
        positions[cid + "-lo"] = {"state": lo[1][1]["state"], "opp_state": lo[1][1]["opp_state"]}
        truth[cid] = {"tag": "evaluate", "kind": "order", "better": cid + "-hi", "worse": cid + "-lo",
                      "truth_better": round(hi[2], 3), "truth_worse": round(lo[2], 3), "decision": decision,
                      "source": "leaf-diagnostic"}
        n_pairs += 1
    print(f"evaluate: {n_pairs} sibling pairs from {len(by_decision)} leaf-diagnostic decisions")

    # evaluate, second source: from a recorded decision, the position after its best and after its worst first action
    # (one simulated turn each, the opponent answering as HeuristicBot does in the playouts). Ground truth: those two
    # actions' playout win rates, at least 25 points apart.
    n_leaf = 0
    for case_id, (state, opp_state) in cands.items():
        if n_pairs >= EVAL_PAIRS_MAX:
            break
        rows = {k: v for k, v in play["rows"][case_id].items() if v["win_rate"] is not None and v["resolved"] >= 20}
        if len(rows) < 3:
            continue
        ranked = sorted(rows.items(), key=lambda kv: -kv[1]["win_rate"])
        (hi_key, hi), (lo_key, lo) = ranked[0], ranked[-1]
        if hi["win_rate"] - lo["win_rate"] < 0.25:
            continue
        reply = HeuristicBot().choose_action(opp_state)
        leaves = []
        for key in (hi_key, lo_key):
            action = next(a for a in state.get_legal_actions() if action_key(a) == key and not a.terastallize)
            leaves.append(engine().step(copy.deepcopy(state), copy.deepcopy(opp_state), action, reply))
        if any(r.winner for r in leaves):
            continue
        cid = f"eval{n_pairs:03d}"
        positions[cid + "-hi"] = {"state": leaves[0].state1, "opp_state": leaves[0].state2}
        positions[cid + "-lo"] = {"state": leaves[1].state1, "opp_state": leaves[1].state2}
        truth[cid] = {"tag": "evaluate", "kind": "order", "better": cid + "-hi", "worse": cid + "-lo",
                      "truth_better": round(hi["win_rate"], 3), "truth_worse": round(lo["win_rate"], 3),
                      "source": f"playout-leaf:{case_id}:{hi_key}>{lo_key}"}
        n_pairs += 1
        n_leaf += 1
    print(f"evaluate: {n_leaf} more pairs from recorded decisions, {n_pairs} in all")

    # legality: forced switches and ordinary positions from the diagnostic
    forced = [r for r in diag if r["state"].force_switch]
    ordinary = [r for r in diag if not r["state"].force_switch]
    rng.shuffle(forced)
    rng.shuffle(ordinary)
    for j, r in enumerate(forced[:10] + ordinary[:LEGALITY_N - 10]):
        cid = f"legal{j:03d}"
        positions[cid] = {"state": r["state"], "opp_state": r["opp_state"]}
        truth[cid] = {"tag": "legality", "forced_switch": bool(r["state"].force_switch)}

    # known failures
    for case in known_failures.all_cases():
        positions[case["id"]] = {"state": case["state"], "opp_state": case["opp_state"]}
        for extra in case.get("extra_positions", {}):
            positions[extra] = case["extra_positions"][extra]
        truth[case["id"]] = case["truth"] | ({"playout_check": play["rows"].get(case["id"])} if case["id"] in play["rows"] else {})

    with open(FIXTURES / "fixtures.pkl", "wb") as f:
        pickle.dump(positions, f)
    (FIXTURES / "ground_truth.json").write_text(json.dumps(truth, indent=1, sort_keys=True))
    counts = {}
    for t in truth.values():
        counts[t["tag"]] = counts.get(t["tag"], 0) + 1
    print("cases by tag:", counts, "positions:", len(positions))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("record")
    p.add_argument("--battles", type=int, default=24)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", required=True)
    p = sub.add_parser("truth")
    p.add_argument("--recorded", required=True)
    p.add_argument("--candidates", type=int, default=60, help="positions to play out; about half are kept")
    p.add_argument("--playouts", type=int, default=24)
    p.add_argument("--workers", type=int, default=4)
    p = sub.add_parser("assemble")
    p.add_argument("--recorded", required=True)
    args = parser.parse_args()
    {"record": cmd_record, "truth": cmd_truth, "assemble": cmd_assemble}[args.cmd](args)


if __name__ == "__main__":
    main()
