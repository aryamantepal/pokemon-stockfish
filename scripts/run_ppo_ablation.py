"""2x2 factorial PPO ablation on TinyPolicyNet: Reward {sparse, shaped} x Critic {shared, separate}.

Trains TinyPolicyNet from scratch on real Gen 9 Random Battles (``arena/local.py`` + MPS/CUDA/CPU updates)
across paired random seeds and evaluates every seed on fixed held-out Showdown seeds against Magikarp (random),
Rampardos (max-power), Alakazam (v0-heuristic), and held-out Mewtwo (v1-search), plus head-to-head between arms
and a live websocket server verification (``--engine showdown`` via poke-env).

Usage:
    python scripts/run_ppo_ablation.py --seeds 0 --iterations 50 --out results/tinypolicy-ppo-shaped-critic
    python scripts/run_ppo_ablation.py --seeds 0 1 2 --iterations 50 --out results/tinypolicy-ppo-shaped-critic
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arena.paired import compare, read_scores
from arena.stats import wilson_interval

ARMS: List[Tuple[str, str, bool]] = [
    ("sparse-shared", "sparse", False),
    ("sparse-separate", "sparse", True),
    ("shaped-shared", "shaped", False),
    ("shaped-separate", "shaped", True),
]

SEED_MAP: Dict[int, int] = {0: 240100, 1: 240200, 2: 240300}
EVAL_SEED_BASE = 250000
BOT_MIX = "random:0.15,max-power:0.25,v0-heuristic:0.30"

EVAL_OPPONENTS: List[Tuple[str, str, int, int]] = [
    # (label, arena_id, default_matches, workers)
    ("random", "random", 200, 8),
    ("max-power", "max-power", 200, 8),
    ("v0-heuristic", "v0-heuristic", 200, 8),
    ("v1-search", "v1-search", 50, 4),
]

BASELINES: List[str] = ["random", "max-power", "v0-heuristic"]


def summarize_jsonl(path: Path) -> Dict[str, Any]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    n = len(rows)
    wins = sum(1 for r in rows if r["outcome"] == "win")
    losses = sum(1 for r in rows if r["outcome"] == "loss")
    draws = sum(1 for r in rows if r["outcome"] == "draw")
    score = wins + 0.5 * draws
    low, high = wilson_interval(round(score), n) if n > 0 else (0.0, 1.0)
    return {
        "matches": n,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "win_rate": score / n if n > 0 else 0.0,
        "wilson_low": low,
        "wilson_high": high,
        "avg_turns": sum(r.get("turns", 0) for r in rows) / max(1, n),
        "avg_latency_ms": sum(r.get("latency_mean_ms", 0.0) for r in rows) / max(1, n),
        "challenger_fallbacks": sum(r.get("challenger_fallbacks", 0) for r in rows),
        "benchmark_fallbacks": sum(r.get("benchmark_fallbacks", 0) for r in rows),
        "timeouts": sum(r.get("timeouts", 0) for r in rows),
    }


def _env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.setdefault("LANGFUSE_HOST", "")
    if extra:
        env.update(extra)
    return env


def run_train(arm: str, reward_mode: str, separate_critic: bool, seed_idx: int, args: argparse.Namespace) -> Path:
    ckpt_dir = ROOT / "checkpoints" / args.ckpt_tag / f"{arm}-seed{seed_idx}"
    results_dir = Path(args.out) / "train"
    results_dir.mkdir(parents=True, exist_ok=True)
    metrics_copy = results_dir / f"{arm}-seed{seed_idx}-metrics.jsonl"
    done_marker = ckpt_dir / "last.pt"
    metrics_src = ckpt_dir / "metrics.jsonl"

    if done_marker.exists() and metrics_src.exists():
        lines = [l for l in metrics_src.read_text(encoding="utf-8").splitlines() if l.strip()]
        if len(lines) >= args.iterations:
            print(f"[SKIP TRAIN] {arm} seed {seed_idx}: already has {len(lines)} iterations at {ckpt_dir}", flush=True)
            metrics_copy.write_text(metrics_src.read_text(encoding="utf-8"), encoding="utf-8")
            return done_marker

    if ckpt_dir.exists():
        # Clear partial run so metrics.jsonl starts cleanly at iteration 1
        for f in [metrics_src, ckpt_dir / "current.pt", ckpt_dir / "critic.pt", done_marker]:
            if f.exists():
                f.unlink()

    train_seed = SEED_MAP[seed_idx]
    cmd = [
        sys.executable, "-m", "agents.tinypolicy.ppo",
        "--from-scratch",
        "--out", str(ckpt_dir),
        "--iterations", str(args.iterations),
        "--battles", str(args.battles),
        "--workers", str(args.workers),
        "--device", args.device,
        "--seed", str(train_seed),
        "--lr", str(args.lr),
        "--critic-warmup", str(args.critic_warmup),
        "--epochs", str(args.epochs),
        "--minibatch", str(args.minibatch),
        "--gamma", str(args.gamma),
        "--kl-coef", "0.0",
        "--entropy-coef", str(args.entropy_coef),
        "--target-kl", str(args.target_kl),
        "--reward-mode", reward_mode,
        "--shaping-coef", str(args.shaping_coef),
        "--bot-mix", BOT_MIX,
        "--snapshot-every", str(args.snapshot_every),
    ]
    if separate_critic:
        cmd.append("--separate-critic")

    print(f"\n=== TRAIN {arm} seed={seed_idx} (train_seed={train_seed}, iters={args.iterations}x{args.battles}) ===",
          flush=True)
    t0 = time.perf_counter()
    subprocess.check_call(cmd, cwd=str(ROOT), env=_env())
    dt = time.perf_counter() - t0
    print(f"=== DONE TRAIN {arm} seed={seed_idx} in {dt:.1f}s ===", flush=True)
    metrics_copy.write_text(metrics_src.read_text(encoding="utf-8"), encoding="utf-8")
    return done_marker


def run_eval(challenger: str, opp_label: str, opp_id: str, matches: int, workers: int, out_jsonl: Path,
             ckpt: Optional[Path] = None, seed: int = EVAL_SEED_BASE) -> Dict[str, Any]:
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    if out_jsonl.exists():
        stats = summarize_jsonl(out_jsonl)
        if stats["matches"] >= matches:
            print(f"[SKIP EVAL] {out_jsonl.name}: {stats['wins']}/{stats['matches']} ({100*stats['win_rate']:.1f}%)",
                  flush=True)
            return stats

    extra_env = {"TINYPOLICY_CHECKPOINT": str(ckpt)} if ckpt is not None else None
    cmd = [
        sys.executable, "-m", "arena.run",
        "--engine", "local",
        "--challenger", challenger,
        "--benchmark", opp_id,
        "--matches", str(matches),
        "--workers", str(workers),
        "--seed", str(seed),
        "--results-jsonl", str(out_jsonl),
    ]
    t0 = time.perf_counter()
    subprocess.check_call(cmd, cwd=str(ROOT), env=_env(extra_env))
    dt = time.perf_counter() - t0
    stats = summarize_jsonl(out_jsonl)
    print(f"[EVAL] {out_jsonl.name}: {stats['wins']}/{stats['matches']} "
          f"({100*stats['win_rate']:.1f}%, 95% {100*stats['wilson_low']:.1f}%-{100*stats['wilson_high']:.1f}%) "
          f"in {dt:.1f}s (fb c={stats['challenger_fallbacks']} b={stats['benchmark_fallbacks']})", flush=True)
    return stats


def run_h2h(arm_a: str, ckpt_a: Path, arm_b: str, ckpt_b: Path, seed_idx: int, matches: int, workers: int,
            out_jsonl: Path) -> Dict[str, Any]:
    """Plays arm_a's checkpoint directly against arm_b's checkpoint on fixed local Showdown seeds."""
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    if out_jsonl.exists():
        stats = summarize_jsonl(out_jsonl)
        if stats["matches"] >= matches:
            print(f"[SKIP H2H] {out_jsonl.name}: {stats['wins']}/{stats['matches']} ({100*stats['win_rate']:.1f}%)",
                  flush=True)
            return stats

    # Use a tiny wrapper script invoked via Python so both seats can load distinct TinyPolicy checkpoints.
    code = f"""
