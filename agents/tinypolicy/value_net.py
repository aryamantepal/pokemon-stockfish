"""Value net v0 (#198): a small MLP that predicts P(win) from a position, compared on held-out battles with Arceus's
leaf score.

    python -m agents.tinypolicy.value_net --dataset data/value-net-v0/dataset.npz --out /tmp/value-net --device cpu

``infra/modal_app.py`` runs the same ``run`` on a GPU (``modal run infra/modal_app.py::train``). The dataset is
``agents/tinypolicy/value_data.py``'s: clean battles, split 90/10 by battle. ``run``:

1. carves a validation set from the training battles (10% of each matchup, by battle);
2. trains each config of a small sweep with BCE, checking validation log-loss every ``eval_every`` steps, keeping
   the best check's weights and stopping after ``patience`` checks without a better one;
3. takes the config with the best validation log-loss and predicts the held-out positions with it;
4. fits ``P(win) = sigmoid(a * score + b)`` to the heuristic leaf score on the training battles only;
5. scores both, and a constant base rate, on the held-out battles: log-loss, Brier, accuracy at 0.5, each with a 95%
   bootstrap interval that resamples battles, plus the paired difference to the heuristic, by turn and by opponent,
   and a 10-bin reliability table.

It writes ``report.json``, ``value_net.pt`` (the chosen config's weights) and ``heldout_predictions.npz``.
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import numpy.typing as npt
import torch
import torch.nn.functional as F
from torch import Tensor, nn

from agents.tinypolicy import encoder as enc
from agents.tinypolicy.value_data import ValueDataset, display, heldout_battles
from agents.tinypolicy.vocab import UNKNOWN_ID, Vocabs

MON_TABLES = ("species", "items", "abilities", "types", "types", "types")  # the columns of mon_ids
MOVE_TABLES = ("moves", "types")  # the columns of move_ids and act_ids
ID_SEGMENTS = (("mon_ids", MON_TABLES), ("move_ids", MOVE_TABLES), ("act_ids", MOVE_TABLES))
FEAT_SEGMENTS = {"mon_ids": "mon_feats", "move_ids": "move_feats", "act_ids": "act_feats"}

VAL_SEED = 1198  # the validation battles, drawn from the training battles; the held-out split uses 198
VAL_FRAC = 0.1
TURN_BUCKETS = (("1-5", 1, 5), ("6-15", 6, 15), ("16-30", 16, 30), ("31+", 31, 10_000))
BOOTSTRAP = 2000
BASELINES = ("heuristic", "heuristic_adj")  # the value net's paired differences are to these
EPS = 1e-7

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


class ValueNet(nn.Module):
    """Embeds every token id of an encoded state, lays the embeddings and features side by side, and returns the
    logit that we win from an MLP with ``hidden`` layers.

    ``d_embed=0`` leaves the ids out: the net sees only the numeric features. In training, ``id_dropout`` replaces
    each known id (species, item, ability, type, move) with ``<unknown>`` with that probability, so the net cannot
    lean on recognising a team."""

    def __init__(self, sizes: Mapping[str, int], d_embed: int = 16, hidden: Sequence[int] = (128, 128),
                 dropout: float = 0.0, id_dropout: float = 0.0):
        super().__init__()
        self.id_dropout = id_dropout
        # keyed "<table>_ids": a ModuleDict refuses "items", the name of one of its methods
        self.embed = nn.ModuleDict({f"{name}_ids": nn.Embedding(n, d_embed) for name, n in sizes.items()}
                                   if d_embed else {})
        width = enc.GLOBAL_FEATS
        for ids, tables in ID_SEGMENTS:
            *tokens, feats = enc.SEGMENTS[FEAT_SEGMENTS[ids]]
            width += math.prod(tokens) * (len(tables) * d_embed + feats)
        layers: List[nn.Module] = []
        for h in hidden:
            layers += [nn.Linear(width, h), nn.ReLU()] + ([nn.Dropout(dropout)] if dropout > 0 else [])
            width = h
        self.mlp = nn.Sequential(*layers, nn.Linear(width, 1))

    def _segment(self, x: Tensor, name: str) -> Tensor:
        a, b = enc.OFFSETS[name]
        return x[:, a:b].reshape(x.shape[0], *enc.SEGMENTS[name])

    def forward(self, x: Tensor) -> Tensor:
        parts = [self._segment(x, "global")]
        for ids, tables in ID_SEGMENTS:
            embedded: List[Tensor] = []
            if self.embed:
                idx = self._segment(x, ids).long()
                if self.training and self.id_dropout > 0:
                    drop = (idx > UNKNOWN_ID) & (torch.rand(idx.shape, device=idx.device) < self.id_dropout)
                    idx = idx.masked_fill(drop, UNKNOWN_ID)
                embedded = [self.embed[f"{t}_ids"](idx[..., i]) for i, t in enumerate(tables)]
            parts.append(torch.cat([*embedded, self._segment(x, FEAT_SEGMENTS[ids])], dim=-1).flatten(1))
        out: Tensor = self.mlp(torch.cat(parts, dim=1)).squeeze(-1)
        return out


@dataclass(frozen=True)
class Config:
    name: str
    hidden: Tuple[int, ...]
    dropout: float = 0.0
    weight_decay: float = 0.0
    d_embed: int = 16
    id_dropout: float = 0.0
    lr: float = 1e-3
    batch_size: int = 1024
    eval_every: int = 100  # steps between validation checks (an epoch is about 430)


# A first run of h128x2 (lr 1e-3, a validation check per epoch) had its best validation log-loss after one epoch,
# 0.680, and 0.860 after two, with training loss falling from 0.45 to 0.26: the net learns each battle's outcome
# from its teams. So the sweep checks validation every 100 steps and tries ways to stop that, not bigger nets.
SWEEP = (
    Config("h128x2", (128, 128)),
    Config("h128x2-lr3e-4-d0.3-wd0.1", (128, 128), dropout=0.3, weight_decay=0.1, lr=3e-4),
    Config("h256x2-iddrop0.5-d0.3", (256, 256), dropout=0.3, weight_decay=0.1, id_dropout=0.5, lr=3e-4),
    Config("h256x2-iddrop0.9-d0.3", (256, 256), dropout=0.3, weight_decay=0.1, id_dropout=0.9, lr=3e-4),
    Config("numeric-h256x2-d0.3", (256, 256), dropout=0.3, weight_decay=0.1, d_embed=0, lr=3e-4),
    Config("numeric-h64x2-d0.3", (64, 64), dropout=0.3, weight_decay=0.1, d_embed=0, lr=3e-4),
)


# --- Training ----------------------------------------------------------------------------------------------------


def validation_rows(ds: ValueDataset) -> Tuple[IntArray, IntArray]:
    """(fit rows, validation rows): the training battles less 10% of each matchup's, by battle."""
    train_battles = np.flatnonzero(~ds.battle_heldout)
    val_keys = heldout_battles({ds.battle_keys[i]: ds.battle_matchup[i] for i in train_battles}, seed=VAL_SEED,
                               frac=VAL_FRAC)
    val_battle = np.zeros(len(ds.battle_keys), dtype=bool)
    index = {k: i for i, k in enumerate(ds.battle_keys)}
    for keys in val_keys.values():
        val_battle[[index[k] for k in keys]] = True
    held = ds.heldout
    val = val_battle[ds.battle_idx]
    return np.flatnonzero(~held & ~val), np.flatnonzero(val)


