"""Offline check of the set predictor against the sampler Arceus uses now (#228).

    PYTHONPATH=. python results/opponent-sets/offline.py --decisions <rank-selfplay run dir>

At every decision of both sides in the held-out battles, each opponent Pokémon seen so far is guessed, and the guess is
scored on the parts of its set the view does not show: item, ability, Tera type, unrevealed moves (share of the true
ones guessed) and the whole hidden part at once. The true set is the other side's own first view of its team.

* ``now``: ``ShowdownSimEngine.sample_sets``, what Arceus plays: one random set. The mean of ``--draws`` draws, which
  estimates how often one draw is right.
* ``now_top``: the best guess those same draws support, picked by ``SetPredictor.top``'s rule.
* ``top``: ``SetPredictor.top``.
* ``draw``: one random set from the predictor's belief (its exact expected score).

``top`` minus ``now`` is the gate. ``top`` minus ``now_top`` and ``draw`` minus ``now`` compare like with like: they show
how much of it is better information rather than guessing the likeliest set instead of a random one.
95% intervals resample battles, 2,000 times. The held-out split is #212's, so the rows are the same.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from arena.decision_log import read_decisions, state_from_dict
from pkmn_engine.set_predictor import PriorSet, SetPredictor, to_id

OUT = Path(__file__).parent
METHODS = ("now", "now_top", "top", "draw")
METRICS = ("item", "ability", "tera", "moves", "whole")
GAPS = (("top", "now"), ("top", "now_top"), ("draw", "now"))
SPLIT_SEED, HELDOUT_FRAC = 198, 0.1  # #212's split
ENGINE = None


def seed_of(*parts) -> int:
    return int.from_bytes(hashlib.sha256("/".join(map(str, parts)).encode()).digest()[:4], "big") & 0x7fffffff


def heldout(key: str) -> bool:
    digest = hashlib.blake2b(f"{SPLIT_SEED}/{key}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") < HELDOUT_FRAC * 2 ** 64


def true_mon(species: str, team: list, predictor: SetPredictor):
    """The other side's Pokémon that ``species`` is, by the species id teams are built with."""
    same = [m for m in team if predictor.species_key(m["species"]) == predictor.species_key(species)]
    if not same:
        base = to_id(species.split("-")[0])
        same = [m for m in team if to_id(m["species"].split("-")[0]) == base]
    return same[0] if len(same) == 1 else None


def score(guess: PriorSet, truth: dict, hidden: dict, shown: set) -> list:
    """``guess`` on each metric, None where nothing is hidden. ``moves`` are the guess's unrevealed moves, at most as many
    as there are open slots."""
    parts = [float(getattr(guess, k) == truth[k]) if hidden[k] else None for k in ("item", "ability", "tera")]
    missing = truth["moves"] - shown
    extra = set(sorted(guess.moves - shown)[:4 - len(shown)]) if len(shown) < 4 else set()
    parts.append(len(extra & missing) / len(missing) if missing else None)
    known = [p for p in parts if p is not None]
    return parts + [float(all(p == 1.0 for p in known)) if known else None]


def mean(rows: list, weights=None) -> list:
    return [None if rows[0][k] is None else float(np.average([r[k] for r in rows], weights=weights)) for k in range(len(METRICS))]


def top_of(belief: list) -> PriorSet:
    odds = defaultdict(float)
    parts = lambda s: [("i", s.item), ("a", s.ability), ("t", s.tera), *(("m", m) for m in sorted(s.moves))]
    for s, p in belief:
        for part in parts(s):
            odds[part] += p
    return max(belief, key=lambda b: (sum(odds[x] for x in parts(b[0])), b[1]))[0]


def start() -> None:
    global ENGINE
    from pkmn_engine.showdown_sim import ShowdownSimEngine
    ENGINE = ShowdownSimEngine(seed=1)


