"""Build summary tables, deterministic SVG figures, and citation checks for docs/llm-leaf-failure.md.

Runs completely offline from committed files in results/ and docs/ (no model calls, no network).

    python scripts/leaf_failure_figures.py
"""

from __future__ import annotations

import argparse
import collections
import html
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from arena.stats import wilson_interval  # noqa: E402

DIAG_DIR = REPO_ROOT / "results" / "pokechamp-leaf-diagnostic-2026-11-20"
DEFAULT_DOC = REPO_ROOT / "docs" / "llm-leaf-failure.md"
DEFAULT_FIG_DIR = REPO_ROOT / "docs" / "figures"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _ranks(values: Sequence[float]) -> np.ndarray[Any, np.dtype[np.float64]]:
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=float)
    ranks[order] = np.arange(1, len(values) + 1)
    arr = np.asarray(values, dtype=float)
    for v in np.unique(arr):
        mask = arr == v
        if int(mask.sum()) > 1:
            ranks[mask] = float(ranks[mask].mean())
    return ranks


def spearman(a: Sequence[float], b: Sequence[float]) -> Optional[float]:
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    if float(ra.std()) == 0.0 or float(rb.std()) == 0.0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def _histogram_10pt(values_0_to_100: Sequence[float]) -> list[float]:
    if not values_0_to_100:
        return [0.0] * 10
    n = len(values_0_to_100)
    out: list[float] = []
    for lo in range(0, 100, 10):
        count = sum(
            1
            for v in values_0_to_100
            if (lo <= v < lo + 10) or (lo == 90 and v >= 100)
        )
        out.append(count / n)
    return out


def build_diagnostic_table(diag_dir: Path = DIAG_DIR) -> dict[str, Any]:
    """Compute scorer metrics and best-two gaps from a leaf-diagnostic directory."""
    positions = read_jsonl(diag_dir / "positions.jsonl")
    truth_rows = read_jsonl(diag_dir / "ground_truth.jsonl")
    heur_rows = read_jsonl(diag_dir / "heuristic.jsonl")

    ids = [str(p["id"]) for p in positions]
    kind = {str(p["id"]): str(p["kind"]) for p in positions}
    groups: dict[str, list[str]] = collections.defaultdict(list)
    decisions: dict[str, list[str]] = collections.defaultdict(list)
    for p in positions:
        if p["kind"] == "pair":
            pid = str(p["id"])
            gid = str(p["group"])
            dec = str(p["decision"])
            groups[gid].append(pid)
            if gid not in decisions[dec]:
                decisions[dec].append(gid)

    truth = {str(r["id"]): r for r in truth_rows}
    heur = {str(r["id"]): float(r["heuristic"]) for r in heur_rows}
    strict_truth = {i: float(t["truth"]) for i, t in truth.items() if t.get("truth") is not None}
    filled_truth = {i: float(t["truth_filled"]) for i, t in truth.items() if t.get("truth_filled") is not None}

    gaps: list[float] = []
    for dec in sorted(decisions):
        gids = decisions[dec]
        means = [
            statistics.mean(filled_truth[p] for p in groups[g] if p in filled_truth) * 100.0
            for g in gids
            if any(p in filled_truth for p in groups[g])
        ]
        if len(means) >= 2:
            means.sort(reverse=True)
            gaps.append(means[0] - means[1])

    truth_sd_per_group = [
        float(np.std([filled_truth[p] for p in g if p in filled_truth], ddof=1)) * 100.0
        for g in groups.values()
        if sum(1 for p in g if p in filled_truth) >= 2
    ]

    raw_scorers: list[tuple[str, dict[str, float], Optional[list[dict[str, Any]]], Optional[dict[str, list[dict[str, Any]]]]]] = [
        ("heuristic", heur, None, None),
    ]
    for path in sorted(diag_dir.glob("scores-*.jsonl")):
        rows = read_jsonl(path)
        if not rows:
            continue
        model = str(rows[0]["model"])
        by_id: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for r in rows:
            if r.get("score") is not None:
                by_id[str(r["id"])].append(r)
        scores = {i: statistics.mean(float(x["score"]) for x in rs) for i, rs in by_id.items()}
        raw_scorers.append((model, scores, rows, by_id))

    scorer_rows: list[dict[str, Any]] = []
    for name, sc, scorer_raw_rows, scorer_by_id in raw_scorers:
        both_h = [i for i in ids if i in sc and i in heur]
        rho_h = None if name == "heuristic" else spearman([sc[i] for i in both_h], [heur[i] for i in both_h])
        both_f = [i for i in ids if i in sc and i in filled_truth]
        rho_f = spearman([sc[i] for i in both_f], [filled_truth[i] for i in both_f])
        both_s = [i for i in ids if i in sc and i in strict_truth]
        rho_s = spearman([sc[i] for i in both_s], [strict_truth[i] for i in both_s])

        scale = 1.0 if name == "heuristic" else 100.0
        repeat_sd: Optional[float] = 0.0 if name == "heuristic" else None
        repeat_n = 0
        if scorer_by_id is not None:
            sds = [
                statistics.stdev(float(x["score"]) for x in rs) * 100.0
                for i, rs in scorer_by_id.items()
                if kind.get(i) == "single" and len(rs) >= 2
            ]
            repeat_n = len(sds)
            repeat_sd = statistics.mean(sds) if sds else None

        spreads: list[float] = []
        dev_s: list[float] = []
        dev_t: list[float] = []
        for g in groups.values():
            have = [p for p in g if p in sc]
            if len(have) >= 2:
                spreads.append(float(np.std([sc[p] for p in have], ddof=1)) * scale)
            both_g = [p for p in g if p in sc and p in filled_truth]
            if len(both_g) >= 2:
                ms = statistics.mean(sc[p] for p in both_g)
                mt = statistics.mean(filled_truth[p] for p in both_g)
                dev_s.extend(sc[p] - ms for p in both_g)
                dev_t.extend(filled_truth[p] - mt for p in both_g)

        within_corr: Optional[float] = None
        if len(dev_s) >= 3 and float(np.std(dev_s)) > 0.0 and float(np.std(dev_t)) > 0.0:
            within_corr = float(np.corrcoef(dev_s, dev_t)[0, 1])

        pair_ties = 0
        pair_dec_count = 0
        for gids in decisions.values():
            means_s = [
                statistics.mean(sc[p] for p in groups[g] if p in sc)
                for g in gids
                if any(p in sc for p in groups[g])
            ]
            if len(means_s) >= 2:
                pair_dec_count += 1
                top = max(means_s)
                if sum(1 for m in means_s if m == top) > 1:
                    pair_ties += 1

        fails = sum(1 for r in scorer_raw_rows if r.get("parse_failed")) if scorer_raw_rows is not None else 0
        errors = sum(1 for r in scorer_raw_rows if r.get("error")) if scorer_raw_rows is not None else 0
        diag_cost = sum(float(r.get("cost_usd") or 0.0) for r in scorer_raw_rows) if scorer_raw_rows is not None else 0.0
        hist = _histogram_10pt([v * 100.0 for v in sc.values()]) if name != "heuristic" else []

        scorer_rows.append(
            {
                "scorer": name,
                "rho_heuristic": rho_h,
                "rho_filled": rho_f,
                "n_filled": len(both_f),
                "rho_strict": rho_s,
                "n_strict": len(both_s),
                "repeat_sd": repeat_sd,
                "repeat_n": repeat_n,
                "spread_8sims": statistics.mean(spreads) if spreads else None,
                "within_pair_corr": within_corr,
                "parse_failures": fails,
                "errors": errors,
                "diag_cost_usd": diag_cost,
                "diag_calls": len(scorer_raw_rows) if scorer_raw_rows is not None else 0,
                "pair_decision_ties": pair_ties,
                "pair_decisions_total": pair_dec_count,
                "hist_10pt": hist,
            }
        )

    hv = sorted(heur.values())
    return {
        "n_positions": len(ids),
        "n_singles": sum(1 for k in kind.values() if k == "single"),
        "n_pair_sims": sum(1 for k in kind.values() if k == "pair"),
        "n_groups": len(groups),
        "n_decisions": len(decisions),
        "best_two_gaps": sorted(gaps),
        "median_best_two_gap": statistics.median(gaps) if gaps else None,
        "mean_best_two_gap": statistics.mean(gaps) if gaps else None,
        "truth_spread_8sims": statistics.mean(truth_sd_per_group) if truth_sd_per_group else None,
        "truth_hist_10pt": _histogram_10pt([v * 100.0 for v in filled_truth.values()]),
        "heuristic_values": hv,
        "heuristic_min": hv[0] if hv else None,
        "heuristic_median": statistics.median(hv) if hv else None,
        "heuristic_max": hv[-1] if hv else None,
        "scorers": scorer_rows,
    }