def predict(model: nn.Module, x: Tensor, rows: Tensor, batch: int = 8192) -> Tensor:
    """P(win) for ``x[rows]``, on ``x``'s device."""
    model.eval()
    with torch.no_grad():
        return torch.cat([torch.sigmoid(model(x[rows[i:i + batch]].float())) for i in range(0, len(rows), batch)])


def train_config(cfg: Config, sizes: Mapping[str, int], x: Tensor, y: Tensor, fit: Tensor, val: Tensor, *,
                 max_epochs: int, patience: int, seed: int,
                 log: Callable[[str], None] = print) -> Tuple[ValueNet, Dict[str, Any]]:
    """Trains one config, returning the model at its best validation check and its history."""
    torch.manual_seed(seed)
    gen = torch.Generator(device=x.device).manual_seed(seed)
    model = ValueNet(sizes, d_embed=cfg.d_embed, hidden=cfg.hidden, dropout=cfg.dropout,
                     id_dropout=cfg.id_dropout).to(x.device)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    best: Dict[str, Any] = {"val_log_loss": math.inf, "step": 0, "check": 0}
    best_state: Dict[str, Tensor] = {}
    history: List[Dict[str, float]] = []
    t0 = time.perf_counter()
    step = 0
    total, seen = torch.zeros((), device=x.device), 0

    def check() -> bool:
        """Scores the validation set; True when it is time to stop."""
        nonlocal best, best_state, total, seen
        p = predict(model, x, val).clamp(EPS, 1 - EPS)
        t = y[val]
        val_loss = float(-(t * p.log() + (1 - t) * (1 - p).log()).mean())
        history.append({"step": step, "epoch": round(step * cfg.batch_size / len(fit), 2),
                        "train_loss": round(float(total) / max(seen, 1), 5), "val_log_loss": round(val_loss, 5),
                        "seconds": round(time.perf_counter() - t0, 1)})
        total, seen = torch.zeros((), device=x.device), 0
        if val_loss < best["val_log_loss"]:
            best = {"val_log_loss": val_loss, "step": step, "check": len(history)}
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        return bool(len(history) - best["check"] >= patience)

    stop = False
    for _ in range(max_epochs):
        order = fit[torch.randperm(len(fit), generator=gen, device=x.device)]
        for i in range(0, len(order), cfg.batch_size):
            model.train()
            rows = order[i:i + cfg.batch_size]
            loss = F.binary_cross_entropy_with_logits(model(x[rows].float()), y[rows])
            opt.zero_grad(set_to_none=True)
            torch.autograd.backward(loss)
            opt.step()
            total += loss.detach() * len(rows)
            seen += len(rows)
            step += 1
            if step % cfg.eval_every == 0 and check():
                stop = True
                break
        if stop:
            break
    if not stop and (not history or history[-1]["step"] != step):
        check()  # the steps since the last check
    for h in history[:: max(1, len(history) // 8)] + history[-1:]:
        log(f"  {cfg.name} step {h['step']} (epoch {h['epoch']}): train {h['train_loss']:.4f}, "
            f"val {h['val_log_loss']:.4f} ({h['seconds']:.0f} s)")
    model.load_state_dict(best_state)
    params = sum(p.numel() for p in model.parameters())
    return model, {"config": asdict(cfg), "params": params, "best_step": best["step"],
                   "best_epoch": round(best["step"] * cfg.batch_size / len(fit), 2),
                   "val_log_loss": round(best["val_log_loss"], 5), "steps_run": step,
                   "train_seconds": round(time.perf_counter() - t0, 1), "history": history}


# --- Evaluation --------------------------------------------------------------------------------------------------


def sigmoid(z: FloatArray) -> FloatArray:
    out: FloatArray = 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))
    return out


