# GPU jobs on Modal

[Modal](https://modal.com) runs this repo's GPU jobs ([#197](https://github.com/aryamantepal/pokemon-stockfish/issues/197)). There are two jobs: a smoke test for the learned leaf value ([#140](https://github.com/aryamantepal/pokemon-stockfish/issues/140)), which checks that the GPU stack works, and value net v0's training sweep and held-out evaluation ([#198](https://github.com/aryamantepal/pokemon-stockfish/issues/198)).

| File | What it is |
|---|---|
| `requirements-modal.txt` | The Modal client. `requirements.txt` stays CPU-only. |
| `infra/modal_app.py` | The Modal app: image, volume, optional secret, the `smoke_value_net` and `train_value_net` functions and their `modal run` entrypoints. |
| `infra/value_smoke.py` | The smoke test itself. It runs on a CPU too, with no Modal (`tests/test_value_smoke.py`). |
| `agents/tinypolicy/value_data.py`, `agents/tinypolicy/value_net.py` | Value net v0: the dataset, audit and split (CPU, local), and the training sweep and evaluation (the job; also runs on a CPU). |

## Setup (once)

1. Install the client: `pip install -r requirements-modal.txt`.
2. Log in: `python3 -m modal setup`. It opens a browser and writes a token to `~/.modal.toml`. Only the maintainer does this. The token never goes in the repo (`.gitignore` lists `.modal.toml` in case a copy lands here), and agents don't create, read or print it.
3. Set a workspace spend limit in the Modal dashboard's billing settings before the first run. Only the maintainer changes billing settings. The CLI cannot show the limit (`modal workspace settings list` does not list it), so check it in the dashboard.

## The data volume

The `stockfish-data` volume is mounted at `/data` in the container. It holds the decision logs (`/data/decisions/`), `.npz` caches and checkpoints (`/data/checkpoints/`). The first `modal run` creates it if it doesn't exist.

Upload the decision logs once (825 MB as of 2026-12-10; storage costs $0.09 a GiB a month):

```bash
modal volume put stockfish-data data/decisions /decisions
```

`modal volume put` won't overwrite a file that's already there; add `--force` to replace one. To upload one run, or one shard, name it: `modal volume put stockfish-data data/decisions/mewtwo-alakazam/<shard>.jsonl.gz /decisions/mewtwo-alakazam/`. Check what's there with `modal volume ls stockfish-data /decisions`.

## The secret (optional)

`stockfish-secrets` is wired in for later keys, such as a Hugging Face token. The smoke test doesn't need it, so it's attached only when `STOCKFISH_USE_SECRETS=1` is set at `modal run` time. Create it first, in the dashboard or with `modal secret create stockfish-secrets HF_TOKEN=...`. The run fails if the variable is set and the secret doesn't exist.

## Running the smoke test

```bash
modal run infra/modal_app.py                # 200 steps on up to 1,024 positions
modal run infra/modal_app.py --steps 50     # fewer steps
```

The entrypoint prints the projected cost, runs `smoke_value_net` on a T4 (or an L4 when no T4 is free), and prints the JSON report. The function:

- reads up to 1,024 positions from the decision logs under `/data/decisions`, at any depth, encoded with the tiny policy's encoder (`agents/tinypolicy/encoder.py`). When the volume has none, it makes a synthetic batch: random inputs with every token id inside its table, and random 0/1 labels;
- trains a small value-net MLP (554,001 parameters, 2.2 MB) on that one fixed batch for 200 full-batch Adam steps on CUDA, with binary cross-entropy against the game outcome (1 win, 0 loss, 0.5 draw);
- writes `value_net.pt` and `report.json` to `/data/checkpoints/smoke/<run id>/` and commits the volume.

The loss should fall: the net memorises one batch. That checks the training loop, not the model.

The report gives the GPU, `cuda_available`, the torch, CUDA, cuDNN and driver versions, where the positions came from and how many, the steps, the loss before and after (and every 20 steps), the training time and the function's wall time. Pull a run's files back with:

```bash
modal volume get stockfish-data /checkpoints/smoke/<run id> .
```

### Limits

`smoke_value_net` has `timeout=600` and `retries=0`, sets no `min_containers` (the old `keep_warm`), and has no schedule. `modal run` starts a temporary app that stops when the entrypoint returns, so nothing keeps running or billing afterwards. Every new GPU function must keep a hard timeout and no retries.

The image is Debian slim with Python 3.12, `torch==2.14.1` from the CUDA 12.6 index (it runs on any driver from 525 up and has kernels for the T4 and L4), and pinned `numpy` and `tabulate`. Only `agents/`, `arena/`, `infra/` and `pkmn_engine/` are copied in; they're added when the container starts, so a code change does not rebuild the image.

## Cost per run

Rates from `modal billing rates` on 2026-12-10: T4 $0.54 an hour, L4 $0.74, CPU $0.0473 a core an hour, memory $0.008 a GiB an hour. The function asks for 2 cores and 4 GiB, so a T4 container costs $0.667 an hour. The 600 s timeout caps a run at $0.111 on a T4 and $0.144 on an L4.

Measured runs (actual cost from `modal billing report`):

| Run (2026-12-10) | Data | GPU | Function wall time | Actual cost |
|---|---|---|---|---|
| 1, empty volume | synthetic batch, 1,024 positions | T4 | 3.9 s | $0.0099: T4 $0.0030, CPU $0.0061, memory $0.0003, egress $0.0006. This run also built the image (about 70 s). |
| 2, one uploaded shard | 1,024 positions from 18 battles | T4 | 5.0 s | $0.0019: T4 $0.0015, CPU $0.0003, memory $0.0001 |

Both runs were covered by the starter credits. A run with the image already built costs about $0.002.

Check the spend with `modal billing summary` (this month) or `modal billing report --for today -r h --show-resources`.

## Value net v0 (#198)

`train_value_net` trains the six configs of `agents/tinypolicy/value_net.py`'s sweep on the volume's `/value-net-v0/dataset.npz`, scores the one with the best validation log-loss on the held-out battles against Arceus's leaf score, and writes `report.json`, `value_net.pt` and `heldout_predictions.npz` to `/checkpoints/value-net-v0/<run id>/`. Results and the full procedure: [`results/value-net-v0-2026-12-11/`](../results/value-net-v0-2026-12-11/README.md).

```bash
# Once, after building the dataset locally (the command is in the results README)
modal volume put stockfish-data data/value-net-v0/dataset.npz /value-net-v0/dataset.npz
# --spent: what this budget has cost so far, from `modal billing report`; required
modal run infra/modal_app.py::train --expected-s 300 --spent 0.02
modal run infra/modal_app.py::train --configs 1 --max-epochs 2 --spent 0.02   # a short timing run
```

The function asks for 2 cores and 8 GiB (the dataset is 1.4 GB once loaded), with `timeout=3600`, `retries=0`, no `min_containers` and no schedule. On an L4 that is $0.899 an hour, so one job costs at most $0.899. The entrypoint prints the projected cost and refuses to start when `--spent` plus that worst case passes `BUDGET_CAP` ($14, under the $15 workspace limit).

| Run (2026-12-11) | GPU | Function wall time | Actual cost |
|---|---|---|---|
| 1 config, 2 epochs | L4 | 14.5 s | $0.0068: L4 $0.0056, CPU $0.0007, memory $0.0005 |
| The sweep (6 configs) and held-out evaluation | L4 | 53.6 s | $0.0160: L4 $0.0132, CPU $0.0017, memory $0.0011 |

An epoch over the 438,285 training positions takes about 2.5 s on an L4. The 57 MB dataset costs about half a cent a month to store.
