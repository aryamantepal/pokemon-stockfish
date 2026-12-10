# GPU jobs on Modal

[Modal](https://modal.com) runs this repo's GPU jobs ([#197](https://github.com/aryamantepal/pokemon-stockfish/issues/197)). There is one job so far: a smoke test for the learned leaf value ([#140](https://github.com/aryamantepal/pokemon-stockfish/issues/140)), which checks that the GPU stack works. It is not a training run.

| File | What it is |
|---|---|
| `requirements-modal.txt` | The Modal client. `requirements.txt` stays CPU-only. |
| `infra/modal_app.py` | The Modal app: image, volume, optional secret, the `smoke_value_net` function and the `modal run` entrypoint. |
| `infra/value_smoke.py` | The smoke test itself. It runs on a CPU too, with no Modal (`tests/test_value_smoke.py`). |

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
