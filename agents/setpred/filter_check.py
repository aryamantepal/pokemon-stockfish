"""Checks the evidence filters against the true sets (#198): how often does a rule or a hit rule out the truth?

    python -m agents.setpred.filter_check --decisions data/rank-selfplay --out results/setpred-filters [--battles N]

For each held-out battle, ``SetBeliefs`` (pkmn_engine/set_beliefs.py) reads each side's decisions in order. At the end of
a battle, every opposing Pokemon's evidence is checked against its true set (the other side's first row): an item rule
that lists its true item (without a switching-off ability), and each damage observation that its true item and ability
cannot explain, count as wrong. A sound filter has none. Writes ``filter_check.json``.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from agents.setpred.audit import battles, match_truth, true_set
from arena.decision_log import state_from_dict
from pkmn_engine.set_beliefs import SetBeliefs
from pkmn_engine.showdown_sim import ShowdownSimEngine


def check_battle(engine: ShowdownSimEngine, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Counter[str] = Counter()
    wrong: List[Dict[str, Any]] = []
    first: Dict[str, Dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: (r["turn"], r.get("index", 0))):
        first.setdefault(r["side"], r)
    for side, other_side in (("challenger", "benchmark"), ("benchmark", "challenger")):
        mine = sorted((r for r in rows if r["side"] == side), key=lambda r: (r["turn"], r.get("index", 0)))
        other = first.get(other_side)
        if not mine or other is None:
            continue
        tracker = SetBeliefs()
        last = None
        for r in mine:
            last = state_from_dict(r["state"])
            tracker.update(last)
        assert last is not None
        for mon in last.opponent_revealed_team:
            truth_mon, _ = match_truth(mon.species, other["state"]["team"])
            if truth_mon is None:
                continue
            t = true_set(truth_mon)
            cand = {"item": t["item"], "ability": t["ability"], "teraType": t["tera"]}
            for rule in mon.item_rules:
                out[f"rule_{rule.rule}"] += 1
                if t["item"] in rule.items and t["ability"] not in rule.unless:
                    out[f"rule_{rule.rule}_wrong"] += 1
                    wrong.append({"battle": mine[0]["battle_id"], "species": mon.species, "rule": rule.rule, "truth": t["item"]})
            for o in mon.damage_obs:
                d = o.to_json()
                out["damage"] += 1
                if not engine.damage_fits(o, [cand])[0]:
                    out["damage_wrong"] += 1
                    lo, hi, maxhp = engine.damage_range(o, cand)
                    wrong.append({"battle": mine[0]["battle_id"], "species": mon.species, "rule": "damage", "move": d["move"],
                                  "role": d["role"], "drop_hp": round(d["drop"] * maxhp, 1), "range": [lo, hi], "maxhp": maxhp,
                                  "truth": [t["item"], t["ability"]], "yAttacked": d["yAttacked"], "key": d["key"]})
    return {"counts": dict(out), "wrong": wrong}


def main() -> None:
    p = argparse.ArgumentParser(description="Check the evidence filters against true sets (#198).")
    p.add_argument("--decisions", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--battles", type=int, default=None)
    a = p.parse_args()
    engine = ShowdownSimEngine(seed=198, workers=1)
    total: Counter[str] = Counter()
    wrong: List[Dict[str, Any]] = []
    n = 0
    for _, rows in battles(a.decisions, a.battles):
        res = check_battle(engine, rows)
        total.update(res["counts"])
        wrong.extend(res["wrong"])
        n += 1
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "filter_check.json").write_text(json.dumps({"battles": n, "counts": dict(total), "wrong": wrong[:300]}, indent=1, sort_keys=True))
    print(n, "battles", dict(total))


if __name__ == "__main__":
    main()
