"""Scores the opponent-set sampler against the true sets in self-play logs (#198, opponent-set prediction, step 1).

    python -m agents.setpred.audit --decisions data/rank-selfplay --out results/setpred-audit \\
        [--battles N] [--every K] [--samples 8] [--workers W]

For a held-out battle (``rank_data.is_heldout``), each side's decision (every ``--every``-th) shows the opponent Pokemon
revealed so far. The other side's first row of the same battle holds its full team, so the opponent's true set is known.
For each revealed opponent Pokemon, three samplers are scored on the parts of its set the view does not already show:

* ``current``: ``ShowdownSimEngine.sample_sets``, ``--samples`` draws with fresh seeds (seeded from the decision).
* ``headroom``: the same draw restricted to the roles of the species that can have the true set (``sample_sets_in_role``).
* ``prior``: the most common item, ability and Tera type of the species, and its most common moves not already
  revealed, over unconditioned draws (``species_priors``).
* ``filtered`` (with ``--filters``): the ``current`` draw with the battle's evidence as extra constraints
  (``pkmn_engine/set_beliefs.py``: items ruled out by what happened, and hits the set has to explain). ``current`` then
  runs without the evidence, so the two are paired draws on the same rows.

Per Pokemon and decision, a draw is scored on item, ability and Tera type (1 if it equals the truth, when the view
does not reveal it), recall and precision of the unrevealed moves against the true moves the view does not list, and
whether every unknown part is right (``exact``). Draws are averaged within a Pokemon and decision; the rows are then
averaged, with 95% percentile intervals from resampling battles (``select_lambda.boot_stat``).

Speed evidence (``mon.speed_obs``) is not in the decision log, so none of the samplers use it here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import platform
import random
import re
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from agents.tinypolicy.rank_data import is_heldout
from agents.tinypolicy.value_data import run_dirs
from arena.decision_log import read_decisions, state_from_dict
from pkmn_engine.set_beliefs import SetBeliefs, clear_evidence
from pkmn_engine.showdown_sim import SampledSet
from pkmn_engine.state import PokemonState

SAMPLERS = ("current", "headroom", "prior", "filtered")
METRICS = ("item", "ability", "tera", "recall", "precision", "exact")
TURN_BUCKETS = ((1, 3), (4, 7), (8, 12), (13, 10 ** 6))
PRIOR_DRAWS = 400
SEED = 198


def norm(name: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def bucket_name(turn: int) -> str:
    for lo, hi in TURN_BUCKETS:
        if lo <= turn <= hi:
            return f"{lo}-{hi}" if hi < 10 ** 6 else f"{lo}+"
    return "other"


def seed_of(*parts: Any) -> int:
    h = hashlib.sha256("/".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(h[:4], "big") & 0x7fffffff


def true_set(mon: Mapping[str, Any]) -> Dict[str, Any]:
    """A Pokemon of a side's own view (as a dict from the log): its set as ids."""
    return {"item": norm(mon.get("item")), "ability": norm(mon.get("ability")), "tera": norm(mon.get("tera_type")),
            "moves": [norm(m["id"]) for m in mon.get("moves", ())]}


def match_truth(species: str, team: Sequence[Mapping[str, Any]]) -> Tuple[Optional[Mapping[str, Any]], str]:
    """The Pokemon of the other side's full team that ``species`` (as the view names it) is. By species id; else by the
    base species (the part before the first ``-``) when exactly one Pokemon has it. Returns (mon or None, how)."""
    sid = norm(species)
    exact = [m for m in team if norm(m["species"]) == sid]
    if len(exact) == 1:
        return exact[0], "exact"
    base = norm(species.split("-")[0])
    alike = [m for m in team if norm(m["species"].split("-")[0]) == base]
    if not alike:  # formes the view writes without a dash (palafinhero, ogerponcornerstonetera): one id starts the other
        alike = [m for m in team if len(sid) >= 4 and (norm(m["species"]).startswith(sid) or sid.startswith(norm(m["species"])))]
    if len(alike) == 1:
        return alike[0], "base"
    return None, "none" if not alike else "ambiguous"


