"""Value net v1's move-ranking target (#198): a net that scores the 13 action slots, trained to order the sibling root
moves the way Arceus's search orders them. The target comes from the search's values, not from who won.

    python -m agents.tinypolicy.rank_net --dataset data/rank-v1/dataset.npz --out /tmp/rank-net --loss listwise

The net is value net v0's (``value_net.ValueNet``: embeddings of every token id and the features, through an MLP) with
13 outputs, one per slot of ``actions.py``, and the illegal slots masked from the legal mask in the input.

The values are in ``SearchBot.evaluate_state``'s units, where a battle end in a sim is +-1000, so each is clipped to
``+-clip`` first; ``temperature`` sets how far apart two values must be to count as a clear preference. The defaults
come from the 10-battle dry run (``results/value-net-v1-2026-12-12/``), not from tuning: siblings are close, with a
median spread of 1.36 units between a decision's best and worst root value and a median gap of 0.18 between the best
two, so ``temperature`` 0.5, ``margin`` 0.1 and ``clip`` 10 (90% of root values were between -1.3 and 8.4). Over a
decision's siblings (the slots with a value):

- ``listwise``: cross-entropy from ``softmax(clip(v) / temperature)`` to ``softmax(scores)``;
- ``pairwise`` (RankNet): for each pair of siblings whose values differ by at least ``margin``, binary cross-entropy of
  ``sigmoid(s_i - s_j)`` against ``sigmoid((clip(v_i) - clip(v_j)) / temperature)``, or against 1 with ``hard``.

Scores: top-1 agreement with the best root value, the share of sibling pairs (at least ``margin`` apart) put in the
search's order, and agreement with the move Arceus played (its depth-2 pick, which the root values can disagree with),
each next to chance. Training checks validation every ``eval_every`` steps, keeps the best check's weights, and scores
the held-out battles once at the end. Writes ``rank_net.pt`` and ``report.json`` in ``--out``.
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
from agents.tinypolicy.actions import N_SLOTS
from agents.tinypolicy.rank_data import RankDataset, is_heldout
from agents.tinypolicy.value_net import ValueNet
from agents.tinypolicy.vocab import Vocabs

LOSSES = ("listwise", "pairwise")
CLIP = 10.0
TEMPERATURE = 0.5
MARGIN = 0.1
VAL_SEED = 1198  # the validation battles, drawn from the training battles; the held-out split uses 198
VAL_FRAC = 0.1
MASKED = -1e9

IntArray = npt.NDArray[np.int64]


class RankNet(ValueNet):
    """``ValueNet`` with one output per action slot; ``forward`` returns ``[batch, 13]`` scores, illegal slots at
    ``MASKED``."""

    def __init__(self, sizes: Mapping[str, int], d_embed: int = 16, hidden: Sequence[int] = (128, 128),
                 dropout: float = 0.0, id_dropout: float = 0.0):
        super().__init__(sizes, d_embed=d_embed, hidden=hidden, dropout=dropout, id_dropout=id_dropout)
        last = self.mlp[-1]
        assert isinstance(last, nn.Linear)
        self.mlp[-1] = nn.Linear(last.in_features, N_SLOTS)

    def forward(self, x: Tensor) -> Tensor:
        scores = super().forward(x)  # [batch, 13]: ValueNet squeezes a last dimension of 1 only
        legal = x[:, enc.MASK_START:enc.MASK_START + N_SLOTS] > 0.5
        return scores.masked_fill(~legal, MASKED)


# --- Targets and losses ------------------------------------------------------------------------------------------


def sibling_mask(values: Tensor, scores: Optional[Tensor] = None) -> Tensor:
    """[batch, 13]: the slots with a value, and legal in ``scores`` when given."""
    mask = ~torch.isnan(values)
    if scores is not None:
        mask &= scores > MASKED / 2
    return mask


def target_distribution(values: Tensor, mask: Tensor, clip: float = CLIP, temperature: float = TEMPERATURE) -> Tensor:
    """[batch, 13]: ``softmax(clip(v) / temperature)`` over each row's siblings, 0 elsewhere."""
    z = values.nan_to_num(0.0).clamp(-clip, clip) / temperature
    return torch.softmax(z.masked_fill(~mask, -math.inf), dim=1).nan_to_num(0.0)


