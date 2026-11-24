"""Step 6: compare scorers on the recorded positions. Works on the free data now and on ``scores-*.jsonl`` later.

Scorers: ``heuristic`` (SearchBot's ``evaluate_state``, from heuristic.jsonl) and one per ``scores-<model>.jsonl``
written by ``score_models.py``. A position's model score is the mean of its repeats (singles) or its one call (pair
sims). A reply with no number counts as 0.5, as in the search, and is counted in "parse failures".

Writes ``analysis.md`` and ``analysis_scatter.png`` and prints the markdown.

    python results/pokechamp-leaf-diagnostic-2026-11-20/analyze.py
"""

from __future__ import annotations

import collections
import glob
import statistics
import sys
from typing import Optional, Sequence

import numpy as np

from common import GROUND_TRUTH, HEURISTIC, HERE, POSITIONS_JSONL, read_jsonl


def _ranks(values: Sequence[float]) -> np.ndarray:
    """Ranks starting at 1, ties given their average."""
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=float)
    ranks[order] = np.arange(1, len(values) + 1)
    arr = np.asarray(values)
    for v in np.unique(arr):
        mask = arr == v
        if mask.sum() > 1:
            ranks[mask] = ranks[mask].mean()
    return ranks


def spearman(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    """Rank correlation; None when either side is constant or there are fewer than 3 pairs."""
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def fmt(x: Optional[float], digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def load() -> tuple[list[dict], dict[str, dict], dict[str, dict[str, float]], dict[str, dict]]:
    positions = read_jsonl(POSITIONS_JSONL)
    truth = {r["id"]: r for r in read_jsonl(GROUND_TRUTH)}
    scorers: dict[str, dict] = {}
    heuristic = {r["id"]: r["heuristic"] for r in read_jsonl(HEURISTIC)}
    scorers["heuristic"] = {"scores": heuristic, "rows": None}
    for path in sorted(glob.glob(str(HERE / "scores-*.jsonl"))):
        rows = read_jsonl(path)
        model = rows[0]["model"] if rows else path
        by_id = collections.defaultdict(list)
        for r in rows:
            if r["score"] is not None:
                by_id[r["id"]].append(r)
        scorers[model] = {"scores": {i: statistics.mean(x["score"] for x in rs) for i, rs in by_id.items()},
                          "rows": rows, "by_id": by_id}
    return positions, truth, scorers


def best_pair_agreement(groups: dict[str, list[str]], decisions: dict[str, list[str]], a: dict, b: dict) -> tuple[float, float, int]:
    """Per decision with 2+ pair groups: how often scorer ``a``'s best pair (mean over its sims) is ``b``'s best pair.
    A tie for best is split (credit 1/ties if ``b``'s best is among them). Returns (agreement, chance, decisions)."""
    hits, chance, n = 0.0, 0.0, 0
    for gids in decisions.values():
        means_a = {g: statistics.mean(a[p] for p in groups[g] if p in a) for g in gids if any(p in a for p in groups[g])}
        means_b = {g: statistics.mean(b[p] for p in groups[g] if p in b) for g in gids if any(p in b for p in groups[g])}
        common = [g for g in gids if g in means_a and g in means_b]
        if len(common) < 2:
            continue
        top_a = max(means_a[g] for g in common)
        top_b = max(means_b[g] for g in common)
        best_a = [g for g in common if means_a[g] == top_a]
        best_b = [g for g in common if means_b[g] == top_b]
        hits += sum(g in best_b for g in best_a) / len(best_a)
        chance += 1 / len(common)
        n += 1
    return (hits / n if n else float("nan")), (chance / n if n else float("nan")), n


def main() -> None:
    positions, truth, scorers = load()
    ids = [p["id"] for p in positions]
    kind = {p["id"]: p["kind"] for p in positions}
    groups: dict[str, list[str]] = collections.defaultdict(list)
    decisions: dict[str, list[str]] = collections.defaultdict(list)
    for p in positions:
        if p["kind"] == "pair":
            groups[p["group"]].append(p["id"])
            if p["group"] not in decisions[p["decision"]]:
                decisions[p["decision"]].append(p["group"])
    # Two ground truths (see heuristic_and_truth.py). The main table uses the filled one: with only the revealed
    # opponent Pokémon listed, most strict playouts end unresolved.
    strict_truth = {i: t["truth"] for i, t in truth.items() if t["truth"] is not None}
    truth_score = {i: t["truth_filled"] for i, t in truth.items() if t["truth_filled"] is not None}
    out: list[str] = []
    w = out.append

    n_single = sum(k == "single" for k in kind.values())
    n_pair = sum(k == "pair" for k in kind.values())
    w(f"Positions: {len(ids)} ({n_single} singles, {n_pair} pair sims in {len(groups)} groups over {len(decisions)} decisions).")
    k_play = truth[ids[0]]["playouts"] if truth else 0
    for label, prefix, key, vals in (("strict (revealed opponent Pokémon only)", "", "truth", strict_truth),
                                     ("filled (unrevealed opponent bench replaced by stand-ins)", "f_", "truth_filled", truth_score)):
        totals = {k: sum(t[prefix + k] for t in truth.values()) for k in ("p1", "p2", "draw", "cap", "unseen")}
        se = statistics.mean((t[key] * (1 - t[key]) / t[prefix + "resolved"]) ** 0.5 for t in truth.values() if t[key] is not None)
        w(f"Ground truth, {label}: {k_play} playouts per position, {sum(totals.values())} in all: {totals['p1']} our wins, "
          f"{totals['p2']} losses, {totals['draw']} draws, {totals['cap']} unresolved at the turn cap, {totals['unseen']} unresolved with "
          f"unseen Pokémon. {len(truth) - len(vals)} positions have no resolved playout. Mean binomial SE where defined: {100 * se:.1f} points.")
    w("")

    # Scorer table
    w("| scorer | rho vs heuristic | rho vs filled truth | best pair = heuristic's (chance) | best pair = truth's (chance) | repeat SD, pts | "
      "spread over 8 sims, pts | within-pair corr with truth | parse failures | errors |")
    w("|---|---|---|---|---|---|---|---|---|---|")
    heur = scorers["heuristic"]["scores"]
    truth_sd = [np.std([truth_score[p] for p in g if p in truth_score], ddof=1) * 100 for g in groups.values()
                if sum(p in truth_score for p in g) >= 2]
    for name, s in scorers.items():
        sc = s["scores"]
        both = [i for i in ids if i in sc and i in heur]
        r_h = None if name == "heuristic" else spearman([sc[i] for i in both], [heur[i] for i in both])
        both_t = [i for i in ids if i in sc and i in truth_score]
        r_t = spearman([sc[i] for i in both_t], [truth_score[i] for i in both_t])
        ag_h, ch_h, n_h = (None, None, 0) if name == "heuristic" else best_pair_agreement(groups, decisions, sc, heur)
        ag_t, ch_t, n_t = best_pair_agreement(groups, decisions, sc, truth_score)
        scale = 1 if name == "heuristic" else 100  # model scores are 0-1; the heuristic's units are its own
        repeat_sd = "n/a"
        within = "n/a"
        if s["rows"] is not None:
            sds = [statistics.stdev(x["score"] for x in rs) * 100 for i, rs in s["by_id"].items() if kind.get(i) == "single" and len(rs) >= 2]
            repeat_sd = f"{statistics.mean(sds):.1f} (n={len(sds)})" if sds else "n/a"
        spreads, dev_s, dev_t = [], [], []
        for g in groups.values():
            have = [p for p in g if p in sc]
            if len(have) >= 2:
                spreads.append(float(np.std([sc[p] for p in have], ddof=1)) * scale)
            both_g = [p for p in g if p in sc and p in truth_score]
            if len(both_g) >= 2:
                ms, mt = statistics.mean(sc[p] for p in both_g), statistics.mean(truth_score[p] for p in both_g)
                dev_s += [sc[p] - ms for p in both_g]
                dev_t += [truth_score[p] - mt for p in both_g]
        spread = f"{statistics.mean(spreads):.2f}{' (own units)' if name == 'heuristic' else ''} vs truth {statistics.mean(truth_sd):.1f}" if spreads and truth_sd else "n/a"
        if len(dev_s) >= 3 and np.std(dev_s) > 0 and np.std(dev_t) > 0:
            within = fmt(float(np.corrcoef(dev_s, dev_t)[0, 1]))
        fails = sum(1 for r in s["rows"] if r.get("parse_failed")) if s["rows"] is not None else 0
        errors = sum(1 for r in s["rows"] if r.get("error")) if s["rows"] is not None else 0
        w(f"| {name} | {'n/a' if name == 'heuristic' else fmt(r_h)} | {fmt(r_t)} (n={len(both_t)}) | "
          f"{'n/a' if name == 'heuristic' else f'{ag_h:.0%} ({ch_h:.0%}), {n_h} decisions'} | {ag_t:.0%} ({ch_t:.0%}), {n_t} decisions | "
          f"{repeat_sd} | {spread} | {within} | {fails} | {errors} |")

    w("\nSpearman against the strict ground truth (positions with at least one resolved playout):\n")
    w("| scorer | rho vs strict truth | n |")
    w("|---|---|---|")
    for name, s_ in scorers.items():
        both = [i for i in ids if i in s_["scores"] and i in strict_truth]
        w(f"| {name} | {fmt(spearman([s_['scores'][i] for i in both], [strict_truth[i] for i in both]))} | {len(both)} |")

    # Agreement between scorers (and with truth)
    names = list(scorers) + ["ground truth"]  # the filled one
    series = {**{n: s["scores"] for n, s in scorers.items()}, "ground truth": truth_score}
    w("\nSpearman between scorers (all positions both have):\n")
    w("| | " + " | ".join(names) + " |")
    w("|---|" + "---|" * len(names))
    for a in names:
        cells = []
        for b in names:
            common = [i for i in ids if i in series[a] and i in series[b]]
            cells.append("1" if a == b else fmt(spearman([series[a][i] for i in common], [series[b][i] for i in common])))
        w(f"| {a} | " + " | ".join(cells) + " |")

    # Histograms of model scores
    models = [n for n in scorers if n != "heuristic"]
    if models:
        w("\nScore histogram (share of positions, 10-point bins):\n")
        w("| scorer | " + " | ".join(f"{lo}-{lo + 9}" for lo in range(0, 100, 10)) + " |")
        w("|---|" + "---|" * 10)
        for name in models + ["ground truth"]:
            vals = [v * 100 for v in series[name].values()]
            counts = [sum(lo <= v < lo + 10 or (lo == 90 and v >= 100) for v in vals) / len(vals) for lo in range(0, 100, 10)]
            w(f"| {name} | " + " | ".join(f"{c:.0%}" for c in counts) + " |")
    else:
        w("\nNo scores-*.jsonl yet, so only the heuristic row is filled in. Run score_models.py, then rerun this.")
    hv = sorted(heur.values())
    w(f"\nHeuristic scores: min {hv[0]:.2f}, median {hv[len(hv) // 2]:.2f}, max {hv[-1]:.2f} (not a probability).")
    text = "\n".join(out)
    (HERE / "analysis.md").write_text(text + "\n")
    print(text)
    scatter(scorers, truth_score, ids)


def scatter(scorers, truth_score, ids) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed: skipped the scatter plot", file=sys.stderr)
        return
    fig, axes = plt.subplots(1, len(scorers), figsize=(4.2 * len(scorers), 4), squeeze=False)
    for ax, (name, s) in zip(axes[0], scorers.items()):
        pts = [(s["scores"][i], truth_score[i]) for i in ids if i in s["scores"] and i in truth_score]
        scale = 1 if name == "heuristic" else 100
        ax.scatter([x * scale for x, _ in pts], [y * 100 for _, y in pts], s=10, alpha=0.6)
        ax.set_xlabel(f"{name} score" + ("" if name == "heuristic" else " (0-100)"))
        ax.set_ylabel("playout win % (ground truth)")
        ax.set_ylim(-3, 103)
        r = spearman([x for x, _ in pts], [y for _, y in pts])
        ax.set_title(f"{name}: rho {fmt(r)}, n={len(pts)}")
    fig.tight_layout()
    fig.savefig(HERE / "analysis_scatter.png", dpi=130)


if __name__ == "__main__":
    main()
