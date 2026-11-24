"""Steps 2 and 3: SearchBot's heuristic score and a playout win rate for each recorded position.

Heuristic: ``SearchBot.evaluate_state(state, opp_state)``, the scorer ``search.heuristic_roles`` uses. It is not a
probability (about -3 to 3), so only its ranking is compared.

Ground truth: K playouts from the position on ``ShowdownSimEngine``, a fresh seed per playout. Both sides are played by
``HeuristicBot`` (Alakazam), at most MAX_TURNS turns. Our win fraction counts a draw as half. A playout ends
unresolved when it hits the turn cap or when a side's listed Pokémon are all fainted but the step reports no winner
(the side has Pokémon we haven't seen). Unresolved playouts are counted and left out of the win fraction.
This estimate is biased toward the heuristic: heuristic bots play out both sides.

Most positions list only the opponent Pokémon revealed so far, so many strict playouts end "unseen". A second
set of playouts ("filled") first gives the opponent's unrevealed bench stand-ins: healed copies of Pokémon from
other recorded battles, with their sampled sets. Both sets are written: ``truth`` is strict, ``truth_filled`` is
the filled one, and neither is the real bench.

    python results/pokechamp-leaf-diagnostic-2026-11-20/heuristic_and_truth.py --playouts 40 --workers 4
"""

from __future__ import annotations

import argparse
import copy
import json
import multiprocessing as mp
import random

from common import GROUND_TRUTH, HEURISTIC, load_positions

from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from pkmn_engine.showdown_sim import ShowdownSimEngine

MAX_TURNS = 40


def playout(engine, bot, s1, s2) -> str:
    """One playout to the end: ``p1`` (us), ``p2``, ``draw``, or ``cap`` / ``unseen`` when unresolved."""
    for _ in range(MAX_TURNS):
        if not any(not m.is_fainted for m in s1.team) or not any(not m.is_fainted for m in s2.team):
            return "unseen"  # a side's listed team is gone; the engine reports no winner
        result = engine.step(s1, s2, bot.choose_action(s1), bot.choose_action(s2))
        if result.winner:
            return result.winner
        s1, s2 = result.state1, result.state2
    return "cap"


def fill_bench(s1, s2, pool, rng):
    """Copies of ``s1``, ``s2`` where the opponent's unrevealed Pokémon are stand-ins from ``pool``
    (``(battle, mon)`` pairs; mons from this battle are skipped). Returns them and how many were added."""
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
    s1.opponent_team_size = None  # every opponent Pokémon is listed now
    return s1, s2, len(fillers)


def tally(ends, prefix, truth_key):
    counts = {k: ends.count(k) for k in ("p1", "p2", "draw", "cap", "unseen")}
    resolved = counts["p1"] + counts["p2"] + counts["draw"]
    truth = (counts["p1"] + 0.5 * counts["draw"]) / resolved if resolved else None
    return {prefix + k: v for k, v in counts.items()} | {prefix + "resolved": resolved, truth_key: truth}


def work(job):
    index, record, playouts, pool = job
    engine = ShowdownSimEngine(seed=index)
    try:
        bot = HeuristicBot()
        s1, s2 = record["state"], record["opp_state"]
        heuristic = SearchBot(engine=engine).evaluate_state(s1, s2)
        strict = [playout(engine, bot, s1, s2) for _ in range(playouts)]
        # a fresh stand-in bench per playout, so the result doesn't hang on one draw
        filled, added = [], 0
        for k in range(playouts):
            f1, f2, added = fill_bench(s1, s2, pool, random.Random(index * 1000 + k))
            filled.append(playout(engine, bot, f1, f2))
    finally:
        engine.close()
    return {"id": f"p{index:04d}", "heuristic": heuristic, "playouts": playouts, "unrevealed": added,
            **tally(strict, "", "truth"), **tally(filled, "f_", "truth_filled")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--playouts", type=int, default=40)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    records = load_positions()
    pool = list({(r["battle"], m.species): (r["battle"], m) for r in records for m in r["opp_state"].team}.values())
    jobs = [(i, r, args.playouts, pool) for i, r in enumerate(records)]
    rows = []
    with mp.Pool(args.workers) as pool:
        for n, row in enumerate(pool.imap(work, jobs, chunksize=1), 1):
            rows.append(row)
            if n % 20 == 0:
                print(f"{n}/{len(jobs)}", flush=True)
    with open(GROUND_TRUTH, "w") as f:
        for row in rows:
            f.write(json.dumps({k: v for k, v in row.items() if k != "heuristic"}) + "\n")
    with open(HEURISTIC, "w") as f:
        for row in rows:
            f.write(json.dumps({"id": row["id"], "heuristic": row["heuristic"]}) + "\n")
    for prefix in ("", "f_"):
        totals = {k: sum(r[prefix + k] for r in rows) for k in ("p1", "p2", "draw", "cap", "unseen")}
        print("filled" if prefix else "strict", "playouts:", args.playouts * len(rows), totals)


if __name__ == "__main__":
    main()