def listwise_loss(scores: Tensor, values: Tensor, clip: float = CLIP, temperature: float = TEMPERATURE) -> Tensor:
    """Mean over rows of the cross-entropy from the search's distribution over siblings to ``softmax(scores)`` over
    the same siblings. Rows with fewer than two siblings are left out."""
    mask = sibling_mask(values, scores)
    rows = mask.sum(dim=1) >= 2
    if not bool(rows.any()):
        return scores.sum() * 0.0
    mask, scores, values = mask[rows], scores[rows], values[rows]
    target = target_distribution(values, mask, clip, temperature)
    log_p = torch.log_softmax(scores.masked_fill(~mask, -math.inf), dim=1)
    return -(target * log_p.masked_fill(~mask, 0.0)).sum(dim=1).mean()


def pair_terms(values: Tensor, mask: Tensor, clip: float = CLIP, margin: float = MARGIN
               ) -> Tuple[Tensor, Tensor]:
    """(``[batch, 13, 13]`` value differences ``clip(v_i) - clip(v_j)``, mask of the pairs ``i < j`` that are both
    siblings and at least ``margin`` apart)."""
    v = values.nan_to_num(0.0).clamp(-clip, clip)
    diff = v.unsqueeze(2) - v.unsqueeze(1)
    both = mask.unsqueeze(2) & mask.unsqueeze(1)
    upper = torch.triu(torch.ones(N_SLOTS, N_SLOTS, dtype=torch.bool, device=values.device), diagonal=1)
    return diff, both & upper & (diff.abs() >= margin)


def pairwise_loss(scores: Tensor, values: Tensor, clip: float = CLIP, temperature: float = TEMPERATURE,
                  margin: float = MARGIN, hard: bool = False) -> Tensor:
    """RankNet over sibling pairs: per row, the mean binary cross-entropy of ``sigmoid(s_i - s_j)`` against
    ``sigmoid(dv / temperature)`` (or ``dv > 0`` with ``hard``); then the mean over rows with at least one pair."""
    mask = sibling_mask(values, scores)
    diff, pairs = pair_terms(values, mask, clip, margin)
    target = (diff > 0).float() if hard else torch.sigmoid(diff / temperature)
    s = scores.masked_fill(~mask, 0.0)
    logits = s.unsqueeze(2) - s.unsqueeze(1)
    bce = F.binary_cross_entropy_with_logits(logits, target, reduction="none") * pairs
    n = pairs.sum(dim=(1, 2))
    rows = n > 0
    if not bool(rows.any()):
        return scores.sum() * 0.0
    return (bce.sum(dim=(1, 2))[rows] / n[rows]).mean()


def loss_fn(name: str, scores: Tensor, values: Tensor, clip: float, temperature: float, margin: float,
            hard: bool = False) -> Tensor:
    if name == "listwise":
        return listwise_loss(scores, values, clip, temperature)
    if name == "pairwise":
        return pairwise_loss(scores, values, clip, temperature, margin, hard)
    raise ValueError(f"unknown loss {name!r}: use one of {LOSSES}")


def rank_metrics(scores: Tensor, values: Tensor, chosen: Tensor, margin: float = MARGIN,
                 clip: float = CLIP) -> Dict[str, float]:
    """Top-1 agreement with the best root value, sibling pairs in the search's order, agreement with the played
    slot, and the chance rate of each (a uniform pick among the siblings; half the pairs)."""
    mask = sibling_mask(values, scores)
    masked = scores.masked_fill(~mask, -math.inf)
    pick = masked.argmax(dim=1)
    best = values.nan_to_num(-math.inf).masked_fill(~mask, -math.inf).argmax(dim=1)  # first max, as the search
    k = mask.sum(dim=1).clamp(min=1).float()
    diff, pairs = pair_terms(values, mask, clip, margin)
    s = scores.masked_fill(~mask, 0.0)
    sdiff = s.unsqueeze(2) - s.unsqueeze(1)
    right = ((sdiff * diff) > 0) & pairs
    played = chosen >= 0
    return {
        "rows": float(len(scores)),
        "siblings_mean": float(k.mean()),
        "top1_best": float((pick == best).float().mean()),
        "top1_chance": float((1.0 / k).mean()),
        "pair_accuracy": float(right.sum() / pairs.sum().clamp(min=1)),
        "pairs": float(pairs.sum()),
        "played_agreement": float((pick[played] == chosen[played]).float().mean()) if bool(played.any()) else math.nan,
    }