def audit(job) -> tuple:
    key, rows, draws = job
    rows.sort(key=lambda r: (r["side"], r["turn"]))  # stable: a turn's decisions stay in order
    first = {}
    for r in rows:
        first.setdefault(r["side"], r)
    out, counts = [], Counter()
    predictor, side = SetPredictor(), None
    for n, r in enumerate(rows):
        if r["side"] != side:
            side = r["side"]
            predictor.reset()
        other = first.get("benchmark" if side == "challenger" else "challenger")
        state = state_from_dict(r["state"])
        predictor.update(state)
        mons = state.opponent_revealed_team
        if other is None or not mons:
            counts["no other side"] += len(mons)
            continue
        ENGINE.rng = random.Random(seed_of(key, side, n))
        sampled = [ENGINE.sample_sets(mons) for _ in range(draws)]
        team = other["state"]["team"]
        for i, mon in enumerate(mons):
            true = true_mon(mon.species, team, predictor)
            if true is None:
                counts["unmatched"] += 1
                continue
            if i == 0:
                lead = other["state"]["active"]
                counts["first revealed is the lead"] += team[lead] is true if isinstance(lead, int) else 0
                counts["first revealed"] += 1
            truth = {"item": to_id(true["item"]), "ability": to_id(true["ability"]), "tera": to_id(true["tera_type"]),
                     "moves": {to_id(m["id"]) for m in true["moves"]}}
            shown = {to_id(m.id) for m in mon.moves}
            hidden = {"item": mon.item == "unknown_item", "ability": not mon.ability, "tera": not mon.tera_type}
            now = [PriorSet(to_id(s[i].item), to_id(s[i].ability), to_id(s[i].tera_type),
                            frozenset(to_id(m.id) for m in s[i].moves) | shown, 0, 0) for s in sampled]
            belief = predictor.belief(mon.species)
            if not belief:
                counts["no prior"] += 1
                continue
            counts["truth has belief 0"] += not any(
                s.item == truth["item"] and s.ability == truth["ability"] and s.tera == truth["tera"] and s.moves == truth["moves"]
                for s, _ in belief)
            scores = {
                "now": mean([score(g, truth, hidden, shown) for g in now]),
                "now_top": score(top_of([(g, 1 / draws) for g in now]), truth, hidden, shown),
                "top": score(predictor.top(mon.species), truth, hidden, shown),
                "draw": mean([score(s, truth, hidden, shown) for s, _ in belief], [p for _, p in belief]),
            }
            out.append((key, r["turn"], min(len(shown), 4), [scores[m] for m in METHODS]))
    return out, counts


def interval(battle: np.ndarray, value: np.ndarray, boot: int = 2000) -> dict:
    ok = ~np.isnan(value)
    if not ok.any():
        return {"n": 0}
    ids, inv = np.unique(battle[ok], return_inverse=True)
    total, size = np.bincount(inv, value[ok]), np.bincount(inv)
    pick = np.random.default_rng(228).integers(0, len(ids), size=(boot, len(ids)))
    low, high = np.percentile(total[pick].sum(1) / size[pick].sum(1), [2.5, 97.5])
    return {"mean": float(value[ok].mean()), "low": float(low), "high": float(high), "n": int(ok.sum()), "battles": len(ids)}


def table(battle: np.ndarray, x: np.ndarray) -> dict:
    out = {m: {k: interval(battle, x[:, a, b]) for b, k in enumerate(METRICS)} for a, m in enumerate(METHODS)}
    for p, q in GAPS:
        a, b = METHODS.index(p), METHODS.index(q)
        out[f"{p} - {q}"] = {k: interval(battle, x[:, a, c] - x[:, b, c]) for c, k in enumerate(METRICS)}
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--decisions", required=True, type=Path)
    p.add_argument("--draws", type=int, default=32)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--battles", type=int)
    p.add_argument("--dev", action="store_true", help="the battles that are not held out, for trying the script")
    p.add_argument("--out", type=Path, default=OUT / "offline.json")
    a = p.parse_args()
    by_battle = defaultdict(list)
    for r in read_decisions(sorted(a.decisions.glob("*.jsonl.gz"))):
        key = f"{r['run']}/{r['battle_id']}"
        if heldout(key) != a.dev:
            by_battle[key].append(r)
    jobs = [(k, by_battle[k], a.draws) for k in sorted(by_battle)[:a.battles]]
    with mp.get_context("spawn").Pool(a.workers, initializer=start) as pool:
        done = pool.map(audit, jobs, chunksize=2)
    rows = [r for out, _ in done for r in out]
    counts = sum((c for _, c in done), Counter())
    battle = np.array([r[0] for r in rows])
    x = np.array([[[np.nan if v is None else v for v in m] for m in r[3]] for r in rows], dtype=float)
    shown = np.array([r[2] for r in rows])
    result = {"battles": len(jobs), "rows": len(rows), "draws": a.draws, "counts": dict(counts), "all": table(battle, x),
              "by revealed moves": {str(k): table(battle[shown == k], x[shown == k]) for k in range(5)}}
    a.out.write_text(json.dumps(result, indent=1))
    print(json.dumps({k: result[k] for k in ("battles", "rows", "counts")}))
    for name, cells in result["all"].items():
        print(f"{name:14}", "  ".join(f"{k} {100 * c['mean']:.1f} [{100 * c['low']:.1f}, {100 * c['high']:.1f}] n={c['n']}"
                                     for k, c in cells.items()))


if __name__ == "__main__":
    main()