def fit_logistic(score: npt.NDArray[Any], y: npt.NDArray[Any], iterations: int = 50) -> Tuple[float, float]:
    """``(a, b)`` of ``P(win) = sigmoid(a * score + b)``, by Newton's method (maximum likelihood, no penalty)."""
    X = np.column_stack([score.astype(np.float64), np.ones(len(score))])
    t = y.astype(np.float64)
    w = np.zeros(2)
    for _ in range(iterations):
        p = sigmoid(X @ w)
        step = np.linalg.solve((X.T * (p * (1 - p))) @ X / len(t) + 1e-9 * np.eye(2), X.T @ (p - t) / len(t))
        w -= step
        if np.abs(step).max() < 1e-10:
            break
    return float(w[0]), float(w[1])


def position_terms(p: FloatArray, y: FloatArray) -> Dict[str, FloatArray]:
    """Each position's log-loss, Brier and accuracy term; a metric is the mean of its term."""
    q = np.clip(p, EPS, 1 - EPS)
    return {"log_loss": -(y * np.log(q) + (1 - y) * np.log(1 - q)), "brier": (p - y) ** 2,
            "accuracy": ((p >= 0.5) == (y >= 0.5)).astype(np.float64)}


def battle_bootstrap_weights(battle: IntArray, n_boot: int, seed: int) -> Tuple[IntArray, npt.NDArray[np.int64]]:
    """(each position's battle as 0..B-1, an ``[n_boot, B]`` matrix of how often each battle is drawn)."""
    _, inverse = np.unique(battle, return_inverse=True)
    n_battles = int(inverse.max()) + 1
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n_battles, size=(n_boot, n_battles))
    counts = np.zeros((n_boot, n_battles), dtype=np.int64)
    np.add.at(counts, (np.repeat(np.arange(n_boot), n_battles), draws.ravel()), 1)
    return inverse, counts


