"""The value-net smoke test (#197) that ``infra/modal_app.py`` runs on a Modal GPU. It also runs on a CPU, with no
Modal, which is how the tests check it.

It is a check that the GPU stack works, not a result. It takes one fixed batch of positions: up to 1,024 from the
decision logs under ``<data>/decisions`` (``arena/decision_log.py``), or a synthetic batch of random inputs and random
labels when there are none. It encodes them with the tiny policy's encoder (``agents/tinypolicy/encoder.py``), trains
a small value-net MLP on that batch for a few hundred full-batch steps, and writes a checkpoint and a JSON report under
``<data>/checkpoints/smoke/<run id>/``. On a fixed batch the loss should fall: on the synthetic batch the net is
memorising random labels.
"""

from __future__ import annotations

import json
import math
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import torch
import torch.nn.functional as F
from torch import Tensor, nn

from agents.tinypolicy import encoder as enc
from agents.tinypolicy.data import load_examples
from agents.tinypolicy.vocab import Vocabs
from arena.decision_log import SHARD_SUFFIX

MAX_POSITIONS = 1024
MON_TABLES = ("species", "items", "abilities", "types", "types", "types")  # the columns of mon_ids
MOVE_TABLES = ("moves", "types")  # the columns of move_ids and act_ids
ID_SEGMENTS = (("mon_ids", MON_TABLES), ("move_ids", MOVE_TABLES), ("act_ids", MOVE_TABLES))
FEAT_SEGMENTS = {"mon_ids": "mon_feats", "move_ids": "move_feats", "act_ids": "act_feats"}


class ValueMLP(nn.Module):
    """Embeds every token id of an encoded state, lays the embeddings and features side by side, and returns the
    logit that we win from an MLP."""

    def __init__(self, sizes: Dict[str, int], d_embed: int = 16, hidden: int = 128):
        super().__init__()
        # keyed "<table>_ids": a ModuleDict refuses "items", the name of one of its methods
        self.embed = nn.ModuleDict({f"{name}_ids": nn.Embedding(n, d_embed) for name, n in sizes.items()})
        width = enc.GLOBAL_FEATS
        for ids, tables in ID_SEGMENTS:
            *tokens, feats = enc.SEGMENTS[FEAT_SEGMENTS[ids]]
            width += math.prod(tokens) * (len(tables) * d_embed + feats)
        self.mlp = nn.Sequential(nn.Linear(width, hidden), nn.ReLU(), nn.Linear(hidden, hidden), nn.ReLU(),
                                 nn.Linear(hidden, 1))

    def _segment(self, x: Tensor, name: str) -> Tensor:
        a, b = enc.OFFSETS[name]
        return x[:, a:b].reshape(x.shape[0], *enc.SEGMENTS[name])

    def forward(self, x: Tensor) -> Tensor:
        parts = [self._segment(x, "global")]
        for ids, tables in ID_SEGMENTS:
            idx = self._segment(x, ids).long()
            embedded = [self.embed[f"{t}_ids"](idx[..., i]) for i, t in enumerate(tables)]
            parts.append(torch.cat([*embedded, self._segment(x, FEAT_SEGMENTS[ids])], dim=-1).flatten(1))
        out: Tensor = self.mlp(torch.cat(parts, dim=1)).squeeze(-1)
        return out


def synthetic_batch(n: int, sizes: Dict[str, int], seed: int) -> Tuple[Tensor, Tensor]:
    """``n`` random encoder inputs, each token id within its table, and random 0/1 labels."""
    gen = torch.Generator().manual_seed(seed)
    x = torch.rand(n, enc.INPUT_DIM, generator=gen)
    for name, tables in ID_SEGMENTS:
        a, b = enc.OFFSETS[name]
        tokens = (b - a) // len(tables)
        cols = torch.stack([torch.randint(sizes[t], (n, tokens), generator=gen) for t in tables], dim=-1)
        x[:, a:b] = cols.reshape(n, b - a).float()
    y = torch.randint(0, 2, (n,), generator=gen).float()
    return x, y


