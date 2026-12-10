"""GPU jobs on Modal (#197). Today there is one: a smoke test for the value-net plan (#140), with no real training.

    pip install -r requirements-modal.txt
    modal run infra/modal_app.py

Setup, the data volume, the spend limit and the cost of a run are in ``docs/modal.md``. The test itself is
``infra/value_smoke.py``; this file only wires it to Modal.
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


def projected_cost(seconds: float) -> Dict[str, float]:
    """Dollars for one container of ``smoke_value_net`` running ``seconds``, on each GPU it may get."""
    other = CPU_CORES * CPU_RATE + MEMORY_MB / 1024 * MEMORY_RATE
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
