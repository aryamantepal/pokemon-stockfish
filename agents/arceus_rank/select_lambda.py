"""Scores value net v1's rank nets with bootstrap intervals over battles, and picks ArceusRank's lambda (#198).

    python -m agents.arceus_rank.select_lambda --dataset data/rank-v1/dataset.npz \\
        --checkpoints checkpoints/rank-v1/listwise checkpoints/rank-v1/pairwise --out results/rank-v1

For each checkpoint, on the validation and held-out battles (``rank_net.split_rows``): top-1 agreement with the best
root value, the share of sibling pairs (at least ``margin`` apart) in the search's order, and agreement with the move
Arceus played, each next to chance, with 95% percentile intervals from resampling battles (``--boot`` resamples).

Lambda. ArceusRank deepens the 2 candidates with the best ``root value + lambda * (centred net score)``. The logs hold a
deeper value only for the 2 candidates Arceus kept, so the one check a lambda can be scored on is: for the decisions
whose two kept candidates have different deeper values, does ``root + lambda * score`` order those two the way the
deeper search did (a tie counts half)? At lambda 0 that is how often the root order already agrees. The checkpoint is
the one with the better validation pair accuracy; lambda is the grid value with the best validation agreement (the
smallest on a tie). The held-out battles are scored once, after both are picked. Writes ``lambda.json`` in ``--out``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import torch

from agents.arceus_rank.agent import load_rank_net
from agents.tinypolicy.rank_data import RankDataset
from agents.tinypolicy.rank_net import CLIP, MARGIN, pair_terms, sibling_mask, split_rows

GRID = (0.0, 0.01, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0)
BOOT = 2000
SEED = 198


def net_scores(ckpt: Path, ds: RankDataset, batch: int = 4096) -> np.ndarray:
    net, _ = load_rank_net(ckpt / "rank_net.pt" if ckpt.is_dir() else ckpt)
    x = torch.from_numpy(ds.x)
    with torch.inference_mode():
        return torch.cat([net(x[i:i + batch].float()) for i in range(0, len(x), batch)]).numpy()


def per_row(scores: np.ndarray, ds: RankDataset, margin: float = MARGIN, clip: float = CLIP) -> Dict[str, np.ndarray]:
    """Per decision: top-1 hit, its chance, pairs in order and pairs counted, played-move hit (NaN if none)."""
    s, v = torch.from_numpy(scores), torch.from_numpy(ds.values)
    mask = sibling_mask(v, s)
    pick = s.masked_fill(~mask, -np.inf).argmax(dim=1)
    best = v.nan_to_num(-np.inf).masked_fill(~mask, -np.inf).argmax(dim=1)
    k = mask.sum(dim=1).clamp(min=1).float()
    diff, pairs = pair_terms(v, mask, clip, margin)
    sm = s.masked_fill(~mask, 0.0)
    right = ((sm.unsqueeze(2) - sm.unsqueeze(1)) * diff > 0) & pairs
    chosen = torch.from_numpy(ds.chosen.astype(np.int64))
    played = (pick == chosen).float().masked_fill(chosen < 0, float("nan"))
    played_chance = (1.0 / k).masked_fill(chosen < 0, float("nan"))
    return {"top1": (pick == best).float().numpy(), "top1_chance": (1.0 / k).numpy(),
            "pair_right": right.sum(dim=(1, 2)).float().numpy(), "pairs": pairs.sum(dim=(1, 2)).float().numpy(),
            "played": played.numpy(), "played_chance": played_chance.numpy()}


def centred(scores: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Net scores less their mean over each decision's siblings; 0 off the siblings."""
    sib = ~np.isnan(values)
    s = np.where(sib, scores, 0.0)
    mean = s.sum(axis=1, keepdims=True) / np.maximum(sib.sum(axis=1, keepdims=True), 1)
    return np.where(sib, scores - mean, 0.0)


def deep_agreement(values: np.ndarray, deep: np.ndarray, score: np.ndarray, lam: float) -> np.ndarray:
    """Per decision with two kept candidates of different deeper value: 1 if ``root + lam * score`` orders them as the
    deeper values do, 0.5 on a tie, 0 if not; NaN for the other decisions."""
    out = np.full(len(values), np.nan)
    for r in range(len(values)):
        kept = np.flatnonzero(~np.isnan(deep[r]))
        if len(kept) != 2 or deep[r, kept[0]] == deep[r, kept[1]]:
            continue
        i, j = kept
        comb = values[r, [i, j]] + lam * score[r, [i, j]]
        d = np.sign(deep[r, i] - deep[r, j]) * np.sign(comb[0] - comb[1])
        out[r] = 0.5 if d == 0 else float(d > 0)
    return out


def top2_changes(values: np.ndarray, score: np.ndarray, lam: float) -> np.ndarray:
    """Per decision: whether the 2 candidates deepened at ``lam`` differ from Arceus's 2 (stable order on ties)."""
    out = np.zeros(len(values), dtype=bool)
    for r in range(len(values)):
        sib = np.flatnonzero(~np.isnan(values[r]))
        if len(sib) <= 2:
            continue
        plain = sorted(sib, key=lambda i: -values[r, i])[:2]
        new = sorted(sib, key=lambda i: -(values[r, i] + lam * score[r, i]))[:2]
        out[r] = set(plain) != set(new)
    return out