def score(probs: Mapping[str, FloatArray], y: FloatArray, battle: IntArray, baselines: Sequence[str] = BASELINES,
          n_boot: int = BOOTSTRAP, seed: int = 0) -> Dict[str, Any]:
    """Each model's metrics with a 95% interval from resampling battles, and the value net's paired difference to
    each of ``baselines`` (value net minus baseline) from the same resamples."""
    inverse, counts = battle_bootstrap_weights(battle, n_boot, seed)
    n_per_battle = np.bincount(inverse).astype(np.float64)
    denom = counts @ n_per_battle
    boot: Dict[str, Dict[str, FloatArray]] = {}
    out: Dict[str, Any] = {"positions": int(len(y)), "battles": int(len(n_per_battle)), "models": {}}
    for name, p in probs.items():
        terms = position_terms(p, y)
        boot[name] = {m: counts @ np.bincount(inverse, weights=v) / denom for m, v in terms.items()}
        out["models"][name] = {m: {"value": float(v.mean()), "ci95": _ci(boot[name][m])} for m, v in terms.items()}
    net = out["models"]["value_net"]
    for base in baselines:
        net["minus_" + base] = {m: {"value": net[m]["value"] - out["models"][base][m]["value"],
                                    "ci95": _ci(boot["value_net"][m] - boot[base][m])} for m in boot[base]}
    return out


def _ci(samples: FloatArray) -> List[float]:
    return [float(np.percentile(samples, 2.5)), float(np.percentile(samples, 97.5))]


def reliability(p: FloatArray, y: FloatArray, bins: int = 10) -> List[Dict[str, Any]]:
    """Equal-width bins of predicted P(win): positions, mean prediction, observed win rate."""
    which = np.minimum((p * bins).astype(int), bins - 1)
    rows = []
    for b in range(bins):
        mask = which == b
        rows.append({"bin": f"{b / bins:.1f}-{(b + 1) / bins:.1f}", "positions": int(mask.sum()),
                     "mean_p": float(p[mask].mean()) if mask.any() else None,
                     "win_rate": float(y[mask].mean()) if mask.any() else None})
    return rows