def score_draw(known: Mapping[str, bool], revealed: Sequence[str], truth: Mapping[str, Any], item: str, ability: str,
               tera: str, moves: Sequence[str]) -> Dict[str, Optional[float]]:
    """One draw against the truth on what the view does not show. ``known`` says which of item, ability, tera the view
    shows; ``revealed`` are the view's move ids; ``moves`` the draw's moves the view does not list.
    Moves: recall = share of the true unrevealed moves in the draw; precision = share of the draw's moves that are true
    (None when the draw has none); exact needs every unknown part right, with the moves as a set."""
    out: Dict[str, Optional[float]] = {k: None for k in METRICS}
    parts: List[bool] = []
    for name, got, want in (("item", item, truth["item"]), ("ability", ability, truth["ability"]), ("tera", tera, truth["tera"])):
        if not known[name]:
            out[name] = float(got == want)
            parts.append(got == want)
    missing = [m for m in truth["moves"] if m not in revealed]
    if missing:
        hit = len(set(moves) & set(missing))
        out["recall"] = hit / len(missing)
        if moves:
            out["precision"] = len(set(moves) & set(missing)) / len(set(moves))
        parts.append(set(moves) == set(missing))
    out["exact"] = float(all(parts)) if parts else None
    return out


def mean_of(draws: Sequence[Dict[str, Optional[float]]]) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {}
    for k in METRICS:
        vals: List[float] = [v for v in (d[k] for d in draws) if v is not None]
        out[k] = float(np.mean(vals)) if vals else None
    return out


def prior_draw(prior: Mapping[str, Any], revealed: Sequence[str], n_moves: int) -> Tuple[str, str, str, List[str]]:
    """The species prior as a draw: its modal item, ability, Tera type, and its most common moves that are not revealed."""
    rest = [m for m in prior["moves"] if m not in revealed][:n_moves]
    return prior["item"], prior["ability"], prior["teraType"], rest


def choose_rows(rows: Sequence[Mapping[str, Any]], every: int) -> List[Mapping[str, Any]]:
    """Every ``every``-th decision of each side, in turn order."""
    out: List[Mapping[str, Any]] = []
    for side in ("challenger", "benchmark"):
        mine = sorted((r for r in rows if r["side"] == side), key=lambda r: (r["turn"], r.get("index", 0)))
        out.extend(mine[::every])
    return out


def known_flags(mon: PokemonState) -> Dict[str, bool]:
    return {"item": mon.item != "unknown_item" and not mon.item_sampled,
            "ability": bool(mon.ability) and not mon.ability_sampled,
            "tera": bool(mon.tera_type) and not mon.tera_sampled}


_engine: Any = None
_priors: Dict[str, Optional[Dict[str, Any]]] = {}


def _init_worker() -> None:
    global _engine
    from pkmn_engine.showdown_sim import ShowdownSimEngine
    _engine = ShowdownSimEngine(seed=SEED, workers=1)


def species_prior(species: str) -> Optional[Dict[str, Any]]:
    if species not in _priors:
        _engine.rng = random.Random(seed_of("prior", species))
        _priors[species] = _engine.species_priors([species], PRIOR_DRAWS)[0]
    return _priors[species]


