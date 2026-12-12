"""Value net v1's move-ranking dataset (#198): each logged Arceus decision with its root search values per action slot.

    python -m agents.tinypolicy.rank_data --decisions data/rank-selfplay --dataset data/rank-v1/dataset.npz \\
        --out results/rank-v1

Reads every run directory under ``--decisions`` (``rank_selfplay.py`` writes them). The target is how Arceus's own
search ranks the sibling moves at the root, not who won, so a line is kept when:

- it has a ``search`` (``agents/arceus_traced``) and ``own`` is True (the runner played the agent's move);
- the search ran on Showdown's simulator (``engine`` ``showdown``, not a fast-sim fallback);
- the deciding seat had no fast-sim fallback in that battle (the line's ``fallbacks``); with ``--clean-battles``,
  neither seat did;
- at least two searched candidates are legal action slots (``actions.slots``) and their values are not all equal.

A kept decision is one row: the encoded state and, for each of the 13 slots, the root value (``search.values``: every
candidate's, so all siblings compare; NaN where the slot is not a searched candidate), the deeper value of the kept
candidates (``deep_values``), the mean over the opponent's replies (``pair_values``), the slot played, and the slot
with the best root value (the first, as the search breaks ties).

A battle is held out when ``blake2b(198/run/battle_id)`` falls in the lowest 10% of its range, so both sides of a
mirror match stay together and adding battles never moves one between train and held out. Writes ``--dataset``
(``.npz``) and ``audit.json`` in ``--out``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import numpy.typing as npt

from agents.tinypolicy.actions import N_SLOTS
from agents.tinypolicy.encoder import INPUT_DIM
from agents.tinypolicy.value_data import HELDOUT_FRAC, SPLIT_SEED, display, run_dirs, split_hash
from arena.decision_log import SHARD_SUFFIX, read_decisions

PathLike = Union[str, Path]
SIDES = ("challenger", "benchmark")
DROPS = ("no_search", "not_own", "fast_engine", "seat_fallback", "other_seat_fallback", "too_few_slots",
         "flat_values")


def is_heldout(key: str, seed: int = SPLIT_SEED, frac: float = HELDOUT_FRAC) -> bool:
    """The battle ``key`` (``run/battle_id``) is held out: its hash is in the lowest ``frac`` of the range."""
    return split_hash(seed, key) < frac * 2 ** 64


@dataclass
class RankDataset:
    """Decisions (one row each) and battles (one row each). ``battle_idx`` links a decision to its battle. Slot
    arrays are ``[n, 13]`` in ``actions.py``'s slot order, NaN where the slot has no value."""

    x: npt.NDArray[np.float16]  # [n, INPUT_DIM]
    values: npt.NDArray[np.float32]  # [n, 13]: root search value of each searched sibling
    deep: npt.NDArray[np.float32]  # [n, 13]: deeper value of the siblings the pruned search kept
    mean_reply: npt.NDArray[np.float32]  # [n, 13]: mean over the opponent's root replies
    chosen: npt.NDArray[np.int8]  # [n]: the slot played (-1: no slot)
    best: npt.NDArray[np.int8]  # [n]: the slot with the best root value
    turn: npt.NDArray[np.int16]  # [n]
    side: npt.NDArray[np.int8]  # [n]: 0 challenger, 1 benchmark
    battle_idx: npt.NDArray[np.int32]  # [n]
    battle_keys: List[str]  # [b]: "run/battle_id"
    battle_matchup: List[str]  # [b]: "Arceus v Arceus" (challenger first)
    battle_tag: List[str]  # [b]: "clean" or "fallback" (either seat)
    battle_heldout: npt.NDArray[np.bool_]  # [b]

    def __len__(self) -> int:
        return len(self.chosen)

    @property
    def mask(self) -> npt.NDArray[np.bool_]:
        """[n, 13]: the slots with a root value (the siblings a row ranks)."""
        return ~np.isnan(self.values)

    @property
    def heldout(self) -> npt.NDArray[np.bool_]:
        """[n]: each decision's battle is held out."""
        return self.battle_heldout[self.battle_idx]

    def save(self, path: PathLike) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            Path(path), x=self.x, values=self.values, deep=self.deep, mean_reply=self.mean_reply, chosen=self.chosen,
            best=self.best, turn=self.turn, side=self.side, battle_idx=self.battle_idx,
            battle_keys=np.asarray(self.battle_keys), battle_matchup=np.asarray(self.battle_matchup),
            battle_tag=np.asarray(self.battle_tag), battle_heldout=self.battle_heldout,
        )

    @classmethod
    def load(cls, path: PathLike) -> RankDataset:
        with np.load(Path(path), allow_pickle=False) as d:
            if d["x"].shape[1] != INPUT_DIM:
                raise ValueError(f"{path} holds {d['x'].shape[1]}-wide states; this encoder makes {INPUT_DIM}")
            return cls(
                x=d["x"], values=d["values"], deep=d["deep"], mean_reply=d["mean_reply"], chosen=d["chosen"],
                best=d["best"], turn=d["turn"], side=d["side"], battle_idx=d["battle_idx"],
                battle_keys=[str(s) for s in d["battle_keys"]], battle_matchup=[str(s) for s in d["battle_matchup"]],
                battle_tag=[str(s) for s in d["battle_tag"]], battle_heldout=d["battle_heldout"],
            )


