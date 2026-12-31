"""Generate statistical summaries and publication-quality figures for the 2x2 PPO ablation.

Reads training metrics, paired Showdown evaluation JSONLs, and head-to-head JSONLs from
``results/tinypolicy-ppo-shaped-critic/``, prints pooled paired Wilson & McNemar statistics plus 2x2 factorial
main effects and interactions, and writes themed SVG figures (with Qualia sidecars) plus PNG inspection previews.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arena.paired import compare, mcnemar_p, read_scores
from arena.stats import wilson_interval

try:
    import qualia
    from qualia import colors as qcolors
    HAS_QUALIA = True
except ImportError:
    HAS_QUALIA = False
    qcolors = None

ARM_ORDER = ["sparse-shared", "sparse-separate", "shaped-shared", "shaped-separate"]
ARM_LABELS = {
    "sparse-shared": "Sparse + Shared Critic",
    "sparse-separate": "Sparse + Separate Critic",
    "shaped-shared": "Shaped + Shared Critic",
    "shaped-separate": "Shaped + Separate Critic",
}
ARM_SHORT = {
    "sparse-shared": "Sparse\nShared",
    "sparse-separate": "Sparse\nSeparate",
    "shaped-shared": "Shaped\nShared",
    "shaped-separate": "Shaped\nSeparate",
}
OPP_ORDER = ["random", "max-power", "v0-heuristic", "v1-search"]
OPP_LABELS = {
    "random": "Magikarp\n(Random)",
    "max-power": "Rampardos\n(MaxPower)",
    "v0-heuristic": "Alakazam\n(Heuristic)",
    "v1-search": "Mewtwo*\n(Held-Out Search)",
}

if HAS_QUALIA and qcolors is not None:
    ARM_COLORS = {
        "sparse-shared": qcolors.theme_gray,
        "sparse-separate": qcolors.theme_purple,
        "shaped-shared": qcolors.theme_orange,
        "shaped-separate": qcolors.theme_blue,
    }
    BASELINE_COLOR = qcolors.theme_green
else:
    ARM_COLORS = {
        "sparse-shared": "#6c757d",
        "sparse-separate": "#7b2cbf",
        "shaped-shared": "#e76f51",
        "shaped-separate": "#1d70b8",
    }
    BASELINE_COLOR = "#2a9d8f"

ARM_LINESTYLES = {
    "sparse-shared": "--",
    "sparse-separate": ":",
    "shaped-shared": "-.",
    "shaped-separate": "-",
}
ARM_MARKERS = {
    "sparse-shared": "s",
    "sparse-separate": "^",
    "shaped-shared": "D",
    "shaped-separate": "o",
}


def save_both(fig: plt.Figure, out_dir: Path, stem: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_path = out_dir / f"{stem}.svg"
    png_path = out_dir / f"{stem}.png"
    if HAS_QUALIA:
        qualia.style(fig)
        qualia.save_figure(fig, str(svg_path))
    else:
        fig.savefig(svg_path, bbox_inches="tight")
    fig.savefig(png_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    print(f"[FIG] Saved {svg_path} and {png_path}", flush=True)


def load_curves(results_dir: Path, seeds: Sequence[int]) -> pd.DataFrame:
    rows = []
    for arm in ARM_ORDER:
        for s in seeds:
            mf = results_dir / "train" / f"{arm}-seed{s}-metrics.jsonl"
            if not mf.exists():
                continue
            cum = 0
            for line in mf.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                d = json.loads(line)
                cum += int(d.get("battles", 0))
                by = d.get("by_opponent", {})
                rows.append({
                    "arm": arm,
                    "seed": s,
                    "iteration": int(d["iteration"]),
                    "cum_battles": cum,
                    "overall_score": float(d.get("score", np.nan)) * 100.0,
                    "random_score": float(by["random"]["score"]) * 100.0 if "random" in by else np.nan,
                    "max_power_score": float(by["max-power"]["score"]) * 100.0 if "max-power" in by else np.nan,
                    "alakazam_score": float(by["v0-heuristic"]["score"]) * 100.0 if "v0-heuristic" in by else np.nan,
                    "selfplay_score": float(by["ckpt"]["score"]) * 100.0 if "ckpt" in by else np.nan,
                    "entropy": float(d.get("entropy", np.nan)),
                    "explained_var": float(d.get("explained_var", np.nan)),
                    "value_loss": float(d.get("value", np.nan)),
                    "approx_kl": float(d.get("approx_kl", np.nan)),
                    "battles_per_min": float(d.get("battles_per_min", np.nan)),
                })
    return pd.DataFrame(rows)


def plot_learning_curves(df: pd.DataFrame, fig_dir: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.1), constrained_layout=True)
    panels = [
        ("random_score", "Rollout Win Rate vs Magikarp", "Win Rate (%)", (0, 100)),
        ("max_power_score", "Rollout Win Rate vs Rampardos", "Win Rate (%)", (0, 100)),
        ("entropy", "Policy Entropy (Natural Log)", "Entropy (nats)", (0, 2.0)),
    ]
    for ax, (col, title, ylabel, ylim) in zip(axes, panels):
        for arm in ARM_ORDER:
            sub = df[df["arm"] == arm]
            if sub.empty:
                continue
            # Smooth each seed gently with rolling window=5 before aggregating across seeds
            smoothed = []
            for s, grp in sub.groupby("seed"):
                g = grp.sort_values("cum_battles").copy()
                g[col] = g[col].rolling(5, min_periods=1).mean()
                smoothed.append(g[["cum_battles", col]])
            merged = pd.concat(smoothed, ignore_index=True)
            agg = merged.groupby("cum_battles")[col].agg(["mean", "min", "max", "count"]).reset_index()
            x = agg["cum_battles"].to_numpy()
            y = agg["mean"].to_numpy()
            ax.plot(
                x, y,
                label=ARM_LABELS[arm],
                color=ARM_COLORS[arm],
                linestyle=ARM_LINESTYLES[arm],
                linewidth=2.0,
            )
            if (agg["count"] > 1).any():
                ax.fill_between(
                    x, agg["min"].to_numpy(), agg["max"].to_numpy(),
                    color=ARM_COLORS[arm], alpha=0.14, linewidth=0,
                )
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_xlabel("Training Battles (Cumulative)", fontsize=10)
        ax.set_ylabel(ylabel, fontsize=10)
        ax.set_xlim(left=0)
        ax.set_ylim(*ylim)
        ax.grid(True, alpha=0.25, linestyle=":")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 1.11), ncol=4, frameon=False, fontsize=9.5)
    save_both(fig, fig_dir, "learning_curves")


def load_eval_table(results_dir: Path, seeds: Sequence[int]) -> pd.DataFrame:
    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    df = pd.DataFrame(summary["eval_rows"])
    return df[(df["is_baseline"]) | (df["seed_idx"].isin(seeds))].copy()


def plot_eval_comparison(eval_df: pd.DataFrame, fig_dir: Path) -> None:
    fig, ax = plt.subplots(figsize=(10.5, 4.8), constrained_layout=True)
    x = np.arange(len(OPP_ORDER))
    width = 0.18
    offsets = np.linspace(-1.5 * width, 1.5 * width, len(ARM_ORDER))

    for i, arm in enumerate(ARM_ORDER):
        means, err_lo, err_hi = [], [], []
        seed_pts: List[List[float]] = []
        for opp in OPP_ORDER:
            sub = eval_df[(eval_df["arm"] == arm) & (eval_df["opponent"] == opp)]
            wins = int(sub["wins"].sum())
            draws = int(sub["draws"].sum())
            n = int(sub["matches"].sum())
            rate = (wins + 0.5 * draws) / n if n > 0 else 0.0
            lo, hi = wilson_interval(round(wins + 0.5 * draws), n) if n > 0 else (0.0, 0.0)
            means.append(rate * 100.0)
            err_lo.append(max(0.0, (rate - lo) * 100.0))
            err_hi.append(max(0.0, (hi - rate) * 100.0))
            seed_pts.append((sub["win_rate"].to_numpy() * 100.0).tolist())

        bars = ax.bar(
            x + offsets[i], means, width=width * 0.86,
            label=ARM_LABELS[arm],
            color=ARM_COLORS[arm],
            alpha=0.88,
            yerr=[err_lo, err_hi],
            capsize=3,
            error_kw={"elinewidth": 1.1, "ecolor": "#222222"},
            zorder=3,
        )
        # Overlay individual seed dots
        for j, pts in enumerate(seed_pts):
            jitter = np.linspace(-width * 0.16, width * 0.16, len(pts)) if len(pts) > 1 else [0.0]
            ax.scatter(
                [x[j] + offsets[i] + jj for jj in jitter],
                pts,
                color="#111111",
                s=15,
                zorder=5,
                alpha=0.75,
            )
        for j, (bar, val, hi_e) in enumerate(zip(bars, means, err_hi)):
            max_dot = max(seed_pts[j]) if seed_pts[j] else val
            y_label = min(103.0, max(val + hi_e, max_dot) + 2.3)
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                y_label,
                f"{val:.0f}%",
                ha="center", va="bottom", fontsize=7.8,
            )

    # Plot Alakazam heuristic baseline reference markers where measured
    base_sub = eval_df[eval_df["arm"] == "baseline-v0-heuristic"]
    for j, opp in enumerate(OPP_ORDER):
        row = base_sub[base_sub["opponent"] == opp]
        if not row.empty:
            br = float(row["win_rate"].iloc[0]) * 100.0
            ax.hlines(
                br, x[j] - 0.39, x[j] + 0.39,
                colors=BASELINE_COLOR, linestyles="--", linewidth=1.8, zorder=4,
                label="Alakazam Baseline" if j == 0 else None,
            )

    ax.set_xticks(x)
    ax.set_xticklabels([OPP_LABELS[o] for o in OPP_ORDER], fontsize=10)
    ax.set_ylabel("Greedy Win Rate (%, Pooled 95% Wilson CI)", fontsize=10.5)
    ax.set_title("Paired Showdown Evaluation Across 2x2 PPO Ablation (*Held-Out Opponent)", fontsize=11.5, fontweight="bold")
    ax.set_ylim(0, 110)
    ax.grid(True, axis="y", alpha=0.25, linestyle=":")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper right", frameon=True, framealpha=0.92, fontsize=8.8)
    save_both(fig, fig_dir, "eval_comparison")


def plot_factorial_and_h2h(eval_df: pd.DataFrame, results_dir: Path, seeds: Sequence[int], fig_dir: Path) -> None:
    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    h2h_df = pd.DataFrame(summary.get("h2h_rows", []))
    h2h_df = h2h_df[h2h_df["seed_idx"].isin(seeds)] if not h2h_df.empty else h2h_df

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 4.4), constrained_layout=True)

    # Panel 1: 2x2 Factorial interaction on Magikarp, Rampardos & Alakazam
    xs = [0, 1]  # Sparse, Shaped
    opp_specs = [
        ("random", "^", "vs Magikarp", BASELINE_COLOR),
        ("max-power", "o", "vs Rampardos", ARM_COLORS["shaped-separate"]),
        ("v0-heuristic", "s", "vs Alakazam", ARM_COLORS["shaped-shared"]),
    ]
    for opp, marker, ls_tag, col in opp_specs:
        for critic, ls, alpha in [("shared", "--", 0.80), ("separate", "-", 1.0)]:
            ys, los, his = [], [], []
            for rew in ["sparse", "shaped"]:
                arm = f"{rew}-{critic}"
                sub = eval_df[(eval_df["arm"] == arm) & (eval_df["opponent"] == opp)]
                wins = int(sub["wins"].sum())
                draws = int(sub["draws"].sum())
                n = int(sub["matches"].sum())
                r = (wins + 0.5 * draws) / n if n > 0 else 0.0
                lo, hi = wilson_interval(round(wins + 0.5 * draws), n) if n > 0 else (0.0, 0.0)
                ys.append(r * 100.0)
                los.append(max(0.0, (r - lo) * 100.0))
                his.append(max(0.0, (hi - r) * 100.0))
            ax1.errorbar(
                xs, ys, yerr=[los, his],
                marker=marker, linestyle=ls, linewidth=2.1, markersize=6.5, capsize=4,
                color=col, alpha=alpha,
                label=f"{ls_tag} ({critic.capitalize()})",
            )
    ax1.set_xticks(xs)
    ax1.set_xticklabels(["Sparse Outcome\n(+1 / 0 / -1)", "Potential-Based\nShaped Reward"], fontsize=10)
    ax1.set_xlim(-0.3, 1.3)
    ax1.set_ylim(0, 100)
    ax1.set_ylabel("Pooled Win Rate (%, 95% Wilson CI)", fontsize=10)
    ax1.set_title("2x2 Factorial Effect: Reward Shaping x Critic Trunk", fontsize=10.5, fontweight="bold")
    ax1.grid(True, axis="y", alpha=0.25, linestyle=":")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(loc="center right", bbox_to_anchor=(0.99, 0.53), ncol=1, fontsize=8.0, frameon=True, framealpha=0.92)

    # Panel 2: Head-to-Head win rate matrix (row vs column)
    mat = np.full((4, 4), 50.0)
    ann = [["" for _ in range(4)] for _ in range(4)]
    for i in range(4):
        ann[i][i] = "—"
    if not h2h_df.empty:
        for _, row in h2h_df.groupby(["arm_a", "arm_b"], as_index=False).agg(
            wins_a=("wins_a", "sum"), draws=("draws", "sum"), matches=("matches", "sum")
        ).iterrows():
            i = ARM_ORDER.index(row["arm_a"])
            j = ARM_ORDER.index(row["arm_b"])
            n = int(row["matches"])
            score_a = row["wins_a"] + 0.5 * row["draws"]
            p_a = 100.0 * score_a / n
            p_b = 100.0 - p_a
            mat[i, j] = p_a
            mat[j, i] = p_b
            ann[i][j] = f"{p_a:.1f}%\n({int(round(score_a))}/{n})"
            ann[j][i] = f"{p_b:.1f}%\n({n - int(round(score_a))}/{n})"

    cmap = qcolors.theme_red_blue_diverging.matplotlib() if (HAS_QUALIA and qcolors is not None) else plt.cm.RdBu
    im = ax2.imshow(mat, cmap=cmap, vmin=0, vmax=100, aspect="auto")
    for i in range(4):
        for j in range(4):
            val = mat[i, j]
            txt_col = "white" if (i != j and (val < 18 or val > 82)) else "#111111"
            ax2.text(j, i, ann[i][j], ha="center", va="center", fontsize=8.5, color=txt_col, fontweight="bold" if i != j else "normal")
    ax2.set_xticks(range(4))
    ax2.set_yticks(range(4))
    ax2.set_xticklabels([ARM_SHORT[a] for a in ARM_ORDER], fontsize=9)
    ax2.set_yticklabels([ARM_SHORT[a] for a in ARM_ORDER], fontsize=9)
    ax2.set_xlabel("Opponent Arm", fontsize=10)
    ax2.set_ylabel("Row Arm (Win Rate %)", fontsize=10)
    ax2.set_title("Head-to-Head Pooled Win Rate (Row vs Column)", fontsize=10.5, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax2, fraction=0.046, pad=0.04)
    cbar.set_label("Row Win Rate (%)", fontsize=9)

    save_both(fig, fig_dir, "factorial_and_h2h")


def print_statistics(eval_df: pd.DataFrame, results_dir: Path, seeds: Sequence[int]) -> Dict[str, Any]:
    report: Dict[str, Any] = {"pooled_eval": {}, "paired_vs_sparse_shared": {}, "factorial_effects": {}}
    print("\n================ POOLED EVALUATION SUMMARY ================")
    for opp in OPP_ORDER:
        report["pooled_eval"][opp] = {}
        print(f"\nOpponent: {opp}")
        for arm in ["baseline-random", "baseline-max-power", "baseline-v0-heuristic", *ARM_ORDER]:
            sub = eval_df[(eval_df["arm"] == arm) & (eval_df["opponent"] == opp)]
            if sub.empty:
                continue
            wins = int(sub["wins"].sum())
            draws = int(sub["draws"].sum())
            n = int(sub["matches"].sum())
            rate = (wins + 0.5 * draws) / n
            lo, hi = wilson_interval(round(wins + 0.5 * draws), n)
            per_seed = [round(100.0 * r, 1) for r in sub.sort_values("seed_idx")["win_rate"].tolist()]
            sd = float(np.std(sub["win_rate"].to_numpy() * 100.0, ddof=1)) if len(sub) > 1 else 0.0
            report["pooled_eval"][opp][arm] = {
                "wins": wins, "draws": draws, "matches": n,
                "win_rate_pct": round(100.0 * rate, 2),
                "wilson_low_pct": round(100.0 * lo, 2),
                "wilson_high_pct": round(100.0 * hi, 2),
                "per_seed_pct": per_seed,
                "seed_sd_pct": round(sd, 2),
                "avg_latency_ms": round(float(sub["avg_latency_ms"].mean()), 3),
                "fallbacks_c": int(sub["challenger_fallbacks"].sum()),
                "fallbacks_b": int(sub["benchmark_fallbacks"].sum()),
            }
            print(f"  {arm:24s}: {wins:3d}/{n:3d} ({100*rate:5.1f}%, 95% {100*lo:5.1f}%-{100*hi:5.1f}%) "
                  f"seeds={per_seed} (sd={sd:.1f}pp) lat={sub['avg_latency_ms'].mean():.2f}ms")

    print("\n================ POOLED PAIRED COMPARISONS (McNemar) ================")
    eval_dir = results_dir / "eval"
    pairs = [
        ("shaped-separate", "sparse-shared"),
        ("shaped-shared", "sparse-shared"),
        ("sparse-separate", "sparse-shared"),
        ("shaped-separate", "shaped-shared"),
        ("shaped-separate", "sparse-separate"),
    ]
    for opp in OPP_ORDER:
        report["paired_vs_sparse_shared"][opp] = {}
        print(f"\nOpponent: {opp}")
        for a, b in pairs:
            a_only = b_only = total = 0
            sum_a = sum_b = 0.0
            for s in seeds:
                fa = eval_dir / f"{a}-seed{s}-vs-{opp}.jsonl"
                fb = eval_dir / f"{b}-seed{s}-vs-{opp}.jsonl"
                if fa.exists() and fb.exists():
                    r = compare(read_scores(fa), read_scores(fb))
                    a_only += r.a_only
                    b_only += r.b_only
                    total += r.n
                    sum_a += r.score_a
                    sum_b += r.score_b
            if total > 0:
                diff = 100.0 * (sum_a - sum_b) / total
                p = mcnemar_p(a_only, b_only)
                report["paired_vs_sparse_shared"][opp][f"{a}_vs_{b}"] = {
                    "n": total, "diff_pp": round(diff, 2), "a_only": a_only, "b_only": b_only, "mcnemar_p": p,
                }
                print(f"  {a:16s} - {b:16s}: {diff:+6.2f} pp (A-only={a_only:3d}, B-only={b_only:3d}, n={total}, p={p:.3g})")

    print("\n================ 2x2 FACTORIAL MAIN EFFECTS & INTERACTION ================")
    for opp in OPP_ORDER:
        rates = {}
        for arm in ARM_ORDER:
            if arm in report["pooled_eval"][opp]:
                rates[arm] = report["pooled_eval"][opp][arm]["win_rate_pct"]
        if len(rates) == 4:
            shaping_eff = 0.5 * ((rates["shaped-shared"] - rates["sparse-shared"]) +
                                 (rates["shaped-separate"] - rates["sparse-separate"]))
            critic_eff = 0.5 * ((rates["sparse-separate"] - rates["sparse-shared"]) +
                                (rates["shaped-separate"] - rates["shaped-shared"]))
            interaction = (rates["shaped-separate"] - rates["shaped-shared"]) - (
                rates["sparse-separate"] - rates["sparse-shared"]
            )
            report["factorial_effects"][opp] = {
                "shaping_main_pp": round(shaping_eff, 2),
                "critic_main_pp": round(critic_eff, 2),
                "interaction_pp": round(interaction, 2),
            }
            print(f"  {opp:13s}: Shaping main = {shaping_eff:+6.2f} pp | Critic main = {critic_eff:+6.2f} pp | Interaction = {interaction:+6.2f} pp")

    print("\n================ H2H POOLED SUMMARY (INCLUDING DRAWS & TURNS) ================")
    summary = json.loads((results_dir / "summary.json").read_text(encoding="utf-8"))
    h2h_df = pd.DataFrame(summary.get("h2h_rows", []))
    report["h2h_pooled"] = {}
    if not h2h_df.empty:
        h2h_df = h2h_df[h2h_df["seed_idx"].isin(seeds)]
        for (a, b), grp in h2h_df.groupby(["arm_a", "arm_b"]):
            n = int(grp["matches"].sum())
            wa = int(grp["wins_a"].sum())
            la = int(grp["losses_a"].sum())
            dr = int(grp["draws"].sum())
            score = wa + 0.5 * dr
            lo, hi = wilson_interval(round(score), n)
            turns = float((grp["avg_turns"] * grp["matches"]).sum() / n)
            key = f"{a}_vs_{b}"
            report["h2h_pooled"][key] = {
                "matches": n, "wins_a": wa, "losses_a": la, "draws": dr,
                "win_rate_a_pct": round(100.0 * score / n, 2),
                "wilson_low_pct": round(100.0 * lo, 2),
                "wilson_high_pct": round(100.0 * hi, 2),
                "avg_turns": round(turns, 1),
            }
            print(f"  {a:16s} vs {b:16s}: {score:5.1f}/{n} ({100*score/n:5.1f}%, 95% {100*lo:5.1f}%-{100*hi:5.1f}%) "
                  f"W/L/D={wa}/{la}/{dr}, avg_turns={turns:.1f}")

    (results_dir / "analysis_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Analyze and plot 2x2 PPO ablation results.")
    p.add_argument("--results-dir", type=Path, default=ROOT / "results" / "tinypolicy-ppo-shaped-critic")
    p.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    args = p.parse_args(argv)

    fig_dir = args.results_dir / "figures"
    curves_df = load_curves(args.results_dir, args.seeds)
    eval_df = load_eval_table(args.results_dir, args.seeds)
    print_statistics(eval_df, args.results_dir, args.seeds)
    plot_learning_curves(curves_df, fig_dir)
    plot_eval_comparison(eval_df, fig_dir)
    plot_factorial_and_h2h(eval_df, args.results_dir, args.seeds, fig_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