def audit_battle(args: Tuple[str, List[Dict[str, Any]], int, int, bool, Optional[str]]) -> Dict[str, Any]:
    """One battle: the unit rows (one per decision and revealed opponent Pokemon), mismatch counts and sampler counters."""
    key, rows, every, samples, filters, only = args
    engine = _engine
    engine.sampler_stats(reset=True)
    first: Dict[str, Dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: (r["turn"], r.get("index", 0))):
        first.setdefault(r["side"], r)
    mism: Counter[str] = Counter()
    examples: Counter[str] = Counter()
    units: List[Dict[str, Any]] = []
    states: Dict[int, Any] = {}
    beliefs: Counter[str] = Counter()
    if filters:  # a side's decisions in order, each read against the one before (every row, whatever ``every`` is)
        for side in ("challenger", "benchmark"):
            tracker = SetBeliefs(only=None if only is None else set(only.split(",")))
            for r in sorted((r for r in rows if r["side"] == side), key=lambda r: (r["turn"], r.get("index", 0))):
                st = state_from_dict(r["state"])
                tracker.update(st)
                states[id(r)] = st
            beliefs.update({f"fired_{k}": v for k, v in tracker.fired.items()})
            beliefs.update({f"seen_{k}": v for k, v in tracker.seen.items()})
    for row in choose_rows(rows, every):
        other = first.get("benchmark" if row["side"] == "challenger" else "challenger")
        state = states.get(id(row)) or state_from_dict(row["state"])
        turn = int(row["turn"])
        picked: List[Tuple[PokemonState, Dict[str, Any], str]] = []
        for mon in state.opponent_revealed_team:
            mism["units"] += 1
            if other is None:
                mism["no_other_side_rows"] += 1
                continue
            truth_mon, how = match_truth(mon.species, other["state"]["team"])
            mism[f"match_{how}"] += 1
            if truth_mon is None:
                examples[f"{mon.species}:{how}"] += 1
                continue
            if how == "base":
                examples[f"{mon.species}->{truth_mon['species']}"] += 1
            picked.append((mon, true_set(truth_mon), how))
        if not picked:
            continue
        evidence = [len(m.item_rules) + len(m.damage_obs) for m, _, _ in picked]
        mons = [clear_evidence(m) if filters else m for m, _, _ in picked]
        truths = [t for _, t, _ in picked]
        engine.rng = random.Random(seed_of(key, turn, row["side"], row.get("index", 0), "current"))
        cur = [engine.sample_sets(mons) for _ in range(samples)]
        if filters:
            engine.rng = random.Random(seed_of(key, turn, row["side"], row.get("index", 0), "current"))
            filt = [engine.sample_sets([m for m, _, _ in picked], kind="filtered") for _ in range(samples)]
        engine.rng = random.Random(seed_of(key, turn, row["side"], row.get("index", 0), "headroom"))
        head: List[Tuple[List[Optional[SampledSet]], List[int]]] = [
            engine.sample_sets_in_role(mons, [{"moves": t["moves"], "ability": t["ability"], "teraType": t["tera"]}
                                              for t in truths]) for _ in range(samples)]
        for i, (mon, truth, how) in enumerate(picked):
            known = known_flags(mon)
            revealed = [norm(m.id) for m in mon.moves]
            if known["ability"] and norm(mon.ability) != truth["ability"]:
                mism["known_ability_differs_from_start"] += 1
            if known["tera"] and norm(mon.tera_type) != truth["tera"]:
                mism["known_tera_differs_from_truth"] += 1
            if known["item"] and mon.item is not None and norm(mon.item) != truth["item"]:
                mism["known_item_differs_from_start"] += 1
            mism["item_none"] += mon.item is None
            mism["revealed_move_not_in_true_set"] += sum(m not in truth["moves"] for m in revealed)
            unit: Dict[str, Any] = {"battle": key, "side": row["side"], "turn": turn, "nrev": len(revealed),
                                    "bucket": bucket_name(turn), "species": mon.species, "match": how,
                                    "known_item": known["item"], "item_none": mon.item is None}
            unit["current"] = mean_of([score_draw(known, revealed, truth, norm(d[i].item), norm(d[i].ability),
                                                  norm(d[i].tera_type), [norm(m.id) for m in d[i].moves]) for d in cur])
            if filters:
                unit["filtered"] = mean_of([score_draw(known, revealed, truth, norm(d[i].item), norm(d[i].ability),
                                                       norm(d[i].tera_type), [norm(m.id) for m in d[i].moves]) for d in filt])
                unit["evidence"] = evidence[i]
            fits = head[0][1][i]
            unit["fits"] = fits
            if fits:
                unit["headroom"] = mean_of([score_draw(known, revealed, truth, norm(d.item), norm(d.ability),
                                                       norm(d.tera_type), [norm(m.id) for m in d.moves])
                                            for d in (s[i] for s, _ in head) if d is not None])
            else:
                unit["headroom"] = {k: None for k in METRICS}
            prior = species_prior(mon.species)
            if prior is None:
                unit["prior"] = {k: None for k in METRICS}
            else:
                item, ability, tera, moves = prior_draw(prior, revealed, 4 - len(revealed))
                unit["prior"] = score_draw(known, revealed, truth, item, ability, tera, moves)
            units.append(unit)
    return {"units": units, "mismatch": dict(mism), "examples": dict(examples), "stats": engine.sampler_stats(reset=True),
            "beliefs": dict(beliefs)}


def battles(decisions: Path, limit: Optional[int]) -> Iterator[Tuple[str, List[Dict[str, Any]]]]:
    """Held-out battles with their rows, one at a time (a battle sits whole in one shard)."""
    n = 0
    for d in run_dirs(str(decisions)):
        for shard in sorted(d.glob("*.jsonl.gz")):
            current: Dict[str, List[Dict[str, Any]]] = {}
            for row in read_decisions([shard]):
                key = f"{row['run']}/{row['battle_id']}"
                if is_heldout(key):
                    current.setdefault(key, []).append(row)
            for key in sorted(current):
                if limit is not None and n >= limit:
                    return
                n += 1
                yield key, current[key]


def column(units: Sequence[Mapping[str, Any]], sampler: str, metric: str) -> np.ndarray:
    return np.array([np.nan if u[sampler][metric] is None else u[sampler][metric] for u in units], dtype=float)