# --- One line --------------------------------------------------------------------------------------------------


def drop_reason(row: Mapping[str, Any], clean_battles: bool = False) -> Optional[str]:
    """Why a line is left out before its state is decoded, or None to go on (``DROPS`` lists the reasons)."""
    search = row.get("search")
    if search is None:
        return "no_search"
    if not row.get("own"):
        return "not_own"
    if search.get("engine") != "showdown":
        return "fast_engine"
    fallbacks = row.get("fallbacks")
    if fallbacks is None:
        return "seat_fallback"  # a line from before the fallbacks field: its seat's fallbacks are unknown
    side = row["side"]
    if sum(fallbacks.get(side, {}).values()):
        return "seat_fallback"
    other = SIDES[1 - SIDES.index(side)]
    if clean_battles and sum(fallbacks.get(other, {}).values()):
        return "other_seat_fallback"
    return None


def slot_values(search: Mapping[str, Any], slot_of: Any, legal: npt.NDArray[np.bool_]
                ) -> Tuple[npt.NDArray[np.float32], npt.NDArray[np.float32], npt.NDArray[np.float32], int, int]:
    """(root values, deep values, mean over replies) per slot, NaN where empty; the slot with the best root value
    (the first, as ``minimax`` breaks ties; -1 when none); and how many candidates had no legal slot.
    ``slot_of`` maps an ``Action`` to its slot or None."""
    from arena.decision_log import action_from_json

    values = np.full(N_SLOTS, np.nan, dtype=np.float32)
    deep = np.full(N_SLOTS, np.nan, dtype=np.float32)
    mean_reply = np.full(N_SLOTS, np.nan, dtype=np.float32)
    pairs = search.get("pair_values")
    deeps = search.get("deep_values") or [None] * len(search["candidates"])
    best, best_value, unmapped = -1, -math.inf, 0
    for i, (cand, value) in enumerate(zip(search["candidates"], search["values"])):
        slot = slot_of(action_from_json(cand))
        if slot is None or not legal[slot]:
            unmapped += 1
            continue
        values[slot] = value
        if deeps[i] is not None:
            deep[slot] = deeps[i]
        if pairs:
            mean_reply[slot] = float(np.mean(pairs[i]))
        if value > best_value:
            best, best_value = slot, value
    return values, deep, mean_reply, best, unmapped


def _shard_task(args: Tuple[str, str, bool]) -> Dict[str, Any]:
    """Reads one shard: the kept rows and the drop counts."""
    path, source, clean_battles = args
    from agents.tinypolicy.encoder import Encoder
    from agents.tinypolicy.vocab import Vocabs
    from arena.decision_log import action_from_json, state_from_dict

    encoder = Encoder(Vocabs.load())
    drops: Counter[str] = Counter()
    lines = 0
    unmapped = 0
    xs: List[npt.NDArray[np.float16]] = []
    cols: Dict[str, List[Any]] = {k: [] for k in ("values", "deep", "mean_reply", "chosen", "best", "turn", "side",
                                                  "battle", "matchup", "tag")}
    for row in read_decisions([path]):
        lines += 1
        reason = drop_reason(row, clean_battles)
        if reason is not None:
            drops[reason] += 1
            continue
        state = state_from_dict(row["state"])
        x, space = encoder.encode_with_slots(state)
        values, deep, mean_reply, best, missing = slot_values(row["search"], space.slot_of, space.mask)
        unmapped += missing
        known = values[~np.isnan(values)]
        if len(known) < 2:
            drops["too_few_slots"] += 1
            continue
        if float(known.max() - known.min()) == 0.0:
            drops["flat_values"] += 1
            continue
        chosen = space.slot_of(action_from_json(row["chosen"])) if row.get("chosen") else None
        fallbacks = row["fallbacks"]
        challenger, benchmark = ((row["agent"], row["opponent"]) if row["side"] == "challenger"
                                 else (row["opponent"], row["agent"]))
        xs.append(x.astype(np.float16))
        cols["values"].append(values)
        cols["deep"].append(deep)
        cols["mean_reply"].append(mean_reply)
        cols["chosen"].append(-1 if chosen is None else chosen)
        cols["best"].append(best)
        cols["turn"].append(int(row.get("turn") or 0))
        cols["side"].append(SIDES.index(row["side"]))
        cols["battle"].append(f"{row['run']}/{row['battle_id']}")
        cols["matchup"].append(f"{display(challenger)} v {display(benchmark)}")
        cols["tag"].append("fallback" if any(sum(f.values()) for f in fallbacks.values()) else "clean")
    x_all = np.stack(xs) if xs else np.zeros((0, INPUT_DIM), dtype=np.float16)
    return {"source": source, "lines": lines, "drops": dict(drops), "unmapped": unmapped, "x": x_all, "cols": cols}