# --- Training ----------------------------------------------------------------------------------------------------


@dataclass
class TrainOptions:
    loss: str = "listwise"
    clip: float = CLIP
    temperature: float = TEMPERATURE
    margin: float = MARGIN
    hard: bool = False
    hidden: Tuple[int, ...] = (256, 256)
    d_embed: int = 16
    dropout: float = 0.3
    id_dropout: float = 0.5
    weight_decay: float = 0.1
    lr: float = 3e-4
    batch_size: int = 512
    max_steps: int = 20_000
    eval_every: int = 200
    patience: int = 10  # validation checks without a better loss
    seed: int = 0
    device: Optional[str] = None


def split_rows(ds: RankDataset) -> Tuple[IntArray, IntArray, IntArray]:
    """(fit, validation, held-out) rows: validation is 10% of the training battles, by battle, on another seed."""
    val_battle = np.asarray([is_heldout(k, seed=VAL_SEED, frac=VAL_FRAC) for k in ds.battle_keys], dtype=bool)
    held = ds.heldout
    val = val_battle[ds.battle_idx] & ~held if len(ds) else np.zeros(0, dtype=bool)
    return np.flatnonzero(~held & ~val), np.flatnonzero(val), np.flatnonzero(held)


def evaluate(model: nn.Module, x: Tensor, values: Tensor, chosen: Tensor, rows: Tensor, opts: TrainOptions,
             batch: int = 4096) -> Dict[str, float]:
    """The loss of ``opts.loss`` and ``rank_metrics`` over ``rows``."""
    if len(rows) == 0:
        return {"rows": 0.0}
    model.eval()
    with torch.no_grad():
        scores = torch.cat([model(x[rows[i:i + batch]].float()) for i in range(0, len(rows), batch)])
    v, c = values[rows], chosen[rows]
    out = {"loss": float(loss_fn(opts.loss, scores, v, opts.clip, opts.temperature, opts.margin, opts.hard))}
    out.update(rank_metrics(scores, v, c, opts.margin, opts.clip))
    return {k: round(val, 5) for k, val in out.items()}