def decision_shards(data_dir: Path) -> List[Path]:
    """Every decision log file under ``<data_dir>/decisions``, at any depth, in path order."""
    root = data_dir / "decisions"
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*") if p.is_file() and p.name.endswith((SHARD_SUFFIX, ".jsonl")))


def driver_version() -> Optional[str]:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out.splitlines()[0] if out else None


def run_smoke(data_dir: Union[str, Path], steps: int = 200, max_positions: int = MAX_POSITIONS, seed: int = 0,
              lr: float = 1e-3, device: Optional[str] = None) -> Dict[str, Any]:
    """Runs the smoke test on the CUDA device when there is one (or on ``device``), and returns the report it wrote
    next to the checkpoint."""
    started = time.time()
    if not 1 <= max_positions <= MAX_POSITIONS:
        raise ValueError(f"max_positions is {max_positions}; the smoke test takes 1 to {MAX_POSITIONS}")
    if steps < 1:
        raise ValueError(f"steps is {steps}; the smoke test needs at least one")
    data_dir = Path(data_dir)
    torch.manual_seed(seed)
    cuda = torch.cuda.is_available()
    dev = torch.device(device or ("cuda" if cuda else "cpu"))
    vocabs = Vocabs.load()
    sizes = vocabs.sizes()

    shards = decision_shards(data_dir)
    counts: Dict[str, int] = {}
    battles = 0
    if shards:
        examples, counts = load_examples(shards, enc.Encoder(vocabs), limit=max_positions)
        battles = len(set(examples.battle))
    if battles:
        x, y = torch.from_numpy(examples.x.astype("float32")), torch.from_numpy(examples.value)
    else:
        x, y = synthetic_batch(max_positions, sizes, seed)
    source = "decisions" if battles else "synthetic"
    x, y = x.to(dev), y.to(dev)

    model = ValueMLP(sizes).to(dev)
    opt = torch.optim.Adam(model.parameters(), lr=lr)

    def batch_loss() -> float:
        with torch.no_grad():
            return float(F.binary_cross_entropy_with_logits(model(x), y).item())

    loss_before = batch_loss()
    curve: List[List[float]] = []
    every = max(1, steps // 10)
    t0 = time.time()
    for step in range(1, steps + 1):
        opt.zero_grad(set_to_none=True)
        loss = F.binary_cross_entropy_with_logits(model(x), y)
        loss.backward()
        opt.step()
        if step % every == 0 or step == steps:
            curve.append([step, round(float(loss.item()), 5)])
    if dev.type == "cuda":
        torch.cuda.synchronize()
    train_seconds = time.time() - t0
    loss_after = batch_loss()

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = data_dir / "checkpoints" / "smoke" / run_id
    out.mkdir(parents=True, exist_ok=True)
    checkpoint = out / "value_net.pt"
    torch.save({
        "kind": "value_net_smoke",
        "encoder": enc.layout(),
        "vocab_sizes": sizes,
        "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
    }, str(checkpoint))

    report: Dict[str, Any] = {
        "run_id": run_id,
        "gpu": torch.cuda.get_device_name(dev) if dev.type == "cuda" else None,
        "cuda_available": cuda,
        "device": str(dev),
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "cudnn_version": torch.backends.cudnn.version() if cuda else None,
        "driver_version": driver_version() if cuda else None,
        "python_version": platform.python_version(),
        "data_source": source,
        "positions": int(len(y)),
        "battles": battles,
        "shards_found": len(shards),
        "load_counts": counts,
        "steps": steps,
        "lr": lr,
        "params": sum(p.numel() for p in model.parameters()),
        "loss_before": round(loss_before, 5),
        "loss_after": round(loss_after, 5),
        "loss_curve": curve,
        "train_seconds": round(train_seconds, 3),
        "checkpoint": str(checkpoint.relative_to(data_dir)),
        "checkpoint_bytes": checkpoint.stat().st_size,
    }
    report["wall_seconds"] = round(time.time() - started, 3)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
