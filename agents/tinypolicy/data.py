"""Behaviour-cloning examples from the decision log (#171): encoded states, the teacher's slot and the outcome.

A line of the log (``arena/decision_log.py``) becomes an example when the agent's own choice was played (``own``), the
battle has an outcome, and the choice has a slot in the action space. ``split_by_battle`` assigns whole battles to
the validation set, never single decisions, by a hash of the battle's key, so a battle stays on the same side of the
split as the data grows.
"""

from __future__ import annotations

import json
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple, Union

import numpy as np
import numpy.typing as npt

from agents.tinypolicy.encoder import INPUT_DIM, Encoder
from arena.decision_log import action_from_json, read_decisions, state_from_dict

SCORES = {"win": 1.0, "loss": 0.0, "draw": 0.5}
MAX_EXACT_ID = 2048  # float16 holds every integer up to here exactly, so token ids survive the compact storage

IntArray = npt.NDArray[np.int64]


@dataclass
class Examples:
    x: npt.NDArray[np.float16]  # [n, INPUT_DIM]: encoded states, stored as float16 to halve the memory
    slot: IntArray  # [n]: the teacher's slot
    value: npt.NDArray[np.float32]  # [n]: 1 for a win, 0 for a loss, 0.5 for a draw
    n_legal: IntArray  # [n]: how many slots were legal
    battle: List[str] = field(default_factory=list)  # [n]: "run/battle_id"
    agent: List[str] = field(default_factory=list)  # [n]: the teacher's name
    turn: Optional[IntArray] = None  # [n]: the turn of the decision (None in a cache written before #176)
    length: Optional[IntArray] = None  # [n]: the battle's last turn (None in a cache written before #176)

    def __len__(self) -> int:
        return len(self.slot)

    def subset(self, idx: Sequence[int]) -> Examples:
        rows = np.asarray(idx, dtype=np.int64)
        return Examples(self.x[rows], self.slot[rows], self.value[rows], self.n_legal[rows],
                        [self.battle[i] for i in rows], [self.agent[i] for i in rows],
                        None if self.turn is None else self.turn[rows],
                        None if self.length is None else self.length[rows])

    def save(self, path: Union[str, Path]) -> None:
        extra: Dict[str, Any] = {} if self.turn is None or self.length is None else {"turn": self.turn, "length": self.length}
        np.savez_compressed(Path(path), x=self.x, slot=self.slot, value=self.value, n_legal=self.n_legal,
                            battle=np.asarray(self.battle), agent=np.asarray(self.agent), **extra)

    @classmethod
    def load(cls, path: Union[str, Path]) -> Examples:
        with np.load(Path(path), allow_pickle=False) as d:
            if d["x"].shape[1] != INPUT_DIM:
                raise ValueError(f"{path} holds {d['x'].shape[1]}-wide states; this encoder makes {INPUT_DIM}")
            return cls(d["x"], d["slot"], d["value"], d["n_legal"], [str(b) for b in d["battle"]],
                       [str(a) for a in d["agent"]], d["turn"] if "turn" in d else None,
                       d["length"] if "length" in d else None)


def battle_key(row: Mapping[str, Any]) -> str:
    return f"{row['run']}/{row['battle_id']}"


