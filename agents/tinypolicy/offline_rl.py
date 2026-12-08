"""Offline RL on the decision log (#176): outcome returns, a held-out value baseline, and per-example weights.

Behaviour cloning copies every teacher decision. Advantage-weighted BC (the family Metamon's recipes belong to) weights
each decision's cross-entropy by ``exp(A / beta)``, with the advantage ``A = G - V(s)``: ``G`` is the battle's outcome
(+1 win, -1 loss, 0 draw), discounted by ``gamma`` per turn left, and ``V`` the value head's estimate of that return.

The value head of a network trained on the same decisions memorises them (training accuracy 99.6%, held-out 62.5% in
the first BC run), which would drive every training advantage to zero. So ``V`` comes from cross-fitting: the training
battles split into folds, and each decision's ``V`` is the prediction of a value-only network trained on the other
folds, taken at the epoch where that fold's loss was lowest.

Modes of ``make_weights``:

- ``awbc``: ``exp((G - V) / beta)``, the advantage-weighted regression weight;
- ``return``: ``exp(G / beta)``, the same with no baseline (a control that needs no value network);
- ``filter``: 1 for decisions of battles the teacher won, 0 otherwise (filtered BC).

Weights are clipped at ``max_weight`` and scaled to a mean of 1 over the training decisions, so the learning rate
means what it does for plain BC.
"""

from __future__ import annotations

import copy
import math
import zlib
from typing import Any, Dict, List, Optional

import numpy as np
import numpy.typing as npt
import torch
import torch.nn.functional as F

from agents.tinypolicy.data import Examples, IntArray
from agents.tinypolicy.model import ModelConfig, TinyPolicyNet

FloatArray = npt.NDArray[np.float32]
MODES = ("awbc", "return", "filter")


def returns(ex: Examples, gamma: float = 1.0) -> FloatArray:
    """Each decision's return in [-1, 1]: +1 for a win, -1 for a loss, 0 for a draw, times ``gamma`` once per turn
    left in the battle (needs the ``turn`` and ``length`` fields; ``gamma`` 1 needs neither)."""
    sign = (2.0 * ex.value - 1.0).astype(np.float32)
    if gamma >= 1.0:
        return sign
    if ex.turn is None or ex.length is None:
        raise ValueError("discounting needs turn numbers: the cache predates #176, delete it and re-encode")
    left = np.maximum(ex.length - ex.turn, 0).astype(np.float64)
    discounted: FloatArray = (sign * np.power(gamma, left)).astype(np.float32)
    return discounted


@torch.no_grad()
def predict_value(model: TinyPolicyNet, ex: Examples, idx: IntArray, device: torch.device,
                  batch_size: int = 2048) -> FloatArray:
    """The value head's win probability on each example in ``idx``."""
    model.eval()
    out: FloatArray = np.zeros(len(idx), dtype=np.float32)
    for start in range(0, len(idx), batch_size):
        rows = idx[start:start + batch_size]
        x = torch.from_numpy(ex.x[rows].astype(np.float32)).to(device)
        out[start:start + len(rows)] = torch.sigmoid(model(x)[1]).cpu().numpy()
    return out


def _bce(p: FloatArray, target: FloatArray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(target * np.log(p) + (1 - target) * np.log(1 - p)))


def _fold_of(battles: List[str], n_folds: int, seed: int) -> Dict[str, int]:
    return {b: zlib.crc32(f"{seed}/fold/{b}".encode()) % n_folds for b in set(battles)}


