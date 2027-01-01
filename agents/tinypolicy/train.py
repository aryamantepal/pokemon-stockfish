"""Behaviour cloning for the tiny policy (#171): ``python -m agents.tinypolicy.train``.

    python -m agents.tinypolicy.train --data data/decisions/mewtwo-self data/decisions/mewtwo-alakazam \\
        --agents SearchBot --out checkpoints/tinypolicy --epochs 20

The loss is cross-entropy between the masked policy and the teacher's slot, plus ``--value-weight`` times binary
cross-entropy between the value head and the outcome (1 win, 0 loss, 0.5 draw). Whole battles go to the validation
set (``--val-frac``), never single decisions. Each epoch reports top-1 agreement with the teacher on the held-out
battles, over every decision and over those with two or more legal slots, next to what a uniform random legal choice
would get. ``last.pt`` is written every epoch and ``best.pt`` whenever held-out agreement improves; each holds the
model config, token tables and encoder layout, so ``TINYPOLICY_CHECKPOINT=<out>/best.pt`` plays it as is.
``metrics.jsonl`` in ``--out`` gets one line per epoch of this run. Runs on the CPU or Apple MPS (``--device``).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import numpy.typing as npt
import torch
import torch.nn.functional as F

from agents.tinypolicy.data import Examples, IntArray, load_examples, split_by_battle
from agents.tinypolicy.encoder import INPUT_DIM, Encoder
from agents.tinypolicy import offline_rl
from agents.tinypolicy.model import ModelConfig, TinyPolicyNet, count_params, save_checkpoint, size_mb
from agents.tinypolicy.vocab import VOCAB_PATH, Vocabs


FloatArray = npt.NDArray[np.float32]
TRAIN_EVAL_MAX = 20_000  # training examples scored after each epoch (a fixed sample), to keep epochs cheap


def pick_device(name: str = "auto") -> torch.device:
    if name == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    return torch.device(name)


def _batch(ex: Examples, rows: IntArray, device: torch.device) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    x = torch.from_numpy(ex.x[rows].astype(np.float32)).to(device)
    y = torch.from_numpy(ex.slot[rows]).to(device)
    z = torch.from_numpy(ex.value[rows]).to(device)
    return x, y, z


@torch.no_grad()
def evaluate(model: TinyPolicyNet, ex: Examples, idx: IntArray, device: torch.device,
             batch_size: int = 1024, weights: Optional[FloatArray] = None) -> Dict[str, float]:
    """Policy loss and top-1 agreement with the teacher, value loss and accuracy, on the examples ``idx``. With
    ``weights`` (one per example in ``ex``) it adds ``policy_loss_w``, the weighted mean cross-entropy."""
    model.eval()
    n = len(idx)
    if n == 0:
        return {}
    policy_loss = value_loss = 0.0
    agree = agree_choice = choices = value_right = decisive = 0
    weighted_loss = weight_sum = 0.0
    for start in range(0, n, batch_size):
        rows = idx[start:start + batch_size]
        x, y, z = _batch(ex, rows, device)
        logits, value = model(x)
        policy_loss += float(F.cross_entropy(logits, y, reduction="sum"))
        if weights is not None:
            w = torch.from_numpy(weights[rows]).to(device)
            weighted_loss += float((F.cross_entropy(logits, y, reduction="none") * w).sum())
            weight_sum += float(w.sum())
        value_loss += float(F.binary_cross_entropy_with_logits(value, z, reduction="sum"))
        hit = (logits.argmax(dim=1) == y).cpu().numpy()
        real = ex.n_legal[rows] >= 2
        agree += int(hit.sum())
        agree_choice += int(hit[real].sum())
        choices += int(real.sum())
        won = z.cpu().numpy()
        sure = won != 0.5
        value_right += int(((value.cpu().numpy() > 0) == (won > 0.5))[sure].sum())
        decisive += int(sure.sum())
    extra = {"policy_loss_w": weighted_loss / weight_sum if weight_sum > 0 else float("nan")} if weights is not None else {}
    return {
        **extra,
        "examples": float(n),
        "policy_loss": policy_loss / n,
        "value_loss": value_loss / n,
        "top1": agree / n,
        "top1_choices": agree_choice / choices if choices else float("nan"),
        "random_top1": float(np.mean(1.0 / ex.n_legal[idx])),
        "value_accuracy": value_right / decisive if decisive else float("nan"),
    }


def fit(model: TinyPolicyNet, ex: Examples, train_idx: IntArray, val_idx: IntArray, *, epochs: int,
        batch_size: int = 256, lr: float = 3e-4, weight_decay: float = 0.01, value_weight: float = 0.5,
        device: Optional[torch.device] = None, seed: int = 0, weights: Optional[FloatArray] = None,
        on_epoch: Optional[Callable[[int, Dict[str, Any]], None]] = None) -> List[Dict[str, Any]]:
    """Trains ``model`` in place and returns one metrics dict per epoch: held-out metrics, and the same on a fixed
    sample of at most ``TRAIN_EVAL_MAX`` training examples. ``weights`` (one per example in ``ex``, mean 1 over the
    training set) weights each decision's cross-entropy: advantage-weighted BC (``agents/tinypolicy/offline_rl.py``)."""
    device = device or torch.device("cpu")
    model.to(device)
    rng = np.random.default_rng(seed)
    steps = max(1, epochs * math.ceil(len(train_idx) / batch_size))
    warmup = min(100, steps // 10)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)

    def schedule(step: int) -> float:  # linear warmup, then cosine down to a tenth
        if step < warmup:
            return (step + 1) / warmup
        return 0.1 + 0.45 * (1 + math.cos(math.pi * (step - warmup) / max(1, steps - warmup)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, schedule)
    train_sample = np.sort(rng.choice(train_idx, min(len(train_idx), TRAIN_EVAL_MAX), replace=False))
    history: List[Dict[str, Any]] = []
    for epoch in range(1, epochs + 1):
        model.train()
        start = time.perf_counter()
        order = rng.permutation(train_idx)
        total = 0.0
        for i in range(0, len(order), batch_size):
            rows = order[i:i + batch_size]
            x, y, z = _batch(ex, rows, device)
            logits, value = model(x)
            if weights is None:
                policy = F.cross_entropy(logits, y)
            else:
                policy = (F.cross_entropy(logits, y, reduction="none") * torch.from_numpy(weights[rows]).to(device)).mean()
            loss = policy + value_weight * F.binary_cross_entropy_with_logits(value, z)
            optimizer.zero_grad(set_to_none=True)
            torch.autograd.backward(loss)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            total += float(loss.detach()) * len(y)
        metrics: Dict[str, Any] = {
            "epoch": epoch, "train_loss": total / max(1, len(order)), "seconds": time.perf_counter() - start,
            "train": evaluate(model, ex, train_sample, device, weights=weights),
            "val": evaluate(model, ex, val_idx, device, weights=weights),
        }
        history.append(metrics)
        if on_epoch is not None:
            on_epoch(epoch, metrics)
    return history


def _pct(x: Any) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.1f}%"


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Behaviour-clone a teacher into the tiny policy (#171).")
    p.add_argument("--data", nargs="+", required=True, help="Decision shards or directories (arena.run --log-decisions).")
    p.add_argument("--out", default="checkpoints/tinypolicy", help="Checkpoint directory. Default: checkpoints/tinypolicy.")
    p.add_argument("--agents", nargs="*", default=None, help="Learn only from these agents' decisions (names as logged).")
    p.add_argument("--drop-fallbacks", nargs="*", default=[], metavar="DATA=RESULTS",
                   help="Leave out the decisions of a side in battles where it fell back to a cheaper engine: pairs of a "
                        "--data path and the --results-jsonl of the run that wrote it.")
    p.add_argument("--cache", default=None, help="An .npz of encoded examples: read if it exists, else written after encoding.")
    p.add_argument("--limit", type=int, default=None, help="Use at most this many examples (a quick check).")
    p.add_argument("--vocab", default=str(VOCAB_PATH), help="Token tables. Default: agents/tinypolicy/vocab.json.")
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--batch-size", type=int, default=256)
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--weight-decay", type=float, default=0.01)
    p.add_argument("--value-weight", type=float, default=0.5)
    p.add_argument("--val-frac", type=float, default=0.1, help="Share of battles held out. Default: 0.1.")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--offline-rl", choices=["none", *offline_rl.MODES], default="none",
                   help="Weight each decision's loss by its outcome (#176): awbc (exp((G - V)/beta)), return "
                        "(exp(G/beta)) or filter (battles the teacher won). Default: none, plain BC.")
    p.add_argument("--beta", type=float, default=0.5, help="Temperature of the advantage weights. Default: 0.5.")
    p.add_argument("--gamma", type=float, default=1.0, help="Return discount per turn left in the battle. Default: 1.")
    p.add_argument("--max-weight", type=float, default=20.0, help="Clip for the weights before scaling. Default: 20.")
    p.add_argument("--value-folds", type=int, default=2, help="Cross-fitting folds for V (awbc only). Default: 2.")
    p.add_argument("--value-epochs", type=int, default=6, help="Epochs per value fold (awbc only). Default: 6.")
    p.add_argument("--value-cache", default=None, help="An .npz of cross-fitted V: read if it exists, else written.")
    p.add_argument("--threads", type=int, default=None, help="Limit torch's CPU threads (a shared machine).")
    p.add_argument("--device", default="auto", help="auto (MPS when available, else CPU), cpu or mps.")
    defaults = ModelConfig()
    p.add_argument("--d-model", type=int, default=defaults.d_model)
    p.add_argument("--layers", type=int, default=defaults.n_layers)
    p.add_argument("--heads", type=int, default=defaults.n_heads)
    p.add_argument("--d-ff", type=int, default=defaults.d_ff)
    p.add_argument("--d-embed", type=int, default=defaults.d_embed)
    p.add_argument("--dropout", type=float, default=defaults.dropout)
    args = p.parse_args(argv)

    if args.threads:
        torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    vocabs = Vocabs.load(Path(args.vocab))
    started = time.perf_counter()
    if args.cache and Path(args.cache).exists():
        ex = Examples.load(args.cache)
        counts = {"examples": len(ex), "from cache": 1}
        print(f"Read {len(ex)} encoded examples from {args.cache}")
    else:
        ex, counts = load_examples(args.data, Encoder(vocabs), args.agents, args.limit,
                                  dict(a.split("=", 1) for a in args.drop_fallbacks))
        print(f"Encoded {len(ex)} examples in {time.perf_counter() - started:.0f}s: {counts}")
        if args.cache:
            ex.save(args.cache)
            print(f"Wrote {args.cache}")
    if args.limit is not None and len(ex) > args.limit:
        ex = ex.subset(range(args.limit))
    if len(ex) == 0:
        print("No usable decisions in the data.", file=sys.stderr)
        return 1
    train_idx, val_idx = split_by_battle(ex.battle, args.val_frac, args.seed)
    print(f"{len(set(ex.battle))} battles: {len(train_idx)} training and {len(val_idx)} held-out decisions")
    if len(val_idx) == 0:
        print("No battle landed in the held-out set: agreement is reported on the training battles only.")

    device = pick_device(args.device)
    config = ModelConfig.for_vocabs(vocabs, d_model=args.d_model, n_layers=args.layers, n_heads=args.heads,
                                    d_ff=args.d_ff, d_embed=args.d_embed, dropout=args.dropout)
    model = TinyPolicyNet(config)
    print(f"Model: {count_params(model):,} parameters, {size_mb(model):.1f} MB; input {INPUT_DIM} floats; device {device}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    weights: Optional[FloatArray] = None
    rl_info: Dict[str, Any] = {}
    if args.offline_rl != "none":
        ret = offline_rl.returns(ex, args.gamma)
        v: Optional[FloatArray] = None
        if args.offline_rl == "awbc":
            if args.value_cache and Path(args.value_cache).exists():
                with np.load(args.value_cache, allow_pickle=False) as d:
                    v = d["v"]
                if len(v) != len(ex):
                    print(f"{args.value_cache} holds {len(v)} values for {len(ex)} examples", file=sys.stderr)
                    return 1
                print(f"Read cross-fitted values from {args.value_cache}")
            else:
                target = (0.5 + 0.5 * ret).astype(np.float32)
                v, report = offline_rl.cross_fit_values(
                    ex, train_idx, val_idx, target, config, folds=args.value_folds, epochs=args.value_epochs,
                    batch_size=args.batch_size, lr=args.lr, weight_decay=args.weight_decay, device=device,
                    seed=args.seed, log=print)
                rl_info["value"] = report
                print("Cross-fitted value: " + json.dumps({k: x for k, x in report.items() if k != "folds"}))
                if args.value_cache:
                    np.savez_compressed(args.value_cache, v=v)
        weights = offline_rl.make_weights(ex, train_idx, args.offline_rl, ret=ret, v=v, beta=args.beta,
                                          max_weight=args.max_weight)
        rl_info["weights"] = offline_rl.weight_summary(weights, train_idx, ex)
        print(f"{args.offline_rl} weights: " + json.dumps(rl_info["weights"]))
    (out / "metrics.jsonl").write_text("", encoding="utf-8")  # this run's epochs only
    best = -math.inf
    run_info = {"args": vars(args), "data_counts": counts, "battles": len(set(ex.battle)),
                "train_examples": len(train_idx), "val_examples": len(val_idx), "offline_rl": rl_info}

    def on_epoch(epoch: int, m: Dict[str, Any]) -> None:
        nonlocal best
        held = m["val"] or m["train"]
        print(f"epoch {epoch:3d}  loss {m['train_loss']:.3f}  train top-1 {_pct(m['train'].get('top1'))}  "
              f"held-out top-1 {_pct(m['val'].get('top1'))} (choices {_pct(m['val'].get('top1_choices'))}, "
              f"random {_pct(m['val'].get('random_top1'))})  value acc {_pct(m['val'].get('value_accuracy'))}  "
              f"{m['seconds']:.0f}s", flush=True)
        save_checkpoint(out / "last.pt", model, vocabs, train={**run_info, "epoch": epoch, "metrics": m})
        # plain BC keeps the epoch with the best held-out agreement; weighted runs the lowest weighted held-out loss
        score = held.get("top1", -1.0) if weights is None else -held.get("policy_loss_w", math.inf)
        if score > best:
            best = score
            save_checkpoint(out / "best.pt", model, vocabs, train={**run_info, "epoch": epoch, "metrics": m})
        with open(out / "metrics.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(m) + "\n")

    fit(model, ex, train_idx, val_idx, epochs=args.epochs, batch_size=args.batch_size, lr=args.lr,
        weight_decay=args.weight_decay, value_weight=args.value_weight, device=device, seed=args.seed,
        weights=weights, on_epoch=on_epoch)
    what = "top-1" if weights is None else "weighted loss (negated)"
    print(f"Best held-out {what} {_pct(best) if weights is None else f'{best:.4f}'}; checkpoints in {out}/ (best.pt, last.pt)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