def assemble(parts: Sequence[Mapping[str, Any]]) -> RankDataset:
    def col(name: str) -> List[Any]:
        return [v for p in parts for v in p["cols"][name]]

    keys = col("battle")
    battle_keys = sorted(set(keys))
    index = {k: i for i, k in enumerate(battle_keys)}
    matchup: Dict[str, str] = {}
    tag: Dict[str, str] = {}
    for k, m, t in zip(keys, col("matchup"), col("tag")):
        matchup[k], tag[k] = m, t

    def slots(name: str) -> npt.NDArray[np.float32]:
        rows = col(name)
        return np.stack(rows).astype(np.float32) if rows else np.zeros((0, N_SLOTS), dtype=np.float32)

    return RankDataset(
        x=np.concatenate([p["x"] for p in parts], axis=0) if parts else np.zeros((0, INPUT_DIM), dtype=np.float16),
        values=slots("values"), deep=slots("deep"), mean_reply=slots("mean_reply"),
        chosen=np.asarray(col("chosen"), dtype=np.int8), best=np.asarray(col("best"), dtype=np.int8),
        turn=np.asarray(col("turn"), dtype=np.int16), side=np.asarray(col("side"), dtype=np.int8),
        battle_idx=np.asarray([index[k] for k in keys], dtype=np.int32),
        battle_keys=battle_keys, battle_matchup=[matchup[k] for k in battle_keys],
        battle_tag=[tag[k] for k in battle_keys],
        battle_heldout=np.asarray([is_heldout(k) for k in battle_keys], dtype=np.bool_),
    )


def build(decisions: PathLike, dataset_path: PathLike, out_dir: Optional[PathLike] = None, workers: int = 1,
          clean_battles: bool = False) -> Dict[str, Any]:
    """Reads every shard under ``decisions``, writes the dataset (and ``audit.json`` in ``out_dir``), and returns the
    audit."""
    from concurrent.futures import ProcessPoolExecutor

    tasks = [(str(s), d.name, clean_battles) for d in run_dirs(decisions) for s in sorted(d.glob(f"*{SHARD_SUFFIX}"))]
    t0 = time.perf_counter()
    if workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=min(workers, len(tasks))) as pool:
            parts = list(pool.map(_shard_task, tasks))
    else:
        parts = [_shard_task(t) for t in tasks]
    ds = assemble(parts)
    ds.save(dataset_path)
    drops: Counter[str] = Counter()
    for p in parts:
        drops.update(p["drops"])
    siblings = ds.mask.sum(axis=1)
    audit = {
        "issue": 198, "decisions": str(decisions), "dataset": str(dataset_path), "clean_battles": clean_battles,
        "shards": len(tasks), "lines": sum(p["lines"] for p in parts), "kept": len(ds),
        "dropped": {r: drops.get(r, 0) for r in DROPS},
        "candidates_without_a_legal_slot": sum(p["unmapped"] for p in parts),
        "battles": len(ds.battle_keys), "heldout_battles": int(ds.battle_heldout.sum()),
        "heldout_decisions": int(ds.heldout.sum()),
        "battle_tags": dict(Counter(ds.battle_tag)), "matchups": dict(Counter(ds.battle_matchup)),
        "siblings_mean": round(float(siblings.mean()), 2) if len(ds) else None,
        "played_is_best_root": round(float(np.mean(ds.chosen == ds.best)), 4) if len(ds) else None,
        "seconds": round(time.perf_counter() - t0, 1),
    }
    if out_dir is not None:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "audit.json").write_text(json.dumps(audit, indent=1) + "\n", encoding="utf-8")
    return audit


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Value net v1's move-ranking dataset from rank_selfplay's logs (#198).")
    p.add_argument("--decisions", required=True, help="rank_selfplay's --out: run directories and their records.")
    p.add_argument("--dataset", required=True, help="Where the dataset (.npz) goes.")
    p.add_argument("--out", default=None, help="Where audit.json goes.")
    p.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    p.add_argument("--clean-battles", action="store_true",
                   help="Keep only battles where neither seat fell back (default: the deciding seat did not).")
    args = p.parse_args(argv)
    print(json.dumps(build(args.decisions, args.dataset, args.out, args.workers, args.clean_battles), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