def cross_fit_values(ex: Examples, train_idx: IntArray, val_idx: IntArray, target: FloatArray, config: ModelConfig, *,
                     folds: int = 2, epochs: int = 6, batch_size: int = 256, lr: float = 3e-4, weight_decay: float = 0.3,
                     device: Optional[torch.device] = None, seed: int = 0,
                     log: Any = None) -> tuple[FloatArray, Dict[str, Any]]:
    """Held-out value estimates for the training decisions (and an averaged estimate for ``val_idx``), as win
    probabilities in an array the length of ``ex``. ``target`` is the value head's target in [0, 1] per example.
    Returns the array (NaN for decisions in neither index) and a report: per fold the best epoch and its loss, the
    pooled held-out loss and accuracy, and the loss of always predicting the base rate."""
    device = device or torch.device("cpu")
    fold_of = _fold_of([ex.battle[i] for i in train_idx], folds, seed)
    fold_ids = np.asarray([fold_of[ex.battle[i]] for i in train_idx])
    v = np.full(len(ex), np.nan, dtype=np.float32)
    val_sum = np.zeros(len(val_idx), dtype=np.float64)
    report: Dict[str, Any] = {"folds": []}
    for f in range(folds):
        fit_idx = train_idx[fold_ids != f]
        hold_idx = train_idx[fold_ids == f]
        torch.manual_seed(seed + f)
        model = TinyPolicyNet(copy.deepcopy(config)).to(device)
        opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
        rng = np.random.default_rng(seed + f)
        best_loss, best_epoch = math.inf, 0
        best_hold = np.zeros(len(hold_idx), dtype=np.float32)
        best_val = np.zeros(len(val_idx), dtype=np.float32)
        for epoch in range(1, epochs + 1):
            model.train()
            order = rng.permutation(fit_idx)
            for i in range(0, len(order), batch_size):
                rows = order[i:i + batch_size]
                x = torch.from_numpy(ex.x[rows].astype(np.float32)).to(device)
                z = torch.from_numpy(target[rows]).to(device)
                loss = F.binary_cross_entropy_with_logits(model(x)[1], z)
                opt.zero_grad(set_to_none=True)
                torch.autograd.backward(loss)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
            hold = predict_value(model, ex, hold_idx, device)
            loss_hold = _bce(hold, target[hold_idx])
            if log:
                log(f"  value fold {f} epoch {epoch}: held-out BCE {loss_hold:.4f}")
            if loss_hold < best_loss:
                best_loss, best_epoch, best_hold = loss_hold, epoch, hold
                best_val = predict_value(model, ex, val_idx, device) if len(val_idx) else best_val
        v[hold_idx] = best_hold
        val_sum += best_val
        report["folds"].append({"fold": f, "best_epoch": best_epoch, "held_out_bce": best_loss,
                                "fit_examples": int(len(fit_idx)), "held_out_examples": int(len(hold_idx))})
    if len(val_idx):
        v[val_idx] = (val_sum / folds).astype(np.float32)
    oof = v[train_idx]
    base = float(np.mean(target[train_idx]))
    sure = np.abs(target[train_idx] - 0.5) > 1e-6
    report["oof_bce"] = _bce(oof, target[train_idx])
    report["base_rate_bce"] = _bce(np.full_like(oof, base), target[train_idx])
    report["oof_accuracy"] = float(np.mean(((oof > 0.5) == (target[train_idx] > 0.5))[sure])) if sure.any() else float("nan")
    if len(val_idx):
        report["val_bce"] = _bce(v[val_idx], target[val_idx])
        report["val_accuracy"] = float(np.mean((v[val_idx] > 0.5) == (target[val_idx] > 0.5)))
    return v, report


def make_weights(ex: Examples, train_idx: IntArray, mode: str, *, ret: FloatArray, v: Optional[FloatArray] = None,
                 beta: float = 0.5, max_weight: float = 20.0) -> FloatArray:
    """Per-example loss weights for ``mode`` (see the module docstring), as an array the length of ``ex``, scaled to
    a mean of 1 over ``train_idx``. ``awbc`` needs ``v``, the held-out win probabilities from ``cross_fit_values``."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if mode == "filter":
        w = (ex.value > 0.5).astype(np.float64)
    else:
        if mode == "awbc":
            if v is None or np.isnan(v).any():
                raise ValueError("awbc needs a value estimate for every example")
            adv = ret - (2.0 * v - 1.0)
        else:
            adv = ret
        w = np.minimum(np.exp(adv.astype(np.float64) / beta), max_weight)
    mean = float(np.mean(w[train_idx]))
    if mean <= 0:
        raise ValueError("every training weight is zero")
    return (w / mean).astype(np.float32)


def weight_summary(w: FloatArray, idx: IntArray, ex: Examples) -> Dict[str, float]:
    """How concentrated the weights are: the effective share of examples (``sum(w)^2 / (n * sum(w^2))``) and the
    mean weight on decisions from won and from lost battles."""
    wi = w[idx].astype(np.float64)
    won = ex.value[idx] > 0.5
    lost = ex.value[idx] < 0.5
    return {
        "effective_share": float(wi.sum() ** 2 / (len(wi) * (wi ** 2).sum())),
        "mean_weight_won": float(wi[won].mean()) if won.any() else float("nan"),
        "mean_weight_lost": float(wi[lost].mean()) if lost.any() else float("nan"),
        "max_weight": float(wi.max()),
    }