def summarize(units: Sequence[Mapping[str, Any]], boot: int = 2000) -> Dict[str, Any]:
    from agents.arceus_rank.select_lambda import boot_stat
    ids = {k: i for i, k in enumerate(sorted({u["battle"] for u in units}))}
    battle = np.array([ids[u["battle"]] for u in units])
    nrev = np.array([u["nrev"] for u in units])
    bucket = np.array([u["bucket"] for u in units])

    samplers = [s for s in SAMPLERS if s in units[0]]
    evidence = np.array([u.get("evidence", 0) for u in units])

    def table(mask: np.ndarray) -> Dict[str, Any]:
        out: Dict[str, Any] = {"units": int(mask.sum())}
        for s in samplers:
            out[s] = {m: boot_stat(battle[mask], column(units, s, m)[mask], boot=boot) for m in METRICS}
        for other in ("headroom", "prior"):
            out[f"current_minus_{other}"] = {
                m: boot_stat(battle[mask], (column(units, "current", m) - column(units, other, m))[mask], boot=boot)
                for m in METRICS}
        if "filtered" in samplers:
            out["filtered_minus_current"] = {
                m: boot_stat(battle[mask], (column(units, "filtered", m) - column(units, "current", m))[mask], boot=boot)
                for m in METRICS}
        return out

    result: Dict[str, Any] = {"all": table(np.ones(len(units), dtype=bool))}
    if "filtered" in samplers:
        result["with_evidence"] = table(evidence > 0)
    result["by_revealed_moves"] = {str(k): table(nrev == k) for k in range(5) if (nrev == k).any()}
    result["by_turn"] = {b: table(bucket == b) for b in sorted(set(bucket), key=lambda b: int(b.split("-")[0].rstrip("+")))}
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="Audit the opponent-set sampler against true sets (#198).")
    p.add_argument("--decisions", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--battles", type=int, default=None, help="Only the first N held-out battles.")
    p.add_argument("--every", type=int, default=1)
    p.add_argument("--samples", type=int, default=8)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--boot", type=int, default=2000)
    p.add_argument("--only", default=None, help="With --filters: only these evidence kinds, comma-separated (damage, boots, assault_vest, choice, leftovers, black_sludge, life_orb).")
    p.add_argument("--filters", action="store_true", help="Also score the sampler with the battle's evidence (set_beliefs.py).")
    a = p.parse_args()
    t0 = time.time()
    units: List[Dict[str, Any]] = []
    mismatch: Counter[str] = Counter()
    examples: Counter[str] = Counter()
    stats: Dict[str, Counter[str]] = {}
    beliefs: Counter[str] = Counter()
    n_battles = 0
    with ProcessPoolExecutor(a.workers, mp_context=mp.get_context("spawn"), initializer=_init_worker) as pool:
        pending: deque[Any] = deque()

        def take() -> None:
            nonlocal n_battles
            res = pending.popleft().result()
            n_battles += 1
            units.extend(res["units"])
            mismatch.update(res["mismatch"])
            examples.update(res["examples"])
            beliefs.update(res["beliefs"])
            for kind, counts in res["stats"].items():
                stats.setdefault(kind, Counter()).update(counts)

        for key, rows in battles(a.decisions, a.battles):
            pending.append(pool.submit(audit_battle, (key, rows, a.every, a.samples, a.filters, a.only)))
            while len(pending) >= 2 * a.workers:
                take()
        while pending:
            take()
    seconds = time.time() - t0
    a.out.mkdir(parents=True, exist_ok=True)
    summary = {
        "command": {"decisions": str(a.decisions), "battles": a.battles, "every": a.every, "samples": a.samples,
                    "workers": a.workers, "boot": a.boot, "seed": SEED, "filters": a.filters, "only": a.only, "prior_draws": PRIOR_DRAWS},
        "machine": f"{platform.platform()} {platform.machine()}", "seconds": round(seconds, 1),
        "battles": n_battles, "unit_rows": len(units),
        "mismatch": dict(mismatch), "mismatch_examples": dict(examples.most_common(40)),
        "headroom_no_fitting_role": sum(1 for u in units if not u["fits"]),
        "headroom_no_fitting_role_species": dict(Counter(u["species"] for u in units if not u["fits"]).most_common(15)),
        "item_none_in_view": sum(1 for u in units if u["item_none"]),
        "sampler_stats": {k: dict(v) for k, v in stats.items()},
        "belief_counts": dict(beliefs),
        "units_with_evidence": sum(1 for u in units if u.get("evidence")),
        "metrics": summarize(units, a.boot) if units else {},
    }
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
    print(f"{n_battles} battles, {len(units)} rows, {seconds:.0f}s -> {a.out / 'summary.json'}")


if __name__ == "__main__":
    main()
