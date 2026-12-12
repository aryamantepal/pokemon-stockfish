"""GPU jobs on Modal (#197): a smoke test for the value-net plan (#140), and value net v0's training and held-out
evaluation (#198).

    pip install -r requirements-modal.txt
    modal run infra/modal_app.py                          # the smoke test
    modal run infra/modal_app.py::train --spent 0.05      # value net v0; --spent is this budget's spend so far

Setup, the data volume, the spend limit and the cost of a run are in ``docs/modal.md``. The jobs themselves are
``infra/value_smoke.py`` and ``agents/tinypolicy/value_net.py``; this file only wires them to Modal.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict

import modal

APP_NAME = "pokemon-stockfish"
VOLUME_NAME = "stockfish-data"
SECRET_NAME = "stockfish-secrets"
DATA = "/data"  # where the volume is mounted
REPO = "/root/repo"  # where the repo's packages go in the container
LOCAL_REPO = Path(__file__).resolve().parent.parent
PACKAGES = ("agents", "arena", "infra", "pkmn_engine")
IGNORE = ["**/__pycache__", "**/*.pyc", "**/node_modules"]

# Pinned. The CUDA 12.6 build of torch runs on any driver from 525 up and has kernels for the T4 (sm_75) and L4 (sm_89).
PYTHON_VERSION = "3.12"
TORCH = "torch==2.14.1"
TORCH_INDEX = "https://download.pytorch.org/whl/cu126"
RUNTIME_DEPS = ("numpy==2.5.4", "tabulate==0.10.0")  # what the encoder and decision log import, besides torch

# No job needs the secret yet, so it is attached only with STOCKFISH_USE_SECRETS=1. The container checks that it sees
# the same Modal objects as the machine that launched it, so the choice goes into the image's environment.
USE_SECRETS = os.environ.get("STOCKFISH_USE_SECRETS", "0") == "1"

GPUS = ["T4", "L4"]  # the cheapest first; Modal takes the next when none is free
TIMEOUT_S = 600
CPU_CORES = 2.0
MEMORY_MB = 4096
# Dollars an hour, from `modal billing rates` on 2026-12-10. Used only to print the projected cost of a run.
GPU_RATES = {"T4": 0.54, "L4": 0.74}
CPU_RATE = 0.0473  # a core
MEMORY_RATE = 0.008  # a GiB
TYPICAL_RUN_S = 120  # a guess: container start, importing torch and the steps; the first run also builds the image

# Value net v0 (#198). The dataset is about 1.4 GB once loaded (float16 states), so the container gets 8 GiB.
TRAIN_TIMEOUT_S = 3600
TRAIN_MEMORY_MB = 8192
TRAIN_DATASET = "value-net-v0/dataset.npz"  # on the volume; upload it with `modal volume put` (docs/modal.md)
BUDGET_CAP = 14.0  # dollars for all of #198's Modal runs: the workspace limit is $15

image = (
    modal.Image.debian_slim(python_version=PYTHON_VERSION)
    .uv_pip_install(TORCH, index_url=TORCH_INDEX)
    .uv_pip_install(*RUNTIME_DEPS)
    .env({"PYTHONPATH": REPO, "STOCKFISH_USE_SECRETS": "1" if USE_SECRETS else "0"})
)
for package in PACKAGES:
    image = image.add_local_dir(LOCAL_REPO / package, f"{REPO}/{package}", ignore=IGNORE)

app = modal.App(APP_NAME, image=image)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
secrets = [modal.Secret.from_name(SECRET_NAME)] if USE_SECRETS else []


@app.function(gpu=GPUS, timeout=TIMEOUT_S, retries=0, cpu=CPU_CORES, memory=MEMORY_MB, volumes={DATA: volume},
              secrets=secrets)
def smoke_value_net(steps: int = 200, max_positions: int = 1024, seed: int = 0) -> Dict[str, Any]:
    """``infra/value_smoke.py``'s smoke test on the volume: up to ``max_positions`` positions from
    ``/data/decisions`` (a synthetic batch when it has none), a checkpoint and report in
    ``/data/checkpoints/smoke/<run id>/``."""
    from infra.value_smoke import run_smoke

    report = run_smoke(DATA, steps=steps, max_positions=max_positions, seed=seed)
    volume.commit()
    return report


@app.function(gpu=GPUS, timeout=TRAIN_TIMEOUT_S, retries=0, cpu=CPU_CORES, memory=TRAIN_MEMORY_MB,
              volumes={DATA: volume}, secrets=secrets)
def train_value_net(configs: int = 6, max_epochs: int = 30, patience: int = 8) -> Dict[str, Any]:
    """Value net v0 on the volume's dataset: the first ``configs`` of the sweep, the held-out evaluation, and the
    report, checkpoint and held-out predictions in ``/data/checkpoints/value-net-v0/<run id>/``."""
    from datetime import datetime, timezone

    from agents.tinypolicy.value_net import SWEEP, RunOptions, run

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    opts = RunOptions(configs=SWEEP[:configs], max_epochs=max_epochs, patience=patience)
    report = run(f"{DATA}/{TRAIN_DATASET}", f"{DATA}/checkpoints/value-net-v0/{run_id}", opts)
    volume.commit()
    return report


def projected_cost(seconds: float, memory_mb: int = MEMORY_MB) -> Dict[str, float]:
    """Dollars for one container with ``memory_mb`` running ``seconds``, on each GPU it may get."""
    other = CPU_CORES * CPU_RATE + memory_mb / 1024 * MEMORY_RATE
    return {gpu: (rate + other) * seconds / 3600 for gpu, rate in GPU_RATES.items()}


@app.local_entrypoint()
def main(steps: int = 200, max_positions: int = 1024, seed: int = 0) -> None:
    typical, cap = projected_cost(TYPICAL_RUN_S), projected_cost(TIMEOUT_S)
    print(f"Projected cost: about ${typical['T4']:.3f} on a T4 (${typical['L4']:.3f} on an L4) for a "
          f"{TYPICAL_RUN_S} s run; at most ${cap['L4']:.3f} (the {TIMEOUT_S} s timeout on an L4).")
    started = time.time()
    report = smoke_value_net.remote(steps=steps, max_positions=max_positions, seed=seed)
    print(json.dumps(report, indent=2))
    print(f"End to end {time.time() - started:.1f} s, including the container start (and the image build, the "
          "first time).")
    print(f"Pull it back: modal volume get {VOLUME_NAME} /checkpoints/smoke/{report['run_id']} .")


@app.local_entrypoint()
def train(configs: int = 6, max_epochs: int = 30, patience: int = 8, expected_s: float = 0.0,
          spent: float = -1.0) -> None:
    """``--spent``: dollars this budget has already spent (from ``modal billing report``); required. ``--expected-s``:
    the run time you expect, for the typical estimate (the timeout bounds the worst case either way)."""
    if spent < 0:
        raise SystemExit("Pass --spent: what #198's runs have cost so far, from `modal billing report`.")
    cap = projected_cost(TRAIN_TIMEOUT_S, TRAIN_MEMORY_MB)
    worst = max(cap.values())
    if expected_s:
        typical = projected_cost(expected_s, TRAIN_MEMORY_MB)
        print(f"Projected cost: about ${typical['T4']:.3f} on a T4 (${typical['L4']:.3f} on an L4) for "
              f"{expected_s:.0f} s.")
    print(f"At most ${worst:.3f} (the {TRAIN_TIMEOUT_S} s timeout on an L4). Spent so far ${spent:.3f}; with this "
          f"run at most ${spent + worst:.3f} of the ${BUDGET_CAP:.2f} cap.")
    if spent + worst > BUDGET_CAP:
        raise SystemExit("Not started: the worst case would pass the cap.")
    started = time.time()
    report = train_value_net.remote(configs=configs, max_epochs=max_epochs, patience=patience)
    print(json.dumps({k: report[k] for k in ("run_id", "gpu", "dataset", "chosen", "seconds")}, indent=2))
    print(f"End to end {time.time() - started:.1f} s.")
    print(f"Pull it back: modal volume get {VOLUME_NAME} /checkpoints/value-net-v0/{report['run_id']} .")