def examples_from_rows(rows: Iterable[Mapping[str, Any]], encoder: Encoder, agents: Optional[Sequence[str]] = None,
                       limit: Optional[int] = None) -> Tuple[Examples, Dict[str, int]]:
    """Encodes the usable lines, and counts why the others were left out. ``agents``, when given, keeps only the
    decisions of the agents it names."""
    if max(len(t) for t in (encoder.vocabs.species, encoder.vocabs.moves, encoder.vocabs.items,
                            encoder.vocabs.abilities, encoder.vocabs.types)) > MAX_EXACT_ID:
        raise ValueError(f"a token table is larger than {MAX_EXACT_ID}, which float16 storage cannot hold exactly")
    counts: Counter[str] = Counter()
    xs: List[npt.NDArray[np.float16]] = []
    slots: List[int] = []
    values: List[float] = []
    n_legal: List[int] = []
    battles: List[str] = []
    names: List[str] = []
    turns: List[int] = []
    lengths: List[int] = []
    for row in rows:
        counts["lines"] += 1
        if agents is not None and row.get("agent") not in agents:
            counts["other agent"] += 1
            continue
        if not row.get("own"):
            counts["random move played"] += 1
            continue
        if row.get("chosen") is None:
            counts["no choice"] += 1
            continue
        if row.get("outcome") not in SCORES:
            counts["no outcome"] += 1
            continue
        state = state_from_dict(row["state"])
        x, space = encoder.encode_with_slots(state)
        slot = space.slot_of(action_from_json(row["chosen"]))
        if slot is None or not space.mask[slot]:
            counts["choice has no legal slot"] += 1
            continue
        xs.append(x.astype(np.float16))
        slots.append(slot)
        values.append(SCORES[row["outcome"]])
        n_legal.append(int(space.mask.sum()))
        battles.append(battle_key(row))
        names.append(str(row.get("agent")))
        turns.append(int(row.get("turn") or 0))
        lengths.append(int(row.get("turns") or 0))
        counts["examples"] += 1
        if limit is not None and len(slots) >= limit:
            break
    x16 = np.stack(xs) if xs else np.zeros((0, INPUT_DIM), dtype=np.float16)
    examples = Examples(x16, np.asarray(slots, dtype=np.int64), np.asarray(values, dtype=np.float32),
                        np.asarray(n_legal, dtype=np.int64), battles, names,
                        np.asarray(turns, dtype=np.int64), np.asarray(lengths, dtype=np.int64))
    return examples, dict(counts)


def fallback_sides(results: Union[str, Path]) -> Set[Tuple[str, str]]:
    """(battle_id, side) pairs where that side's agent fell back to a cheaper engine, from the ``--results-jsonl`` of
    the run (``challenger_fallbacks`` or ``benchmark_fallbacks`` above zero). Mewtwo does this on a crowded machine."""
    out: Set[Tuple[str, str]] = set()
    with open(results, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            for side in ("challenger", "benchmark"):
                if (r.get(f"{side}_fallbacks") or 0) > 0:
                    out.add((str(r["battle_id"]), side))
    return out


def load_examples(paths: Iterable[Union[str, Path]], encoder: Encoder, agents: Optional[Sequence[str]] = None,
                  limit: Optional[int] = None,
                  drop_fallbacks: Optional[Mapping[Union[str, Path], Union[str, Path]]] = None,
                  ) -> Tuple[Examples, Dict[str, int]]:
    """``examples_from_rows`` over the decision files or directories in ``paths``. ``drop_fallbacks`` maps a path in
    ``paths`` to the results file of the run that wrote it; the decisions of a side in a battle that fell back
    (see ``fallback_sides``) are left out, and counted as ``fallback``."""
    drop = {Path(k).resolve(): fallback_sides(v) for k, v in (drop_fallbacks or {}).items()}
    if not drop:
        return examples_from_rows(read_decisions(paths), encoder, agents, limit)
    dropped = [0]

    def rows() -> Iterator[Dict[str, Any]]:
        for path in paths:
            bad = drop.get(Path(path).resolve())
            for row in read_decisions([path]):
                if bad and (str(row.get("battle_id")), str(row.get("side"))) in bad:
                    dropped[0] += 1
                    continue
                yield row

    examples, counts = examples_from_rows(rows(), encoder, agents, limit)
    counts["fallback"] = dropped[0]
    return examples, counts


def split_by_battle(battles: Sequence[str], val_frac: float, seed: int = 0) -> Tuple[IntArray, IntArray]:
    """(train, validation) example indices. A battle goes to validation when a hash of (seed, battle) falls below
    ``val_frac``, so each battle lands wholly on one side, and the same side every time."""
    in_val = {b: zlib.crc32(f"{seed}/{b}".encode()) / 2**32 < val_frac for b in set(battles)}
    val = np.asarray([i for i, b in enumerate(battles) if in_val[b]], dtype=np.int64)
    train = np.asarray([i for i, b in enumerate(battles) if not in_val[b]], dtype=np.int64)
    return train, val
