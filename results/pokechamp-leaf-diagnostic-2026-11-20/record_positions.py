"""Play local Showdown battles and record the leaf positions PokeChamp's search scores.

Runs ``agents/pokechamp_nollm`` (N=8 sims per pair, lambda 1.0, SearchBot's heuristic as the scorer)
against ``v1-search`` through ``arena.run``. Two wrappers, no change to agent code:

* ``search.minimax`` opens a "decision" and, when it returns, picks what to keep.
* ``ShowdownSimEngine.step_many`` hands over each sample's results while a decision is open.

Per decision it may keep (a) all the unfinished sims of 3 random (ours, theirs) pairs, a "pair" decision,
and (b) 3 single leaves drawn at random from the rest. Records are appended to ``positions.pkl``, one pickled
dict each, so a second run adds to the first. ``positions.jsonl`` is rewritten from the pickle with the prompts.

    python results/pokechamp-leaf-diagnostic-2026-11-20/record_positions.py --battles 14 --seed 1
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import random
import sys
import threading

from common import POSITIONS, POSITIONS_JSONL, HERE, load_positions  # noqa: E402  (also fixes sys.path)

from agents.pokechamp import prompts, search
from pkmn_engine.showdown_sim import ShowdownSimEngine

PAIRS_PER_DECISION = 3
MIN_SIMS_PER_GROUP = 4
SINGLES_PER_DECISION = 3
# Per-run settings, set from the command line (a second run adds to the first)
settings = {"pair_prob": 0.016, "single_prob": 0.05, "max_pair_decisions": 9, "max_singles": 100}

_local = threading.local()
_rng = random.Random(0)
_count = {"pair_decisions": 0, "singles": 0, "decisions": 0, "positions": 0}


def _wrap_step_many(real):
    def step_many(self, s1, s2, pairs, **kw):
        results = real(self, s1, s2, pairs, **kw)
        ctx = getattr(_local, "ctx", None)
        if ctx is not None:
            ctx["pairs"] = list(pairs)
            ctx["samples"].append([(k, r.state1, r.state2) for k, r in enumerate(results) if not r.winner])
        return results
    return step_many


def _save(records):
    with open(POSITIONS, "ab") as f:
        for r in records:
            pickle.dump(r, f)
    _count["positions"] += len(records)


def _keep(ctx, state):
    by_pair = {}
    for sample, leaves in enumerate(ctx["samples"]):
        for k, s1, s2 in leaves:
            by_pair.setdefault(k, []).append((sample, s1, s2))
    if not by_pair:
        return
    decision = f"{state.battle_id}#t{state.turn_number}#{_count['decisions']}"
    pairs = ctx["pairs"]
    records, used = [], set()

    def record(kind, k, sample, s1, s2, group=None):
        ours, theirs = pairs[k]
        records.append({"kind": kind, "battle": state.battle_id, "turn": state.turn_number, "decision": decision,
                        "group": group, "sim": sample, "ours": search.describe_action(ours),
                        "theirs": search.describe_action(theirs), "state": s1, "opp_state": s2})

    eligible = [k for k, v in by_pair.items() if len(v) >= MIN_SIMS_PER_GROUP]
    if (_count["pair_decisions"] < settings["max_pair_decisions"] and len(eligible) >= PAIRS_PER_DECISION
            and _rng.random() < settings["pair_prob"]):
        _count["pair_decisions"] += 1
        for k in _rng.sample(eligible, PAIRS_PER_DECISION):
            used.add(k)
            for sample, s1, s2 in by_pair[k]:
                record("pair", k, sample, s1, s2, group=f"{decision}/p{k}")
    pool = [(k, sample, s1, s2) for k, v in by_pair.items() if k not in used for sample, s1, s2 in v]
    if _count["singles"] < settings["max_singles"] and pool and _rng.random() < settings["single_prob"]:
        for k, sample, s1, s2 in _rng.sample(pool, min(SINGLES_PER_DECISION, len(pool))):
            _count["singles"] += 1
            record("single", k, sample, s1, s2)
    _save(records)


def _wrap_minimax(real):
    def minimax(state, depth, roles, engine, **kw):
        _count["decisions"] += 1
        _local.ctx = {"samples": [], "pairs": []}
        try:
            action = real(state, depth, roles, engine, **kw)
            _keep(_local.ctx, state)
            return action
        finally:
            _local.ctx = None
    return minimax


def write_jsonl() -> None:
    """positions.jsonl: id, kind, battle, turn, decision, group, sim and the exact evaluate_prompt messages."""
    rows = []
    for i, r in enumerate(load_positions()):
        rows.append({"id": f"p{i:04d}", **{k: r[k] for k in ("kind", "battle", "turn", "decision", "group", "sim", "ours", "theirs")},
                     "prompt": prompts.evaluate_prompt(r["state"])})
    with open(POSITIONS_JSONL, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(rows)} positions in {POSITIONS_JSONL}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--battles", type=int, default=14)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--pair-prob", type=float, default=settings["pair_prob"], help="chance a decision keeps 3 whole pair groups")
    parser.add_argument("--single-prob", type=float, default=settings["single_prob"], help="chance a decision keeps 3 single leaves")
    parser.add_argument("--max-pair-decisions", type=int, default=settings["max_pair_decisions"])
    parser.add_argument("--max-singles", type=int, default=settings["max_singles"])
    parser.add_argument("--jsonl-only", action="store_true", help="just rebuild positions.jsonl from positions.pkl")
    args = parser.parse_args()
    if args.jsonl_only:
        write_jsonl()
        return
    _rng.seed(args.seed)
    settings.update(pair_prob=args.pair_prob, single_prob=args.single_prob,
                    max_pair_decisions=args.max_pair_decisions, max_singles=args.max_singles)
    os.environ.setdefault("POKECHAMP_SAMPLES", "8")
    os.environ.setdefault("POKECHAMP_LAMBDA", "1.0")
    os.environ["LANGFUSE_HOST"] = ""
    os.environ["LANGFUSE_BASE_URL"] = ""
    ShowdownSimEngine.step_many = _wrap_step_many(ShowdownSimEngine.step_many)
    search.minimax = _wrap_minimax(search.minimax)  # before the agent file imports it
    sys.argv = ["arena.run", "--challenger", str(HERE.parent.parent / "agents/pokechamp_nollm/agent.py"),
                "--benchmark", "v1-search", "--engine", "showdown", "--matches", str(args.battles),
                "--timeout", "60", "--battle-timeout", "2400"]
    from arena import run
    try:
        run.main()
    finally:
        print(_count)
        write_jsonl()


if __name__ == "__main__":
    main()