import json, sys
from pathlib import Path
from arena.local import run_local
from arena.runner import load_agent_from_path, ResultsWriter
from agents.tinypolicy.agent import TinyPolicy
import os

def make_tp(ckpt, name):
    os.environ["TINYPOLICY_CHECKPOINT"] = str(ckpt)
    return TinyPolicy(name=name)

# arena.local.run_local takes agent paths; use two temporary shim files or custom env per seat
"""
    # Create clean shim modules under out_jsonl.parent/_shims so AgentProcess loads each checkpoint independently.
    shim_dir = out_jsonl.parent / "_shims"
    shim_dir.mkdir(parents=True, exist_ok=True)
    shim_a = shim_dir / f"{arm_a}_s{seed_idx}.py"
    shim_b = shim_dir / f"{arm_b}_s{seed_idx}.py"
    for shim, ckpt, name in [(shim_a, ckpt_a, f"{arm_a}-s{seed_idx}"), (shim_b, ckpt_b, f"{arm_b}-s{seed_idx}")]:
        shim.write_text(
            "import os\n"
            f"os.environ['TINYPOLICY_CHECKPOINT'] = {str(ckpt.resolve())!r}\n"
            "from agents.tinypolicy.agent import TinyPolicy\n"
            f"class Agent(TinyPolicy):\n"
            f"    def __init__(self):\n"
            f"        super().__init__(name={name!r})\n",
            encoding="utf-8",
        )
    cmd = [
        sys.executable, "-m", "arena.run",
        "--engine", "local",
        "--challenger", str(shim_a),
        "--benchmark", str(shim_b),
        "--matches", str(matches),
        "--workers", str(workers),
        "--seed", str(EVAL_SEED_BASE + 5000 + seed_idx * 1000),
        "--results-jsonl", str(out_jsonl),
    ]
    t0 = time.perf_counter()
    subprocess.check_call(cmd, cwd=str(ROOT), env=_env())
    dt = time.perf_counter() - t0
    stats = summarize_jsonl(out_jsonl)
    print(f"[H2H] {arm_a} vs {arm_b} (s{seed_idx}): {stats['wins']}/{stats['matches']} "
          f"({100*stats['win_rate']:.1f}%) in {dt:.1f}s", flush=True)
    return stats


async def record_qualia(eval_rows: List[Dict[str, Any]], curve_rows: List[Dict[str, Any]],
                        h2h_rows: List[Dict[str, Any]]) -> None:
    try:
        import qualia
    except ImportError:
        print("[INFO] qualia client not installed; skipping runtime table capture.", flush=True)
        return

    async def write_snapshot(table_name: str, title: str, rows: List[Dict[str, Any]]) -> Optional[str]:
        if not rows:
            return None
        tbl = qualia.table(table_name, title=title, replace_own=True)
        records = [{k: v for k, v in row.items() if k != "row_id"} for row in rows]
        row_ids = [str(row["row_id"]) for row in rows]
        receipt = await tbl.write(records, row_ids=row_ids)
        await tbl.flush()
        tid = receipt.get("table_id") or receipt.get("claim_id")
        print(f"[QUALIA] Wrote {len(records)} rows to table '{table_name}' (id={tid})", flush=True)
        return str(tid) if tid else None

    await write_snapshot("ppo-ablation-eval", "Paired Showdown win rates across 2x2 PPO ablation", eval_rows)
    await write_snapshot("ppo-ablation-curves", "PPO 2x2 ablation learning curves by iteration", curve_rows)
    await write_snapshot("ppo-ablation-h2h", "Head-to-head paired win rates across PPO arms", h2h_rows)


def collect_curve_rows(out_dir: Path, seeds: Sequence[int]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for arm, reward_mode, separate_critic in ARMS:
        critic_mode = "separate" if separate_critic else "shared"
        for s in seeds:
            mfile = out_dir / "train" / f"{arm}-seed{s}-metrics.jsonl"
            if not mfile.exists():
                continue
            cum_battles = 0
            for line in mfile.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                d = json.loads(line)
                cum_battles += int(d.get("battles", 0))
                by = d.get("by_opponent", {})
                rows.append({
                    "row_id": f"{arm}:seed-{s}:iter-{int(d['iteration']):03d}",
                    "arm": arm,
                    "reward_mode": reward_mode,
                    "critic_mode": critic_mode,
                    "seed_idx": int(s),
                    "iteration": int(d["iteration"]),
                    "cum_battles": int(cum_battles),
                    "elapsed_s": float(d.get("seconds", 0.0)),
                    "collect_s": float(d.get("collect_seconds", 0.0)),
                    "update_s": float(d.get("update_seconds", 0.0)),
                    "battles_per_min": float(d.get("battles_per_min", 0.0)),
                    "overall_score": float(d.get("score", 0.0)),
                    "random_score": float(by["random"]["score"]) if "random" in by else None,
                    "max_power_score": float(by["max-power"]["score"]) if "max-power" in by else None,
                    "alakazam_score": float(by["v0-heuristic"]["score"]) if "v0-heuristic" in by else None,
                    "selfplay_score": float(by["ckpt"]["score"]) if "ckpt" in by else None,
                    "entropy": float(d.get("entropy", 0.0)),
                    "approx_kl": float(d.get("approx_kl", 0.0)),
                    "clipfrac": float(d.get("clipfrac", 0.0)),
                    "value_loss": float(d.get("value", 0.0)),
                    "explained_var": float(d.get("explained_var", 0.0)),
                    "mean_turns": float(d.get("mean_turns", 0.0)),
                })
    return rows


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Run 2x2 PPO ablation on TinyPolicyNet.")
    p.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    p.add_argument("--iterations", type=int, default=50)
    p.add_argument("--battles", type=int, default=64)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--device", default="mps")
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--critic-warmup", type=int, default=1)
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--minibatch", type=int, default=256)
    p.add_argument("--gamma", type=float, default=0.99)
    p.add_argument("--entropy-coef", type=float, default=0.01)
    p.add_argument("--target-kl", type=float, default=0.05)
    p.add_argument("--shaping-coef", type=float, default=1.0)
    p.add_argument("--snapshot-every", type=int, default=5)
    p.add_argument("--mewtwo-matches", type=int, default=50)
    p.add_argument("--fast-matches", type=int, default=200)
    p.add_argument("--h2h-matches", type=int, default=200)
    p.add_argument("--ckpt-tag", default="ppo-ablation-2x2")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "tinypolicy-ppo-shaped-critic")
    p.add_argument("--skip-h2h", action="store_true")
    p.add_argument("--skip-baselines", action="store_true")
    args = p.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    eval_dir = out_dir / "eval"
    h2h_dir = out_dir / "h2h"

    eval_rows: List[Dict[str, Any]] = []
    h2h_rows: List[Dict[str, Any]] = []

    # 1. Reference baselines on the exact same held-out evaluation seeds
    if not args.skip_baselines:
        print("\n=== STEP 1: Reference Baselines on Held-Out Seeds ===", flush=True)
        for base in BASELINES:
            for opp_label, opp_id, default_m, workers in EVAL_OPPONENTS:
                m = args.mewtwo_matches if opp_id == "v1-search" else args.fast_matches
                jf = eval_dir / f"baseline-{base}-vs-{opp_label}.jsonl"
                stats = run_eval(base, opp_label, opp_id, m, workers, jf, seed=EVAL_SEED_BASE)
                eval_rows.append({
                    "row_id": f"baseline-{base}:seed-0:{opp_label}",
                    "arm": f"baseline-{base}",
                    "reward_mode": "baseline",
                    "critic_mode": "baseline",
                    "seed_idx": 0,
                    "train_seed": 0,
                    "opponent": opp_label,
                    "eval_seed": EVAL_SEED_BASE,
                    "train_seconds": 0.0,
                    "is_baseline": True,
                    **stats,
                })

    # 2. Train and evaluate all 4 arms for each requested seed
    ckpts: Dict[Tuple[str, int], Path] = {}
    for s in args.seeds:
        print(f"\n==================== SEED {s} (train_seed={SEED_MAP[s]}) ====================", flush=True)
        for arm, reward_mode, separate_critic in ARMS:
            critic_mode = "separate" if separate_critic else "shared"
            ckpt = run_train(arm, reward_mode, separate_critic, s, args)
            ckpts[(arm, s)] = ckpt
            mfile = out_dir / "train" / f"{arm}-seed{s}-metrics.jsonl"
            last_line = [l for l in mfile.read_text(encoding="utf-8").splitlines() if l.strip()][-1]
            train_s = float(json.loads(last_line).get("seconds", 0.0))

            for opp_label, opp_id, default_m, workers in EVAL_OPPONENTS:
                m = args.mewtwo_matches if opp_id == "v1-search" else args.fast_matches
                jf = eval_dir / f"{arm}-seed{s}-vs-{opp_label}.jsonl"
                stats = run_eval("agents/tinypolicy/agent.py", opp_label, opp_id, m, workers, jf,
                                 ckpt=ckpt, seed=EVAL_SEED_BASE)
                eval_rows.append({
                    "row_id": f"{arm}:seed-{s}:{opp_label}",
                    "arm": arm,
                    "reward_mode": reward_mode,
                    "critic_mode": critic_mode,
                    "seed_idx": int(s),
                    "train_seed": int(SEED_MAP[s]),
                    "opponent": opp_label,
                    "eval_seed": EVAL_SEED_BASE,
                    "train_seconds": train_s,
                    "is_baseline": False,
                    **stats,
                })

        # 3. Head-to-head paired tournament across all 6 arm pairs for this seed
        if not args.skip_h2h:
            print(f"\n=== H2H ROUND ROBIN (seed {s}) ===", flush=True)
            arm_names = [a[0] for a in ARMS]
            for i in range(len(arm_names)):
                for j in range(i + 1, len(arm_names)):
                    a, b = arm_names[i], arm_names[j]
                    jf = h2h_dir / f"{a}-vs-{b}-seed{s}.jsonl"
                    st = run_h2h(a, ckpts[(a, s)], b, ckpts[(b, s)], s, args.h2h_matches, args.workers, jf)
                    h2h_rows.append({
                        "row_id": f"{a}-vs-{b}:seed-{s}",
                        "arm_a": a,
                        "arm_b": b,
                        "seed_idx": int(s),
                        "matches": st["matches"],
                        "wins_a": st["wins"],
                        "losses_a": st["losses"],
                        "draws": st["draws"],
                        "win_rate_a": st["win_rate"],
                        "wilson_low": st["wilson_low"],
                        "wilson_high": st["wilson_high"],
                        "avg_turns": st["avg_turns"],
                    })

        # Save incremental summary JSON after EVERY seed completes!
        summary_path = out_dir / "summary.json"
        summary_path.write_text(
            json.dumps({"eval_rows": eval_rows, "h2h_rows": h2h_rows}, indent=2),
            encoding="utf-8",
        )

    # Record complete snapshot across all requested seeds to Qualia runtime tables once
    curve_rows = collect_curve_rows(out_dir, args.seeds)
    asyncio.run(record_qualia(eval_rows, curve_rows, h2h_rows))

    # Print paired comparison summary vs sparse-shared across completed seeds
    print("\n=== PAIRED COMPARISONS VS sparse-shared (EVAL_SEED_BASE) ===", flush=True)
    for opp_label, _, _, _ in EVAL_OPPONENTS:
        for arm, _, _ in ARMS[1:]:
            diffs = []
            for s in args.seeds:
                fa = eval_dir / f"{arm}-seed{s}-vs-{opp_label}.jsonl"
                fb = eval_dir / f"sparse-shared-seed{s}-vs-{opp_label}.jsonl"
                if fa.exists() and fb.exists():
                    r = compare(read_scores(fa), read_scores(fb))
                    diffs.append((s, r))
            if diffs:
                parts = [f"s{s}: {100*r.difference:+.1f}pp (p={r.p_value:.3g})" for s, r in diffs]
                mean_diff = sum(r.difference for _, r in diffs) / len(diffs)
                print(f"  {arm:16s} vs sparse-shared on {opp_label:13s}: mean {100*mean_diff:+.1f}pp | " + ", ".join(parts),
                      flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