def evaluate(ds: ValueDataset, train_rows: IntArray, heldout_rows: IntArray, net_probs: FloatArray,
             n_boot: int = BOOTSTRAP, seed: int = 0) -> Dict[str, Any]:
    """The held-out comparison: the value net, the heuristic leaf score (and its unseen-adjusted variant) through a
    logistic fit on ``train_rows``, and the training base rate."""
    y = ds.y[heldout_rows].astype(np.float64)
    fits = {name: fit_logistic(getattr(ds, col)[train_rows], ds.y[train_rows])
            for name, col in (("heuristic", "heuristic"), ("heuristic_adj", "heuristic_adj"))}
    probs: Dict[str, FloatArray] = {"value_net": net_probs.astype(np.float64)}
    for name, (a, b) in fits.items():
        probs[name] = sigmoid(a * getattr(ds, name)[heldout_rows].astype(np.float64) + b)
    base_rate = float(ds.y[train_rows].mean())
    probs["base_rate"] = np.full(len(y), base_rate)
    battle = ds.battle_idx[heldout_rows].astype(np.int64)
    report: Dict[str, Any] = {
        "heuristic_fits": {k: {"a": a, "b": b} for k, (a, b) in fits.items()}, "train_base_rate": base_rate,
        "overall": score(probs, y, battle, n_boot=n_boot, seed=seed),
        "reliability": {k: reliability(probs[k], y) for k in ("value_net", *BASELINES)},
    }
    pair = {k: probs[k] for k in ("value_net", *BASELINES)}
    turn = ds.turn[heldout_rows]
    report["by_turn"] = {}
    for label, lo, hi in TURN_BUCKETS:
        m = (turn >= lo) & (turn <= hi)
        if m.any():
            report["by_turn"][label] = score({k: v[m] for k, v in pair.items()}, y[m], battle[m], n_boot=n_boot,
                                             seed=seed)
    opponent = np.asarray([display(ds.names[i]) for i in ds.opponent_idx[heldout_rows]])
    report["by_opponent"] = {}
    for name in sorted(set(opponent)):
        m = opponent == name
        report["by_opponent"][name] = score({k: v[m] for k, v in pair.items()}, y[m], battle[m], n_boot=n_boot,
                                            seed=seed)
    return report


# --- The run -----------------------------------------------------------------------------------------------------


@dataclass
class RunOptions:
    configs: Sequence[Config] = SWEEP
    max_epochs: int = 30
    patience: int = 8  # validation checks without a better log-loss
    seed: int = 0
    n_boot: int = BOOTSTRAP
    device: Optional[str] = None