def _clean_battle_summary(paths: Sequence[Path]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for p in paths:
        rows.extend(read_jsonl(p))
    clean = [
        r
        for r in rows
        if not r.get("unplayed")
        and not r.get("timeouts")
        and not r.get("llm_fallback")
        and not r.get("agent_exceptions")
    ]
    wins = sum(1 for r in clean if r.get("outcome") == "win")
    n = len(clean)
    lo, hi = wilson_interval(wins, n)
    cost_clean = sum(float(r.get("llm_cost_usd") or 0.0) for r in clean)
    calls_clean = sum(int(r.get("llm_calls") or 0) for r in clean)
    return {
        "total_rows": len(rows),
        "wins": wins,
        "n": n,
        "rate": wins / n if n else 0.0,
        "ci_low": lo,
        "ci_high": hi,
        "cost_clean_usd": cost_clean,
        "cost_per_battle_clean_usd": cost_clean / n if n else 0.0,
        "calls_per_battle_clean": calls_clean / n if n else 0.0,
    }


def collect_battle_stats(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    """Read battle, calibration, parse-audit, and eval-suite numbers from committed files."""
    res = repo_root / "results"
    ablation = res / "pokechamp-ablation-2026-11-20"
    leaf_models = res / "pokechamp-leaf-models-2026-11-20"
    diag = res / "pokechamp-leaf-diagnostic-2026-11-20"
    tb_haiku = res / "pokechamp-tiebreak-2026-11-21"
    tb_opus = res / "pokechamp-tiebreak-opus-2026-11-25"
    d2_dir = res / "pokechamp-depth2-2026-11-21"
    dk_dir = res / "pokechamp-depth-k-2026-11-25"

    nollm_b8 = _clean_battle_summary([res / "pokechamp-search-2026-11-20" / "B8-l1-mewtwo.jsonl"])
    nollm_d1_pooled = _clean_battle_summary(
        [
            res / "pokechamp-search-2026-11-20" / "B8-l1-mewtwo.jsonl",
            tb_haiku / "control.jsonl",
            res / "pokechamp-samples16-2026-11-21" / "n8-mewtwo.jsonl",
            d2_dir / "d1-control.jsonl",
            d2_dir / "confirm-d1.jsonl",
        ]
    )
    arceus_d2_pooled = _clean_battle_summary(
        [
            d2_dir / "d2-k2.jsonl",
            d2_dir / "confirm-d2-k2.jsonl",
            dk_dir / "s1-d2k2.jsonl",
            dk_dir / "s2-d2k2.jsonl",
            dk_dir / "s3-d2k2.jsonl",
            dk_dir / "s4-d2k2.jsonl",
        ]
    )
    ds_chat_leaf = _clean_battle_summary(
        [
            ablation / "attempt1" / "leaf.jsonl",
            ablation / "attempt2" / "leaf.jsonl",
            ablation / "leaf.jsonl",
        ]
    )
    ds_v4pro_leaf = _clean_battle_summary([leaf_models / "dsv4pro.jsonl"])
    haiku_tb = _clean_battle_summary([tb_haiku / "tiebreak.jsonl"])
    haiku_tb_ctrl = _clean_battle_summary([tb_haiku / "control.jsonl"])
    opus_tb = _clean_battle_summary([tb_opus / "tiebreak.jsonl"])
    opus_tb_ctrl = _clean_battle_summary([tb_opus / "control.jsonl"])
    opus_tb_ctrl_rows = read_jsonl(tb_opus / "control.jsonl")
    opus_tb_ctrl_first17 = sum(1 for r in opus_tb_ctrl_rows[:17] if r.get("outcome") == "win")

    # Watchdog total spend for ablation leaf and dsv4pro
    wd_ablation = (ablation / "watchdog.log").read_text(encoding="utf-8")
    m_leaf_spend = re.findall(r"'leaf':\s*([0-9.]+)", wd_ablation)
    ablation_leaf_watchdog_usd = float(m_leaf_spend[-1]) if m_leaf_spend else 0.0

    wd_v4pro = (leaf_models / "watchdog-dsv4pro.log").read_text(encoding="utf-8")
    m_v4_spend = re.findall(r"ended dsv4pro \$([0-9.]+)", wd_v4pro)
    v4pro_watchdog_usd = float(m_v4_spend[-1]) if m_v4_spend else 0.0

    # Calibration exact tie rate for heuristic
    cal_rows = read_jsonl(tb_haiku / "calibration" / "llm" / "tiebreak-decisions.jsonl")
    cal_non_term = [r for r in cal_rows if abs(float(r["best"])) < 500.0]
    cal_exact_ties = sum(1 for r in cal_non_term if float(r["gap"]) == 0.0)
    cal_margin_005 = sum(1 for r in cal_non_term if float(r["gap"]) <= 0.05)

    # Parse audit (19,216 DeepSeek chat leaf replies)
    parse_audit: dict[str, Any] = json.loads((diag / "parse_audit.json").read_text(encoding="utf-8"))

    # Decision-level eval suite (#159/#169)
    def _eval_counts(folder: Path) -> dict[str, tuple[int, int]]:
        counts: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
        for r in read_jsonl(folder / "cases.jsonl"):
            key = f"{r['tag']}:{r['kind']}"
            counts[key][1] += 1
            if r.get("passed"):
                counts[key][0] += 1
        return {k: (v[0], v[1]) for k, v in counts.items()}

    eval_heur = _eval_counts(res / "pokechamp-evals-2026-12-05")
    eval_codex = _eval_counts(res / "pokechamp-evals-2026-12-06-codex")

    # Pre-#122 / post-#122 tie rates recorded in docs/showdown-baselines.md (raw LLM logs not committed)
    baselines_text = (repo_root / "docs" / "showdown-baselines.md").read_text(encoding="utf-8")
    m_tie = re.search(
        r"(\d+)% of decisions \(([\d,]+) of ([\d,]+)\) tied for the best value.*?1–100 scale (\d+)% tie",
        baselines_text,
    )
    pre122_tie_pct = int(m_tie.group(1)) if m_tie else None
    pre122_tie_num = int(m_tie.group(2).replace(",", "")) if m_tie else None
    pre122_tie_den = int(m_tie.group(3).replace(",", "")) if m_tie else None
    post122_tie_pct = int(m_tie.group(4)) if m_tie else None

    return {
        "nollm_b8": nollm_b8,
        "nollm_d1_pooled": nollm_d1_pooled,
        "arceus_d2_pooled": arceus_d2_pooled,
        "ds_chat_leaf": ds_chat_leaf,
        "ds_chat_watchdog_usd": ablation_leaf_watchdog_usd,
        "ds_chat_cost_per_clean_watchdog": ablation_leaf_watchdog_usd / ds_chat_leaf["n"],
        "ds_v4pro_leaf": ds_v4pro_leaf,
        "ds_v4pro_watchdog_usd": v4pro_watchdog_usd,
        "haiku_tb": haiku_tb,
        "haiku_tb_ctrl": haiku_tb_ctrl,
        "opus_tb": opus_tb,
        "opus_tb_ctrl": opus_tb_ctrl,
        "opus_tb_ctrl_first17": opus_tb_ctrl_first17,
        "cal_decisions": len(cal_rows),
        "cal_exact_ties": cal_exact_ties,
        "cal_exact_tie_rate": cal_exact_ties / len(cal_rows),
        "cal_margin_005": cal_margin_005,
        "cal_margin_005_rate": cal_margin_005 / len(cal_rows),
        "parse_audit": parse_audit,
        "eval_heur": eval_heur,
        "eval_codex": eval_codex,
        "pre122_tie_pct": pre122_tie_pct,
        "pre122_tie_num": pre122_tie_num,
        "pre122_tie_den": pre122_tie_den,
        "post122_tie_pct": post122_tie_pct,
    }


def render_noise_vs_gap_svg(diag: dict[str, Any]) -> str:
    """Deterministic SVG comparing repeat SD per scorer against the median and mean best-two gap."""
    median_gap = float(diag["median_best_two_gap"] or 0.0)
    mean_gap = float(diag["mean_best_two_gap"] or 0.0)
    n_dec = int(diag["n_decisions"])
    n_singles = int(diag["n_singles"])

    # Sort scorers by repeat_sd ascending (heuristic 0.0 first, then Opus -> v4-pro)
    scorers = sorted(
        diag["scorers"],
        key=lambda r: (0 if r["scorer"] == "heuristic" else 1, float(r["repeat_sd"] or 0.0), str(r["scorer"])),
    )

    width = 780
    left = 180
    right = 70
    top = 74
    row_h = 44
    bar_h = 22
    bottom = 70
    height = top + len(scorers) * row_h + bottom
    plot_w = width - left - right
    max_x = max([12.0, median_gap + 1.0, mean_gap + 1.0] + [float(r["repeat_sd"] or 0.0) + 1.5 for r in scorers])

    def sx(val: float) -> float:
        return left + (val / max_x) * plot_w

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>',
        'text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #1f2328; }',
        '.title { font-size: 16px; font-weight: 700; }',
        '.subtitle { font-size: 12px; fill: #57606a; }',
        '.label { font-size: 13px; font-weight: 500; }',
        '.val { font-size: 12px; font-weight: 600; }',
        '.tick { font-size: 11px; fill: #57606a; }',
        '.ref { font-size: 11px; font-weight: 600; }',
        '</style>',
        f'<text x="24" y="28" class="title">Repeat noise per scorer vs. best-two decision gap</text>',
        f'<text x="24" y="47" class="subtitle">Mean SD over 3 calls on the same position (n={n_singles} singles) vs. ground-truth gap between best two pairs ({n_dec} decisions)</text>',
    ]

    # Grid lines and x-axis ticks
    plot_y0 = top
    plot_y1 = top + len(scorers) * row_h
    tick_step = 2
    tick = 0
    while tick <= int(max_x):
        x = sx(float(tick))
        lines.append(f'<line x1="{x:.1f}" y1="{plot_y0}" x2="{x:.1f}" y2="{plot_y1}" stroke="#eaeef2" stroke-width="1"/>')
        lines.append(f'<text x="{x:.1f}" y="{plot_y1 + 18}" text-anchor="middle" class="tick">{tick}</text>')
        tick += tick_step
    lines.append(f'<line x1="{left}" y1="{plot_y1}" x2="{width - right}" y2="{plot_y1}" stroke="#8c959f" stroke-width="1"/>')
    lines.append(f'<text x="{left + plot_w / 2:.1f}" y="{plot_y1 + 40}" text-anchor="middle" class="tick">Standard deviation / gap (win-probability percentage points)</text>')

    # Bars
    for idx, row in enumerate(scorers):
        name = str(row["scorer"])
        sd = float(row["repeat_sd"] or 0.0)
        yc = plot_y0 + idx * row_h + row_h / 2
        y_bar = yc - bar_h / 2
        if name == "heuristic":
            color = "#1f883d"
        elif sd <= median_gap:
            color = "#0969da"
        else:
            color = "#cf222e"
        bar_w = max(2.0, sx(sd) - left) if sd > 0 else 2.0
        lines.append(f'<text x="{left - 12}" y="{yc + 4:.1f}" text-anchor="end" class="label">{html.escape(name)}</text>')
        lines.append(f'<rect x="{left}" y="{y_bar:.1f}" width="{bar_w:.1f}" height="{bar_h}" rx="3" fill="{color}"/>')
        suffix = " (deterministic)" if name == "heuristic" else " pts"
        lines.append(f'<text x="{left + bar_w + 8:.1f}" y="{yc + 4:.1f}" class="val">{sd:.1f}{suffix}</text>')

    # Reference lines: median gap and mean gap
    x_med = sx(median_gap)
    lines.append(
        f'<line x1="{x_med:.1f}" y1="{plot_y0 - 6}" x2="{x_med:.1f}" y2="{plot_y1}" stroke="#9a6700" stroke-width="2" stroke-dasharray="6,4"/>'
    )
    lines.append(
        f'<text x="{x_med + 5:.1f}" y="{plot_y0 - 9}" class="ref" fill="#9a6700">Median best-two gap: {median_gap:.1f} pts</text>'
    )
    x_mean = sx(mean_gap)
    lines.append(
        f'<line x1="{x_mean:.1f}" y1="{plot_y0 - 6}" x2="{x_mean:.1f}" y2="{plot_y1}" stroke="#6e7781" stroke-width="1.5" stroke-dasharray="3,4"/>'
    )
    lines.append(
        f'<text x="{x_mean + 5:.1f}" y="{plot_y0 - 9}" class="ref" fill="#57606a">Mean gap: {mean_gap:.1f} pts</text>'
    )

    lines.append(
        f'<text x="24" y="{height - 12}" class="tick">Source: results/pokechamp-leaf-diagnostic-2026-11-20/ (scores-*.jsonl, ground_truth.jsonl, positions.jsonl)</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_score_distribution_svg(diag: dict[str, Any], parse_audit: dict[str, Any]) -> str:
    """Deterministic two-panel SVG: DeepSeek vs ground truth (0-100) and SearchBot heuristic (own units)."""
    width = 920
    height = 410
    top = 74
    bottom = 86
    plot_h = height - top - bottom

    # Panel 1 (left): 10-point score bins 0-9 .. 90-99 for deepseek-chat (parse_audit) and filled truth
    p1_left = 60
    p1_w = 430
    pa_rows = int(parse_audit["rows"])
    pa_hist = parse_audit["histogram_10pt"]
    ds_chat_shares = [int(pa_hist[f"{lo}-{lo + 9}"]) / pa_rows * 100.0 for lo in range(0, 100, 10)]
    truth_shares = [v * 100.0 for v in diag["truth_hist_10pt"]]
    ds_flash_row = next((r for r in diag["scorers"] if r["scorer"] == "deepseek-flash"), None)
    ds_flash_shares = [v * 100.0 for v in ds_flash_row["hist_10pt"]] if ds_flash_row else [0.0] * 10
    max_y1 = max(40.0, max(ds_chat_shares + truth_shares + ds_flash_shares) + 5.0)

    # Panel 2 (right): heuristic histogram in its own units (-2 to 10, 12 unit-wide bins)
    p2_left = 560
    p2_w = 330
    hv: list[float] = list(diag["heuristic_values"])
    bin_edges = list(range(-2, 11))  # -2..-1, -1..0, ..., 9..10 (12 bins)
    heur_counts: list[int] = []
    for i in range(len(bin_edges) - 1):
        lo_e, hi_e = float(bin_edges[i]), float(bin_edges[i + 1])
        if i == len(bin_edges) - 2:
            c = sum(1 for v in hv if lo_e <= v <= hi_e)
        else:
            c = sum(1 for v in hv if lo_e <= v < hi_e)
        heur_counts.append(c)
    heur_shares = [c / len(hv) * 100.0 if hv else 0.0 for c in heur_counts]
    max_y2 = max(25.0, max(heur_shares) + 4.0) if heur_shares else 25.0

    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>',
        'text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; fill: #1f2328; }',
        '.title { font-size: 16px; font-weight: 700; }',
        '.panel-title { font-size: 13px; font-weight: 700; }',
        '.subtitle { font-size: 11.5px; fill: #57606a; }',
        '.tick { font-size: 10.5px; fill: #57606a; }',
        '.legend { font-size: 11px; }',
        '</style>',
        '<text x="24" y="28" class="title">Leaf score distributions: DeepSeek compression vs. ground truth and heuristic</text>',
        '<text x="24" y="46" class="subtitle">Left: 0-100 win-probability bins (93.5% of 19,216 DeepSeek chat battle replies lie in 30-70). Right: SearchBot evaluate_state in its own units (not a probability).</text>',
    ]

    # --- Panel 1 ---
    lines.append(f'<text x="{p1_left}" y="{top - 10}" class="panel-title">A. DeepSeek vs. playout ground truth (0-100 scale)</text>')
    y0 = top + plot_h

    # Shaded 30-70 band (bins 3, 4, 5, 6)
    bin_w1 = p1_w / 10.0
    band_x = p1_left + 3 * bin_w1
    lines.append(f'<rect x="{band_x:.1f}" y="{top}" width="{4 * bin_w1:.1f}" height="{plot_h}" fill="#fff8c5" opacity="0.65"/>')
    lines.append(f'<text x="{band_x + 2 * bin_w1:.1f}" y="{top + 14}" text-anchor="middle" class="tick" fill="#9a6700">30-69 band (93.5% of chat replies in 30-70)</text>')

    for pct in range(0, int(max_y1) + 1, 10):
        yy = y0 - (pct / max_y1) * plot_h
        lines.append(f'<line x1="{p1_left}" y1="{yy:.1f}" x2="{p1_left + p1_w}" y2="{yy:.1f}" stroke="#eaeef2" stroke-width="1"/>')
        lines.append(f'<text x="{p1_left - 8}" y="{yy + 4:.1f}" text-anchor="end" class="tick">{pct}%</text>')

    sub_w = (bin_w1 - 8.0) / 3.0
    for idx in range(10):
        bx = p1_left + idx * bin_w1 + 4.0
        for s_idx, (share, color) in enumerate(
            [
                (ds_chat_shares[idx], "#cf222e"),
                (ds_flash_shares[idx], "#fb8f44"),
                (truth_shares[idx], "#0969da"),
            ]
        ):
            bh = (share / max_y1) * plot_h
            lines.append(
                f'<rect x="{bx + s_idx * sub_w:.1f}" y="{y0 - bh:.1f}" width="{sub_w - 1.0:.1f}" height="{bh:.1f}" fill="{color}"/>'
            )
        lo = idx * 10
        lines.append(f'<text x="{p1_left + (idx + 0.5) * bin_w1:.1f}" y="{y0 + 16}" text-anchor="middle" class="tick">{lo}-{lo + 9}</text>')

    lines.append(f'<line x1="{p1_left}" y1="{y0}" x2="{p1_left + p1_w}" y2="{y0}" stroke="#8c959f" stroke-width="1"/>')
    lines.append(f'<line x1="{p1_left}" y1="{top}" x2="{p1_left}" y2="{y0}" stroke="#8c959f" stroke-width="1"/>')

    # Legend for Panel 1
    leg_y = y0 + 38
    for lx, color, lbl in [
        (p1_left, "#cf222e", f"deepseek-chat battle replies (n={pa_rows:,})"),
        (p1_left + 215, "#fb8f44", "deepseek-flash (n=309)"),
        (p1_left + 350, "#0969da", "playout truth (n=309)"),
    ]:
        lines.append(f'<rect x="{lx}" y="{leg_y - 9}" width="10" height="10" fill="{color}"/>')
        lines.append(f'<text x="{lx + 14}" y="{leg_y}" class="legend">{html.escape(lbl)}</text>')

    # --- Panel 2 ---
    lines.append(f'<text x="{p2_left}" y="{top - 10}" class="panel-title">B. SearchBot heuristic (n={len(hv)}, own units)</text>')
    for pct in range(0, int(max_y2) + 1, 5):
        yy = y0 - (pct / max_y2) * plot_h
        lines.append(f'<line x1="{p2_left}" y1="{yy:.1f}" x2="{p2_left + p2_w}" y2="{yy:.1f}" stroke="#eaeef2" stroke-width="1"/>')
        lines.append(f'<text x="{p2_left - 8}" y="{yy + 4:.1f}" text-anchor="end" class="tick">{pct}%</text>')

    bin_w2 = p2_w / len(heur_shares)
    for idx, share in enumerate(heur_shares):
        bx = p2_left + idx * bin_w2 + 2.0
        bh = (share / max_y2) * plot_h
        lines.append(f'<rect x="{bx:.1f}" y="{y0 - bh:.1f}" width="{bin_w2 - 4.0:.1f}" height="{bh:.1f}" fill="#1f883d"/>')
        if idx % 2 == 0:
            lines.append(f'<text x="{p2_left + idx * bin_w2:.1f}" y="{y0 + 16}" text-anchor="middle" class="tick">{bin_edges[idx]}</text>')
    lines.append(f'<text x="{p2_left + p2_w:.1f}" y="{y0 + 16}" text-anchor="middle" class="tick">{bin_edges[-1]}</text>')

    # Median line on Panel 2
    h_med = float(diag["heuristic_median"] or 0.0)
    med_x = p2_left + ((h_med - bin_edges[0]) / (bin_edges[-1] - bin_edges[0])) * p2_w
    lines.append(f'<line x1="{med_x:.1f}" y1="{top}" x2="{med_x:.1f}" y2="{y0}" stroke="#24292f" stroke-width="1.5" stroke-dasharray="5,3"/>')
    lines.append(f'<text x="{med_x + 4:.1f}" y="{top + 14}" class="tick">median {h_med:.2f}</text>')

    lines.append(f'<line x1="{p2_left}" y1="{y0}" x2="{p2_left + p2_w}" y2="{y0}" stroke="#8c959f" stroke-width="1"/>')
    lines.append(f'<line x1="{p2_left}" y1="{top}" x2="{p2_left}" y2="{y0}" stroke="#8c959f" stroke-width="1"/>')
    lines.append(
        f'<text x="{p2_left + p2_w / 2:.1f}" y="{y0 + 38}" text-anchor="middle" class="tick">evaluate_state score (min {float(diag["heuristic_min"]):.2f}, max {float(diag["heuristic_max"]):.2f})</text>'
    )

    lines.append(
        f'<text x="24" y="{height - 14}" class="tick">Sources: results/pokechamp-leaf-diagnostic-2026-11-20/ (parse_audit.json, scores-deepseek-flash.jsonl, ground_truth.jsonl, heuristic.jsonl)</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _scorer_by_name(diag: dict[str, Any], name: str) -> dict[str, Any]:
    scorers: list[dict[str, Any]] = diag["scorers"]
    for row in scorers:
        if row["scorer"] == name:
            return row
    raise KeyError(f"Scorer {name!r} not found in diagnostic table")


def verify_markdown_doc(
    doc_path: Path,
    repo_root: Path,
    diag: dict[str, Any],
    battle: dict[str, Any],
) -> list[tuple[str, bool, str]]:
    """Verify every cited results/ path and every cited value in docs/llm-leaf-failure.md against source files."""
    text = doc_path.read_text(encoding="utf-8")
    checks: list[tuple[str, bool, str]] = []

    # 1. Every results/... path referenced in the doc must exist.
    cited_paths = sorted(set(re.findall(r"results/[A-Za-z0-9_./-]+", text)))
    for rel in cited_paths:
        clean_rel = rel.rstrip(".,;:)")
        exists = (repo_root / clean_rel).exists()
        checks.append((f"path:{clean_rel}", exists, "exists" if exists else "MISSING"))

    # 2. Check every cited metric string appears in the doc and matches its raw source computation.
    heur = _scorer_by_name(diag, "heuristic")
    haiku = _scorer_by_name(diag, "claude-haiku-5-5")
    sonnet = _scorer_by_name(diag, "claude-sonnet-5-5")
    opus = _scorer_by_name(diag, "claude-opus-5-5")
    dflash = _scorer_by_name(diag, "deepseek-flash")
    dv4 = _scorer_by_name(diag, "deepseek-v4-pro")
    pa = battle["parse_audit"]

    expected_items: list[tuple[str, str, str]] = [
        ("nollm_b8_wins", f"{battle['nollm_b8']['wins']}/{battle['nollm_b8']['n']}", "results/pokechamp-search-2026-11-20/B8-l1-mewtwo.jsonl"),
        ("nollm_d1_pooled", f"{battle['nollm_d1_pooled']['wins']}/{battle['nollm_d1_pooled']['n']}", "5 depth-1 no-LLM jsonl runs"),
        ("arceus_d2_pooled", f"{battle['arceus_d2_pooled']['wins']}/{battle['arceus_d2_pooled']['n']:,}", "6 depth-2 no-LLM jsonl runs"),
        ("ds_chat_leaf_wins", f"{battle['ds_chat_leaf']['wins']}/{battle['ds_chat_leaf']['n']}", "results/pokechamp-ablation-2026-11-20/{attempt1,attempt2,}/leaf.jsonl"),
        ("ds_chat_leaf_cost_per_battle", f"${battle['ds_chat_cost_per_clean_watchdog']:.3f}", "results/pokechamp-ablation-2026-11-20/watchdog.log"),
        ("ds_v4pro_leaf_wins", f"{battle['ds_v4pro_leaf']['wins']}/{battle['ds_v4pro_leaf']['n']}", "results/pokechamp-leaf-models-2026-11-20/dsv4pro.jsonl"),
        ("ds_v4pro_leaf_cost_per_battle", f"${battle['ds_v4pro_leaf']['cost_per_battle_clean_usd']:.3f}", "results/pokechamp-leaf-models-2026-11-20/dsv4pro.jsonl"),
        ("diag_positions", str(diag["n_positions"]), "results/pokechamp-leaf-diagnostic-2026-11-20/positions.jsonl"),
        ("diag_singles", str(diag["n_singles"]), "results/pokechamp-leaf-diagnostic-2026-11-20/positions.jsonl"),
        ("diag_decisions", str(diag["n_decisions"]), "results/pokechamp-leaf-diagnostic-2026-11-20/positions.jsonl"),
        ("median_best_two_gap", f"{float(diag['median_best_two_gap']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/ground_truth.jsonl"),
        ("mean_best_two_gap", f"{float(diag['mean_best_two_gap']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/ground_truth.jsonl"),
        ("heur_rho_filled", f"{float(heur['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("heur_rho_strict", f"{float(heur['rho_strict']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("heur_within_pair", f"{float(heur['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("heur_min", f"{float(diag['heuristic_min']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("heur_median", f"{float(diag['heuristic_median']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("heur_max", f"{float(diag['heuristic_max']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/heuristic.jsonl"),
        ("haiku_rho_filled", f"{float(haiku['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-haiku-5-5.jsonl"),
        ("haiku_repeat_sd", f"{float(haiku['repeat_sd']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-haiku-5-5.jsonl"),
        ("haiku_within_pair", f"{float(haiku['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-haiku-5-5.jsonl"),
        ("sonnet_rho_filled", f"{float(sonnet['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-sonnet-5-5.jsonl"),
        ("sonnet_repeat_sd", f"{float(sonnet['repeat_sd']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-sonnet-5-5.jsonl"),
        ("sonnet_within_pair", f"{float(sonnet['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-sonnet-5-5.jsonl"),
        ("opus_rho_filled", f"{float(opus['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-opus-5-5.jsonl"),
        ("opus_repeat_sd", f"{float(opus['repeat_sd']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-opus-5-5.jsonl"),
        ("opus_within_pair", f"{float(opus['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-claude-opus-5-5.jsonl"),
        ("dflash_rho_filled", f"{float(dflash['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-flash.jsonl"),
        ("dflash_repeat_sd", f"{float(dflash['repeat_sd']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-flash.jsonl"),
        ("dflash_within_pair", f"{float(dflash['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-flash.jsonl"),
        ("dflash_parse_failures", str(int(dflash["parse_failures"])), "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-flash.jsonl"),
        ("dv4_rho_filled", f"{float(dv4['rho_filled']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-v4-pro.jsonl"),
        ("dv4_repeat_sd", f"{float(dv4['repeat_sd']):.1f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-v4-pro.jsonl"),
        ("dv4_within_pair", f"{float(dv4['within_pair_corr']):.2f}", "results/pokechamp-leaf-diagnostic-2026-11-20/scores-deepseek-v4-pro.jsonl"),
        ("parse_audit_rows", f"{int(pa['rows']):,}", "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_mean", f"{float(pa['mean']):.3f}", "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_sd", f"{float(pa['sd']):.3f}", "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_30_70", f"{float(pa['share_30_70']) * 100:.1f}%", "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_45_60", f"{float(pa['share_45_60']) * 100:.1f}%", "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_regex_fail", str(int(pa["regex_fail_silent_0.5"])), "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("parse_audit_non_int", str(int(pa["non_integer_text"])), "results/pokechamp-leaf-diagnostic-2026-11-20/parse_audit.json"),
        ("cal_exact_tie_rate", f"{float(battle['cal_exact_tie_rate']) * 100:.1f}%", "results/pokechamp-tiebreak-2026-11-21/calibration/llm/tiebreak-decisions.jsonl"),
        ("cal_exact_ties_frac", f"{battle['cal_exact_ties']}/{battle['cal_decisions']}", "results/pokechamp-tiebreak-2026-11-21/calibration/llm/tiebreak-decisions.jsonl"),
        ("pre122_tie_pct", f"{battle['pre122_tie_pct']}%", "docs/showdown-baselines.md"),
        ("pre122_tie_counts", f"{battle['pre122_tie_num']:,} of {battle['pre122_tie_den']:,}", "docs/showdown-baselines.md"),
        ("post122_tie_pct", f"{battle['post122_tie_pct']}%", "docs/showdown-baselines.md"),
        ("haiku_tb_wins", f"{battle['haiku_tb']['wins']}/{battle['haiku_tb']['n']}", "results/pokechamp-tiebreak-2026-11-21/tiebreak.jsonl"),
        ("haiku_tb_ctrl", f"{battle['haiku_tb_ctrl']['wins']}/{battle['haiku_tb_ctrl']['n']}", "results/pokechamp-tiebreak-2026-11-21/control.jsonl"),
        ("opus_tb_wins", f"{battle['opus_tb']['wins']}/{battle['opus_tb']['n']}", "results/pokechamp-tiebreak-opus-2026-11-25/tiebreak.jsonl"),
        ("opus_tb_ctrl_first17", f"{battle['opus_tb_ctrl_first17']}/17", "results/pokechamp-tiebreak-opus-2026-11-25/control.jsonl"),
        ("opus_tb_ctrl_all", f"{battle['opus_tb_ctrl']['wins']}/{battle['opus_tb_ctrl']['n']}", "results/pokechamp-tiebreak-opus-2026-11-25/control.jsonl"),
        (
            "eval_heur_repeat",
            f"{battle['eval_heur']['evaluate:repeat noise'][0]}/{battle['eval_heur']['evaluate:repeat noise'][1]}",
            "results/pokechamp-evals-2026-12-05/cases.jsonl",
        ),
        (
            "eval_codex_repeat",
            f"{battle['eval_codex']['evaluate:repeat noise'][0]}/{battle['eval_codex']['evaluate:repeat noise'][1]}",
            "results/pokechamp-evals-2026-12-06-codex/cases.jsonl",
        ),
        (
            "eval_heur_order",
            f"{battle['eval_heur']['evaluate:within-pair order'][0]}/{battle['eval_heur']['evaluate:within-pair order'][1]}",
            "results/pokechamp-evals-2026-12-05/cases.jsonl",
        ),
        (
            "eval_codex_order",
            f"{battle['eval_codex']['evaluate:within-pair order'][0]}/{battle['eval_codex']['evaluate:within-pair order'][1]}",
            "results/pokechamp-evals-2026-12-06-codex/cases.jsonl",
        ),
    ]

    for label, expected, source in expected_items:
        found = expected in text
        checks.append((label, found, f"{expected} (source: {source})" if found else f"MISMATCH expected {expected!r} from {source}"))

    return checks


def format_diagnostic_table(diag: dict[str, Any]) -> str:
    header = "| scorer | rho vs filled truth | rho vs strict | repeat SD (pts) | 8-sim spread | within-pair corr | parse fails | diag cost |"
    sep = "|---|---|---|---|---|---|---|---|"
    rows = [header, sep]
    for r in diag["scorers"]:
        rho_f = "n/a" if r["rho_filled"] is None else f"{float(r['rho_filled']):.2f}"
        rho_s = "n/a" if r["rho_strict"] is None else f"{float(r['rho_strict']):.2f}"
        rsd = "0.0" if r["scorer"] == "heuristic" else ("n/a" if r["repeat_sd"] is None else f"{float(r['repeat_sd']):.1f}")
        sp = "n/a" if r["spread_8sims"] is None else f"{float(r['spread_8sims']):.2f}"
        wp = "n/a" if r["within_pair_corr"] is None else f"{float(r['within_pair_corr']):.2f}"
        cost = "$0" if r["scorer"] == "heuristic" else f"${float(r['diag_cost_usd']):.3f}"
        rows.append(f"| {r['scorer']} | {rho_f} | {rho_s} | {rsd} | {sp} | {wp} | {r['parse_failures']} | {cost} |")
    return "\n".join(rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate SVG figures and verify numbers for docs/llm-leaf-failure.md.")
    parser.add_argument("--diag-dir", type=Path, default=DIAG_DIR)
    parser.add_argument("--fig-dir", type=Path, default=DEFAULT_FIG_DIR)
    parser.add_argument("--doc", type=Path, default=DEFAULT_DOC)
    args = parser.parse_args(argv)

    diag = build_diagnostic_table(args.diag_dir)
    battle = collect_battle_stats(REPO_ROOT)

    args.fig_dir.mkdir(parents=True, exist_ok=True)
    fig1 = args.fig_dir / "leaf_noise_vs_gap.svg"
    fig2 = args.fig_dir / "leaf_score_distribution.svg"
    fig1.write_text(render_noise_vs_gap_svg(diag), encoding="utf-8")
    fig2.write_text(render_score_distribution_svg(diag, battle["parse_audit"]), encoding="utf-8")

    print(format_diagnostic_table(diag))
    print(
        f"\nBest-two gap (filled truth, {diag['n_decisions']} decisions): "
        f"median {float(diag['median_best_two_gap']):.1f} pts, mean {float(diag['mean_best_two_gap']):.1f} pts"
    )
    print(f"Wrote {fig1.relative_to(REPO_ROOT)}")
    print(f"Wrote {fig2.relative_to(REPO_ROOT)}")

    if args.doc.exists():
        print(f"\nChecking {args.doc.relative_to(REPO_ROOT)}:")
        results = verify_markdown_doc(args.doc, REPO_ROOT, diag, battle)
        failures = 0
        for label, ok, detail in results:
            status = "OK" if ok else "MISMATCH"
            if not ok:
                failures += 1
            print(f"  {status:8s} {label}: {detail}")
        if failures:
            print(f"\n{failures} verification check(s) failed.", file=sys.stderr)
            return 1
        print(f"\nAll {len(results)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