def boot_stat(battle: np.ndarray, num: np.ndarray, den: Optional[np.ndarray] = None, boot: int = BOOT,
              seed: int = SEED) -> Dict[str, float]:
    """Ratio of sums (mean when ``den`` is None) over rows, with a 95% percentile interval from resampling battles.
    NaN rows are left out."""
    den = np.ones_like(num) if den is None else den
    ok = ~np.isnan(num) & ~np.isnan(den)
    battle, num, den = battle[ok], num[ok], den[ok]
    if len(num) == 0 or den.sum() == 0:
        return {"value": float("nan"), "lo": float("nan"), "hi": float("nan"), "rows": 0, "battles": 0}
    ids, inv = np.unique(battle, return_inverse=True)
    bn, bd = np.bincount(inv, num, len(ids)), np.bincount(inv, den, len(ids))
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(ids), size=(boot, len(ids)))
    stats = bn[draws].sum(axis=1) / np.maximum(bd[draws].sum(axis=1), 1e-12)
    lo, hi = np.percentile(stats, [2.5, 97.5])
    return {"value": round(float(bn.sum() / bd.sum()), 4), "lo": round(float(lo), 4), "hi": round(float(hi), 4),
            "rows": int(len(num)), "battles": int(len(ids))}


def metrics(rows: Dict[str, np.ndarray], battle: np.ndarray, idx: np.ndarray, boot: int) -> Dict[str, Any]:
    b = battle[idx]
    out: Dict[str, Any] = {name: boot_stat(b, rows[name][idx], boot=boot) for name in ("top1", "top1_chance", "played", "played_chance")}
    out["pair_accuracy"] = boot_stat(b, rows["pair_right"][idx], rows["pairs"][idx], boot=boot)
    out["pair_chance"] = 0.5
    # The paired gap to chance, resampled together: per row, hit minus chance.
    out["top1_minus_chance"] = boot_stat(b, rows["top1"][idx] - rows["top1_chance"][idx], boot=boot)
    out["played_minus_chance"] = boot_stat(b, rows["played"][idx] - rows["played_chance"][idx], boot=boot)
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Bootstrap the rank nets' scores and pick ArceusRank's lambda (#198).")
    p.add_argument("--dataset", required=True)
    p.add_argument("--checkpoints", nargs="+", required=True, help="rank_net --out directories.")
    p.add_argument("--out", required=True)
    p.add_argument("--boot", type=int, default=BOOT)
    args = p.parse_args(argv)
    ds = RankDataset.load(args.dataset)
    fit, val, held = split_rows(ds)
    battle = ds.battle_idx
    report: Dict[str, Any] = {"dataset": args.dataset, "rows": {"fit": len(fit), "validation": len(val),
                                                                "heldout": len(held)},
                              "battles": {"validation": int(len(np.unique(battle[val]))),
                                          "heldout": int(len(np.unique(battle[held])))},
                              "boot": args.boot, "checkpoints": {}}
    scores: Dict[str, np.ndarray] = {}
    for c in args.checkpoints:
        scores[c] = net_scores(Path(c), ds)
        rows = per_row(scores[c], ds)
        report["checkpoints"][c] = {"validation": metrics(rows, battle, val, args.boot),
                                    "heldout": metrics(rows, battle, held, args.boot)}
    pick = max(args.checkpoints, key=lambda c: report["checkpoints"][c]["validation"]["pair_accuracy"]["value"])
    score = centred(scores[pick], ds.values)
    grid: List[Dict[str, Any]] = []
    for lam in GRID:
        agree = deep_agreement(ds.values[val], ds.deep[val], score[val], lam)
        grid.append({"lambda": lam, "validation_deep_agreement": boot_stat(battle[val], agree, boot=args.boot),
                     "validation_top2_changed": round(float(top2_changes(ds.values[val], score[val], lam).mean()), 4)})
    best = max(grid, key=lambda g: (g["validation_deep_agreement"]["value"], -g["lambda"]))
    lam = best["lambda"]
    held_agree = deep_agreement(ds.values[held], ds.deep[held], score[held], lam)
    held_zero = deep_agreement(ds.values[held], ds.deep[held], score[held], 0.0)
    report["lambda"] = {
        "checkpoint": pick, "grid": grid, "chosen": lam,
        "heldout_deep_agreement": boot_stat(battle[held], held_agree, boot=args.boot),
        "heldout_deep_agreement_lambda0": boot_stat(battle[held], held_zero, boot=args.boot),
        "heldout_gain_over_lambda0": boot_stat(battle[held], held_agree - held_zero, boot=args.boot),
        "heldout_top2_changed": round(float(top2_changes(ds.values[held], score[held], lam).mean()), 4),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "lambda.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"checkpoint": pick, "lambda": lam,
                      **{k: report["lambda"][k] for k in ("heldout_deep_agreement", "heldout_gain_over_lambda0")}},
                     indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