def run(dataset: Union[str, Path], out_dir: Union[str, Path], opts: RunOptions,
        log: Callable[[str], None] = print) -> Dict[str, Any]:
    started = time.time()
    dev = torch.device(opts.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    t0 = time.perf_counter()
    ds = ValueDataset.load(dataset)
    load_seconds = time.perf_counter() - t0
    fit, val = validation_rows(ds)
    held = np.flatnonzero(ds.heldout)
    train_rows = np.flatnonzero(~ds.heldout)
    log(f"{len(ds):,} positions from {len(ds.battle_keys):,} battles: fit {len(fit):,}, validation {len(val):,}, "
        f"held out {len(held):,} ({int(ds.battle_heldout.sum()):,} battles). Loaded in {load_seconds:.0f} s; "
        f"device {dev}.")
    x = torch.from_numpy(ds.x).to(dev)
    y = torch.from_numpy(ds.y).to(dev)
    fit_t, val_t, held_t = (torch.from_numpy(r).to(dev) for r in (fit, val, held))
    sizes = Vocabs.load().sizes()

    sweep: List[Dict[str, Any]] = []
    best_model: Optional[ValueNet] = None
    for i, cfg in enumerate(opts.configs):
        model, info = train_config(cfg, sizes, x, y, fit_t, val_t, max_epochs=opts.max_epochs,
                                   patience=opts.patience, seed=opts.seed + i, log=log)
        sweep.append(info)
        if best_model is None or info["val_log_loss"] < min(s["val_log_loss"] for s in sweep[:-1]):
            best_model = model
    assert best_model is not None
    chosen = min(sweep, key=lambda s: s["val_log_loss"])
    log(f"Chosen: {chosen['config']['name']} (validation log-loss {chosen['val_log_loss']:.4f}, step "
        f"{chosen['best_step']}, epoch {chosen['best_epoch']})")
    net_probs = predict(best_model, x, held_t).double().cpu().numpy()
    if dev.type == "cuda":
        torch.cuda.synchronize()

    t1 = time.perf_counter()
    evaluation = evaluate(ds, train_rows, held, net_probs, n_boot=opts.n_boot, seed=opts.seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    torch.save({"kind": "value_net_v0", "encoder": enc.layout(), "vocab_sizes": sizes, "config": chosen["config"],
                "state_dict": {k: v.detach().cpu() for k, v in best_model.state_dict().items()}},
               str(out / "value_net.pt"))
    np.savez_compressed(out / "heldout_predictions.npz", rows=held, value_net=net_probs, y=ds.y[held],
                        battle=ds.battle_idx[held], turn=ds.turn[held])
    report: Dict[str, Any] = {
        "run_id": Path(out_dir).name,
        "device": str(dev), "gpu": torch.cuda.get_device_name(dev) if dev.type == "cuda" else None,
        "torch_version": torch.__version__, "python_version": platform.python_version(),
        "dataset": {"positions": len(ds), "battles": len(ds.battle_keys),
                    "heldout_battles": int(ds.battle_heldout.sum()), "heldout_positions": int(len(held)),
                    "fit_positions": int(len(fit)), "validation_positions": int(len(val)),
                    "validation_battles": int(len(np.unique(ds.battle_idx[val])))},
        "options": {"max_epochs": opts.max_epochs, "patience": opts.patience, "seed": opts.seed,
                    "bootstrap": opts.n_boot},
        "sweep": sweep, "chosen": chosen["config"]["name"], **evaluation,
        "seconds": {"load": round(load_seconds, 1), "train": round(sum(s["train_seconds"] for s in sweep), 1),
                    "evaluate": round(time.perf_counter() - t1, 1)},
    }
    report["seconds"]["wall"] = round(time.time() - started, 1)
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return report


def rescore(dataset: Union[str, Path], run_dir: Union[str, Path], n_boot: int = BOOTSTRAP) -> Dict[str, Any]:
    """Recomputes a run's held-out evaluation from its saved predictions (the same rows and probabilities) and
    rewrites the evaluation in its ``report.json``."""
    ds = ValueDataset.load(dataset)
    path = Path(run_dir) / "report.json"
    report: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    with np.load(Path(run_dir) / "heldout_predictions.npz") as saved:
        rows, net_probs = saved["rows"], saved["value_net"]
    if not np.array_equal(rows, np.flatnonzero(ds.heldout)):
        raise ValueError(f"{run_dir}'s held-out rows are not this dataset's")
    report.update(evaluate(ds, np.flatnonzero(~ds.heldout), rows, net_probs, n_boot=n_boot,
                           seed=report["options"]["seed"]))
    report["rescored"] = True
    path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Train and evaluate value net v0 (#198) without Modal.")
    p.add_argument("--dataset", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--configs", type=int, default=len(SWEEP), help="Train the first N configs of the sweep.")
    p.add_argument("--max-epochs", type=int, default=30)
    p.add_argument("--patience", type=int, default=8)
    p.add_argument("--bootstrap", type=int, default=BOOTSTRAP)
    p.add_argument("--device", default=None)
    p.add_argument("--rescore", action="store_true",
                   help="Score --out's saved heldout_predictions.npz again, with no training, and update its report.")
    args = p.parse_args(argv)
    if args.rescore:
        rescore(args.dataset, args.out, n_boot=args.bootstrap)
        return 0
    report = run(args.dataset, args.out, RunOptions(configs=SWEEP[:args.configs], max_epochs=args.max_epochs,
                                                    patience=args.patience, n_boot=args.bootstrap,
                                                    device=args.device))
    print(json.dumps({k: report[k] for k in ("chosen", "overall", "seconds")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