def train(ds: RankDataset, opts: TrainOptions, log: Callable[[str], None] = print
          ) -> Tuple[RankNet, Dict[str, Any]]:
    """Trains one ``RankNet``; returns it at its best validation check (the last step without a validation set),
    with the history and the held-out scores."""
    torch.manual_seed(opts.seed)
    dev = torch.device(opts.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    fit, val, held = split_rows(ds)
    if len(fit) == 0:
        raise ValueError("no training rows")
    x = torch.from_numpy(ds.x).to(dev)
    values = torch.from_numpy(ds.values).to(dev)
    chosen = torch.from_numpy(ds.chosen.astype(np.int64)).to(dev)
    fit_t, val_t, held_t = (torch.from_numpy(r).to(dev) for r in (fit, val, held))
    model = RankNet(Vocabs.load().sizes(), d_embed=opts.d_embed, hidden=opts.hidden, dropout=opts.dropout,
                    id_dropout=opts.id_dropout).to(dev)
    optim = torch.optim.AdamW(model.parameters(), lr=opts.lr, weight_decay=opts.weight_decay)
    gen = torch.Generator(device=dev).manual_seed(opts.seed)
    log(f"{len(ds):,} decisions from {len(ds.battle_keys):,} battles: fit {len(fit):,}, validation {len(val):,}, "
        f"held out {len(held):,}; loss {opts.loss}; device {dev}.")
    history: List[Dict[str, Any]] = []
    best: Dict[str, Any] = {"loss": math.inf, "step": 0, "check": 0}
    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    t0 = time.perf_counter()
    running, seen = 0.0, 0
    for step in range(1, opts.max_steps + 1):
        model.train()
        rows = fit_t[torch.randint(len(fit_t), (min(opts.batch_size, len(fit_t)),), generator=gen, device=dev)]
        loss = loss_fn(opts.loss, model(x[rows].float()), values[rows], opts.clip, opts.temperature, opts.margin,
                       opts.hard)
        optim.zero_grad(set_to_none=True)
        torch.autograd.backward(loss)
        optim.step()
        running += float(loss.detach()) * len(rows)
        seen += len(rows)
        if step % opts.eval_every == 0 or step == opts.max_steps:
            check: Dict[str, Any] = {"step": step, "train_loss": round(running / max(seen, 1), 5),
                                     "seconds": round(time.perf_counter() - t0, 1)}
            running, seen = 0.0, 0
            if len(val_t):
                check["val"] = evaluate(model, x, values, chosen, val_t, opts)
                score = check["val"]["loss"]
            else:
                score = -step  # no validation set: keep the last step
            history.append(check)
            log(f"  step {step}: train {check['train_loss']:.4f}"
                + (f", val {check['val']['loss']:.4f}, top-1 {check['val']['top1_best']:.3f}" if len(val_t) else ""))
            if score < best["loss"]:
                best = {"loss": score, "step": step, "check": len(history)}
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            elif len(history) - best["check"] >= opts.patience:
                break
    model.load_state_dict(best_state)
    report = {
        "options": asdict(opts),
        "rows": {"fit": int(len(fit)), "validation": int(len(val)), "heldout": int(len(held))},
        "best_step": best["step"], "history": history,
        "validation": evaluate(model, x, values, chosen, val_t, opts) if len(val_t) else None,
        "heldout": evaluate(model, x, values, chosen, held_t, opts) if len(held_t) else None,
        "params": sum(p.numel() for p in model.parameters()),
        "train_seconds": round(time.perf_counter() - t0, 1), "device": str(dev),
    }
    return model, report


def run(dataset: Union[str, Path], out_dir: Union[str, Path], opts: TrainOptions,
        log: Callable[[str], None] = print) -> Dict[str, Any]:
    ds = RankDataset.load(dataset)
    model, report = train(ds, opts, log)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    torch.save({"kind": "rank_net_v1", "encoder": enc.layout(), "vocab_sizes": Vocabs.load().sizes(),
                "options": report["options"],
                "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()}}, str(out / "rank_net.pt"))
    report.update(dataset=str(dataset), torch_version=torch.__version__, python_version=platform.python_version())
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    d = TrainOptions()
    p = argparse.ArgumentParser(description="Train value net v1's move-ranking net on rank_data's dataset (#198).")
    p.add_argument("--dataset", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--loss", choices=LOSSES, default=d.loss)
    p.add_argument("--clip", type=float, default=d.clip)
    p.add_argument("--temperature", type=float, default=d.temperature)
    p.add_argument("--margin", type=float, default=d.margin)
    p.add_argument("--hard", action="store_true", help="Pairwise: target 1 for the better sibling, not a sigmoid.")
    p.add_argument("--hidden", default=",".join(map(str, d.hidden)), help="MLP widths, comma-separated.")
    p.add_argument("--lr", type=float, default=d.lr)
    p.add_argument("--batch-size", type=int, default=d.batch_size)
    p.add_argument("--max-steps", type=int, default=d.max_steps)
    p.add_argument("--eval-every", type=int, default=d.eval_every)
    p.add_argument("--patience", type=int, default=d.patience)
    p.add_argument("--seed", type=int, default=d.seed)
    p.add_argument("--device", default=None)
    args = p.parse_args(argv)
    opts = TrainOptions(loss=args.loss, clip=args.clip, temperature=args.temperature, margin=args.margin,
                        hard=args.hard, hidden=tuple(int(h) for h in args.hidden.split(",") if h), lr=args.lr,
                        batch_size=args.batch_size, max_steps=args.max_steps, eval_every=args.eval_every,
                        patience=args.patience, seed=args.seed, device=args.device)
    report = run(args.dataset, args.out, opts)
    print(json.dumps({k: report[k] for k in ("rows", "best_step", "validation", "heldout", "train_seconds")},
                     indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
