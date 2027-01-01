"""End-to-end cloud runner for BC -> PPO fine-tuning comparison (legacy outcome-bce vs shaped + separate critic).

Directly tests whether adding potential-based reward shaping and a decoupled critic (proven in the 3-seed
from-scratch 2x2 ablation) fixes the #178 BC-initialized PPO negative result against Mewtwo on real Showdown
battles. Designed to run on a cloud GPU/multi-CPU box (Qualia Cloud, Unity HPC, Modal, Lambda) or locally
with ``--preset smoke`` for end-to-end verification before spending cloud compute.

Usage:
    # 1. Local 1-minute smoke test (verifies every stage end-to-end):
    python scripts/run_cloud_bc_ppo.py --preset smoke

    # 2. Full cloud experiment (CUDA GPU + multi-core CPU):
    python scripts/run_cloud_bc_ppo.py --preset cloud --out results/cloud-bc-ppo

    # 3. Inspect detected hardware & recommended worker counts without running:
    python scripts/run_cloud_bc_ppo.py --check-hardware
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arena.paired import compare, read_scores
from arena.stats import wilson_interval

PRESETS: Dict[str, Dict[str, Any]] = {
    "smoke": {
        "selfplay_matches": 8,
        "vs_alakazam_matches": 8,
        "bc_epochs": 2,
        "ppo_iterations": 3,
        "ppo_battles": 8,
        "eval_mewtwo_matches": 6,
        "eval_alakazam_matches": 8,
        "snapshot_every": 2,
        "critic_warmup_legacy": 1,
        "critic_warmup_shaped": 1,
    },
    "medium": {
        "selfplay_matches": 1500,
        "vs_alakazam_matches": 1000,
        "bc_epochs": 20,
        "ppo_iterations": 100,
        "ppo_battles": 64,
        "eval_mewtwo_matches": 300,
        "eval_alakazam_matches": 300,
        "snapshot_every": 8,
        "critic_warmup_legacy": 2,
        "critic_warmup_shaped": 3,
    },
    "cloud": {
        "selfplay_matches": 4000,
        "vs_alakazam_matches": 2000,
        "bc_epochs": 20,
        "ppo_iterations": 200,
        "ppo_battles": 64,
        "eval_mewtwo_matches": 500,
        "eval_alakazam_matches": 300,
        "snapshot_every": 8,
        "critic_warmup_legacy": 2,
        "critic_warmup_shaped": 3,
    },
}


def detect_hardware() -> Dict[str, Any]:
    cpus = os.cpu_count() or 4
    if torch.cuda.is_available():
        device = "cuda"
        gpu_name = torch.cuda.get_device_name(0)
        gpu_count = torch.cuda.device_count()
    elif torch.backends.mps.is_available():
        device = "mps"
        gpu_name = "Apple Silicon MPS"
        gpu_count = 1
    else:
        device = "cpu"
        gpu_name = "none"
        gpu_count = 0
    # Mewtwo uses ShowdownSimEngine (~250ms budget); keep workers <= cpus//2 to avoid too_slow fallbacks.
    mewtwo_workers = max(2, min(16, cpus // 2))
    fast_workers = max(2, min(32, int(cpus * 0.8)))
    return {
        "cpus": cpus,
        "device": device,
        "gpu_name": gpu_name,
        "gpu_count": gpu_count,
        "recommended_mewtwo_workers": mewtwo_workers,
        "recommended_fast_workers": fast_workers,
    }


def _env(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.setdefault("LANGFUSE_HOST", "")
    if extra:
        env.update(extra)
    return env


def _run(cmd: List[str], *, extra_env: Optional[Dict[str, str]] = None, label: str = "") -> float:
    print(f"\n>>> [{label}] {' '.join(cmd)}", flush=True)
    t0 = time.perf_counter()
    subprocess.check_call(cmd, cwd=str(ROOT), env=_env(extra_env))
    dt = time.perf_counter() - t0
    print(f"<<< [{label}] finished in {dt:.1f}s", flush=True)
    return dt


def summarize_jsonl(path: Path) -> Dict[str, Any]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    n = len(rows)
    wins = sum(1 for r in rows if r["outcome"] == "win")
    draws = sum(1 for r in rows if r["outcome"] == "draw")
    score = wins + 0.5 * draws
    lo, hi = wilson_interval(round(score), n) if n > 0 else (0.0, 1.0)
    return {
        "matches": n,
        "wins": wins,
        "draws": draws,
        "win_rate": score / n if n > 0 else 0.0,
        "wilson_low": lo,
        "wilson_high": hi,
        "challenger_fallbacks": sum(r.get("challenger_fallbacks", 0) for r in rows),
        "benchmark_fallbacks": sum(r.get("benchmark_fallbacks", 0) for r in rows),
        "timeouts": sum(r.get("timeouts", 0) for r in rows),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    hw = detect_hardware()
    p = argparse.ArgumentParser(description="Cloud BC -> PPO comparison (legacy sparse-shared vs shaped-separate).")
    p.add_argument("--preset", choices=list(PRESETS), default="cloud")
    p.add_argument("--check-hardware", action="store_true", help="Print detected CPUs/GPU and exit.")
    p.add_argument("--out", type=Path, default=None, help="Results directory (defaults to results/cloud-bc-ppo-<preset>)")
    p.add_argument("--data-dir", type=Path, default=None, help="Decision log directory (defaults to data/cloud-bc-ppo-<preset>)")
    p.add_argument("--ckpt-dir", type=Path, default=None, help="Checkpoint directory (defaults to checkpoints/cloud-bc-ppo-<preset>)")
    p.add_argument("--bc-checkpoint", type=Path, default=None, help="Skip Stages 1-2 and start directly from an existing BC best.pt")
    p.add_argument("--mewtwo-workers", type=int, default=hw["recommended_mewtwo_workers"])
    p.add_argument("--fast-workers", type=int, default=hw["recommended_fast_workers"])
    p.add_argument("--device", default="auto", help="auto, cuda, mps, or cpu")
    p.add_argument("--seed", type=int, default=260000)
    p.add_argument("--eval-seed", type=int, default=173000, help="Matches #171/#178 paired benchmark seeds")
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--shaped-kl-coef", type=float, default=0.02)
    p.add_argument("--legacy-kl-coef", type=float, default=0.05)
    p.add_argument("--skip-legacy", action="store_true", help="Skip the legacy outcome-bce control arm")
    args = p.parse_args(argv)

    if args.check_hardware:
        print(json.dumps(hw, indent=2))
        return 0

    cfg = PRESETS[args.preset]
    out_dir = Path(args.out or (ROOT / "results" / f"cloud-bc-ppo-{args.preset}"))
    data_dir = Path(args.data_dir or (ROOT / "data" / f"cloud-bc-ppo-{args.preset}"))
    ckpt_dir = Path(args.ckpt_dir or (ROOT / "checkpoints" / f"cloud-bc-ppo-{args.preset}"))
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    print(f"Hardware: {json.dumps(hw)}", flush=True)
    print(f"Preset '{args.preset}': {json.dumps(cfg)}", flush=True)

    # --- Stage 1 & 2: Teacher data + Behaviour Cloning ---
    if args.bc_checkpoint is not None:
        bc_ckpt = Path(args.bc_checkpoint).resolve()
        if not bc_ckpt.exists():
            raise FileNotFoundError(f"--bc-checkpoint not found: {bc_ckpt}")
        print(f"[SKIP BC] Using supplied checkpoint: {bc_ckpt}", flush=True)
    else:
        bc_out = ckpt_dir / "bc"
        bc_ckpt = bc_out / "best.pt"
        if bc_ckpt.exists():
            print(f"[SKIP BC] Reusing existing BC checkpoint at {bc_ckpt}", flush=True)
        else:
            self_dir = data_dir / "mewtwo-self"
            self_res = data_dir / "mewtwo-self.results.jsonl"
            if not self_res.exists() or summarize_jsonl(self_res)["matches"] < cfg["selfplay_matches"]:
                _run([
                    sys.executable, "-m", "arena.run", "--engine", "local",
                    "--challenger", "v1-search", "--benchmark", "v1-search",
                    "--matches", str(cfg["selfplay_matches"]),
                    "--workers", str(max(2, args.mewtwo_workers // 2)),
                    "--seed", str(args.seed + 1000),
                    "--log-decisions", str(self_dir), "--log-sides", "both",
                    "--results-jsonl", str(self_res),
                ], label="Stage 1a: Mewtwo self-play teacher data")

            ala_dir = data_dir / "mewtwo-alakazam"
            ala_res = data_dir / "mewtwo-alakazam.results.jsonl"
            if not ala_res.exists() or summarize_jsonl(ala_res)["matches"] < cfg["vs_alakazam_matches"]:
                _run([
                    sys.executable, "-m", "arena.run", "--engine", "local",
                    "--challenger", "v1-search", "--benchmark", "v0-heuristic",
                    "--matches", str(cfg["vs_alakazam_matches"]),
                    "--workers", str(args.mewtwo_workers),
                    "--seed", str(args.seed + 2000),
                    "--log-decisions", str(ala_dir), "--log-sides", "both",
                    "--results-jsonl", str(ala_res),
                ], label="Stage 1b: Mewtwo vs Alakazam teacher data")

            _run([
                sys.executable, "-m", "agents.tinypolicy.train",
                "--data", str(self_dir), str(ala_dir),
                "--agents", "SearchBot-v1",
                "--drop-fallbacks", f"{self_dir}={self_res}", f"{ala_dir}={ala_res}",
                "--cache", str(data_dir / "mewtwo-bc.npz"),
                "--out", str(bc_out),
                "--epochs", str(cfg["bc_epochs"]),
                "--dropout", "0.3",
                "--weight-decay", "0.03",
                "--device", args.device,
                "--seed", str(args.seed),
            ], label="Stage 2: Behaviour Cloning on GPU")

    # --- Stage 3: PPO Fine-Tuning Arms from Identical BC Start ---
    arms_to_eval: List[tuple[str, Path]] = [("bc-start", bc_ckpt)]

    if not args.skip_legacy:
        leg_out = ckpt_dir / "ppo-legacy-sparse-shared"
        leg_ckpt = leg_out / "last.pt"
        if not (leg_ckpt.exists() and (leg_out / "metrics.jsonl").exists()
                and len((leg_out / "metrics.jsonl").read_text().splitlines()) >= cfg["ppo_iterations"]):
            _run([
                sys.executable, "-m", "agents.tinypolicy.ppo",
                "--init", str(bc_ckpt),
                "--out", str(leg_out),
                "--iterations", str(cfg["ppo_iterations"]),
                "--battles", str(cfg["ppo_battles"]),
                "--workers", str(args.mewtwo_workers),
                "--device", args.device,
                "--seed", str(args.seed + 10000),
                "--lr", str(args.lr),
                "--critic-warmup", str(cfg["critic_warmup_legacy"]),
                "--kl-coef", str(args.legacy_kl_coef),
                "--reward-mode", "outcome-bce",
                "--snapshot-every", str(cfg["snapshot_every"]),
            ], label="Stage 3a: Legacy PPO (outcome-bce, shared critic)")
        arms_to_eval.append(("legacy-sparse-shared", leg_ckpt))

    shp_out = ckpt_dir / "ppo-shaped-separate"
    shp_ckpt = shp_out / "last.pt"
    if not (shp_ckpt.exists() and (shp_out / "metrics.jsonl").exists()
            and len((shp_out / "metrics.jsonl").read_text().splitlines()) >= cfg["ppo_iterations"]):
        _run([
            sys.executable, "-m", "agents.tinypolicy.ppo",
            "--init", str(bc_ckpt),
            "--out", str(shp_out),
            "--iterations", str(cfg["ppo_iterations"]),
            "--battles", str(cfg["ppo_battles"]),
            "--workers", str(args.mewtwo_workers),
            "--device", args.device,
            "--seed", str(args.seed + 10000),
            "--lr", str(args.lr),
            "--critic-warmup", str(cfg["critic_warmup_shaped"]),
            "--kl-coef", str(args.shaped_kl_coef),
            "--entropy-coef", "0.005",
            "--target-kl", "0.04",
            "--reward-mode", "shaped",
            "--separate-critic",
            "--reset-critic-head",
            "--snapshot-every", str(cfg["snapshot_every"]),
        ], label="Stage 3b: Shaped PPO + Separate Critic")
    arms_to_eval.append(("shaped-separate", shp_ckpt))

    # --- Stage 4: Paired Showdown Evaluation (seed 173000) ---
    eval_dir = out_dir / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    summary: Dict[str, Any] = {"hardware": hw, "preset": args.preset, "config": cfg, "eval": {}, "paired": {}}

    for opp, matches, workers in [
        ("v1-search", cfg["eval_mewtwo_matches"], args.mewtwo_workers),
        ("v0-heuristic", cfg["eval_alakazam_matches"], args.fast_workers),
    ]:
        summary["eval"][opp] = {}
        summary["paired"][opp] = {}
        for arm_name, ckpt in arms_to_eval:
            jf = eval_dir / f"{arm_name}-vs-{opp}.jsonl"
            if not jf.exists() or summarize_jsonl(jf)["matches"] < matches:
                _run([
                    sys.executable, "-m", "arena.run", "--engine", "local",
                    "--challenger", "agents/tinypolicy/agent.py",
                    "--benchmark", opp,
                    "--matches", str(matches),
                    "--workers", str(workers),
                    "--seed", str(args.eval_seed),
                    "--results-jsonl", str(jf),
                ], extra_env={"TINYPOLICY_CHECKPOINT": str(ckpt.resolve())}, label=f"Stage 4: {arm_name} vs {opp}")
            summary["eval"][opp][arm_name] = summarize_jsonl(jf)

        # Paired comparisons vs bc-start (and shaped-separate vs legacy-sparse-shared)
        bc_scores = read_scores(eval_dir / f"bc-start-vs-{opp}.jsonl")
        for arm_name, _ in arms_to_eval[1:]:
            r = compare(read_scores(eval_dir / f"{arm_name}-vs-{opp}.jsonl"), bc_scores)
            summary["paired"][opp][f"{arm_name}_minus_bc"] = {
                "n": r.n, "diff_pp": round(100 * r.difference, 2),
                "low_pp": round(100 * r.low, 2), "high_pp": round(100 * r.high, 2),
                "a_only": r.a_only, "b_only": r.b_only, "mcnemar_p": r.p_value,
            }
        if not args.skip_legacy:
            r = compare(
                read_scores(eval_dir / f"shaped-separate-vs-{opp}.jsonl"),
                read_scores(eval_dir / f"legacy-sparse-shared-vs-{opp}.jsonl"),
            )
            summary["paired"][opp]["shaped_minus_legacy"] = {
                "n": r.n, "diff_pp": round(100 * r.difference, 2),
                "low_pp": round(100 * r.low, 2), "high_pp": round(100 * r.high, 2),
                "a_only": r.a_only, "b_only": r.b_only, "mcnemar_p": r.p_value,
            }

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n================ CLOUD BC + PPO SUMMARY ================")
    print(json.dumps({"eval": summary["eval"], "paired": summary["paired"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
