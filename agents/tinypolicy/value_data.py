"""The value net's labeled dataset (#198, step 0): logged positions joined to their battle's result, each battle tagged
by its fast-sim fallbacks, and a 90/10 split by battle.

    python -m agents.tinypolicy.value_data --decisions data/decisions \\
        --out results/value-net-v0-2026-12-11 --dataset data/value-net-v0/dataset.npz --workers 3

Sources are the run directories under ``--decisions``: ``<run>/`` holds a run's decision shards and
``<run>.results.jsonl`` its per-battle records. A battle is joined to its record by ``battle_id`` within its run
directory and tagged:

- ``clean``: the record has both seats' fallback fields and both are 0;
- ``fallback``: either seat decided anything on the fast sim;
- ``unknown``: no record, or a record without the fallback fields.

Every log here predates the fallback audit (dbc88a9) and the Mewtwo timing fix (#196). Those runs counted fallbacks
from the agents' "using the fast sim" warnings, by agent name: that covers ``too_slow`` and ``engine_failed`` but not
the silent ones (a dead engine, or no opponent Pokémon the sim could play). In a mirror match both seats share a
name, so the count cannot be split by seat.

The dataset keeps only the battles a value net trains and is scored on: a win or a loss, tagged ``clean``, and not a
mirror match. A position's label is its side's outcome (1 win, 0 loss). The split holds out 10% of each matchup's kept
battles (the lowest ``blake2b(seed/run/battle_id)``) and is frozen to ``split.json`` in ``--out``; a later run reads it
back instead of drawing it again.

Writes ``--dataset`` (encoded positions as float16, the heuristic leaf score, and per-battle metadata) and, in
``--out``, ``audit.json``, ``audit.md`` and ``split.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

import numpy as np
import numpy.typing as npt

from agents.tinypolicy.encoder import INPUT_DIM
from arena.decision_log import SHARD_SUFFIX, read_decisions
from pkmn_engine.state import BattleState

TAGS = ("clean", "fallback", "unknown")
SPLIT_SEED = 198
HELDOUT_FRAC = 0.1
BINARY = {"win": 1.0, "loss": 0.0}
# The Arena names of the logged agents, as the results tables use them
DISPLAY = {"SearchBot-v1": "Mewtwo", "HeuristicBot-v0": "Alakazam", "MaxPowerBot": "Rampardos", "Arceus": "Arceus"}
UNSEEN_VALUE = 2.0  # heuristic_adj: what one healthy unrevealed opponent Pokémon is worth in evaluate_state's units

PathLike = Union[str, Path]


def display(name: str) -> str:
    return DISPLAY.get(name, name)


def heuristic_scores(bot: Any, state: BattleState) -> Tuple[float, float]:
    """Arceus's leaf score for ``state`` (``SearchBot.evaluate_state`` against ``SearchBot._opponent_view``, as
    ``agents.pokechamp.search`` calls it on the fast sim), and the same minus ``UNSEEN_VALUE`` per opponent Pokémon not
    seen yet. The opponent's view holds only revealed Pokémon, so the raw score leaves the unseen ones out."""
    if state.active_pokemon is None or state.opponent_active is None:
        return 0.0, 0.0
    opp_state = bot._opponent_view(state)
    raw = float(bot.evaluate_state(state, opp_state))
    team_size = state.opponent_team_size or len(state.team)
    unseen = max(0, team_size - len(opp_state.team))
    return raw, raw - UNSEEN_VALUE * unseen


# --- The dataset file --------------------------------------------------------------------------------------------


@dataclass
class ValueDataset:
    """Positions (one row each) and battles (one row each). ``battle_idx`` links a position to its battle."""

    x: npt.NDArray[np.float16]  # [n, INPUT_DIM]
    y: npt.NDArray[np.float32]  # [n]: 1 win, 0 loss, for the deciding side
    heuristic: npt.NDArray[np.float32]  # [n]: Arceus's leaf score
    heuristic_adj: npt.NDArray[np.float32]  # [n]: the same minus UNSEEN_VALUE per unseen opponent Pokémon
    turn: npt.NDArray[np.int16]  # [n]
    battle_idx: npt.NDArray[np.int32]  # [n]
    agent_idx: npt.NDArray[np.int8]  # [n]: into ``names``
    opponent_idx: npt.NDArray[np.int8]  # [n]: into ``names``
    own: npt.NDArray[np.bool_]  # [n]: the agent's own choice was played (False: the runner played a random move)
    names: List[str]  # agent names
    battle_keys: List[str]  # [b]: "run/battle_id"
    battle_source: List[str]  # [b]: the run directory
    battle_matchup: List[str]  # [b]: "Mewtwo v Alakazam" (challenger first)
    battle_heldout: npt.NDArray[np.bool_]  # [b]

    def __len__(self) -> int:
        return len(self.y)

    @property
    def heldout(self) -> npt.NDArray[np.bool_]:
        """[n]: each position's battle is held out."""
        return self.battle_heldout[self.battle_idx]

    def save(self, path: PathLike) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            Path(path), x=self.x, y=self.y, heuristic=self.heuristic, heuristic_adj=self.heuristic_adj, turn=self.turn,
            battle_idx=self.battle_idx, agent_idx=self.agent_idx, opponent_idx=self.opponent_idx, own=self.own,
            names=np.asarray(self.names), battle_keys=np.asarray(self.battle_keys),
            battle_source=np.asarray(self.battle_source), battle_matchup=np.asarray(self.battle_matchup),
            battle_heldout=self.battle_heldout,
        )

    @classmethod
    def load(cls, path: PathLike) -> ValueDataset:
        with np.load(Path(path), allow_pickle=False) as d:
            if d["x"].shape[1] != INPUT_DIM:
                raise ValueError(f"{path} holds {d['x'].shape[1]}-wide states; this encoder makes {INPUT_DIM}")
            return cls(
                x=d["x"], y=d["y"], heuristic=d["heuristic"], heuristic_adj=d["heuristic_adj"], turn=d["turn"],
                battle_idx=d["battle_idx"], agent_idx=d["agent_idx"], opponent_idx=d["opponent_idx"], own=d["own"],
                names=[str(s) for s in d["names"]], battle_keys=[str(s) for s in d["battle_keys"]],
                battle_source=[str(s) for s in d["battle_source"]],
                battle_matchup=[str(s) for s in d["battle_matchup"]], battle_heldout=d["battle_heldout"],
            )


# --- Records, tags and the split ---------------------------------------------------------------------------------


def run_dirs(decisions: PathLike) -> List[Path]:
    """The run directories under ``decisions``: those holding at least one decision shard."""
    root = Path(decisions)
    return sorted(d for d in root.iterdir() if d.is_dir() and any(d.glob(f"*{SHARD_SUFFIX}")))


def read_results(path: Path) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """A run's per-battle records by battle id, and how many ids appeared more than once (the last one is kept)."""
    records: Dict[str, Dict[str, Any]] = {}
    duplicates = 0
    if not path.exists():
        return records, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rec = json.loads(line)
                duplicates += rec["battle_id"] in records
                records[rec["battle_id"]] = rec
    return records, duplicates


def tag_battle(record: Optional[Mapping[str, Any]]) -> Tuple[str, int]:
    """(tag, fast-sim fallback decisions in the battle; -1 when not logged)."""
    if record is None or "challenger_fallbacks" not in record or "benchmark_fallbacks" not in record:
        return "unknown", -1
    c, b = int(record["challenger_fallbacks"]), int(record["benchmark_fallbacks"])
    # Before dbc88a9 (no reasons field) a mirror match's seats looked up one count by name: each field is the total
    n = c if record["challenger"] == record["benchmark"] and "challenger_fallback_reasons" not in record else c + b
    return ("fallback" if n > 0 else "clean"), n


def is_kept(record: Optional[Mapping[str, Any]]) -> bool:
    """The battle goes in the dataset: a win or a loss, tagged clean, and not a mirror match."""
    return (record is not None and record.get("outcome") in BINARY and tag_battle(record)[0] == "clean"
            and record["challenger"] != record["benchmark"])


def split_hash(seed: int, key: str) -> int:
    return int.from_bytes(hashlib.blake2b(f"{seed}/{key}".encode(), digest_size=8).digest(), "big")


def heldout_battles(battle_matchup: Mapping[str, str], seed: int = SPLIT_SEED,
                    frac: float = HELDOUT_FRAC) -> Dict[str, List[str]]:
    """The held-out battles of each matchup: the ``round(frac * n)`` with the lowest ``blake2b(seed/key)``."""
    by_matchup: Dict[str, List[str]] = defaultdict(list)
    for key, matchup in battle_matchup.items():
        by_matchup[matchup].append(key)
    out: Dict[str, List[str]] = {}
    for matchup, keys in sorted(by_matchup.items()):
        keys.sort(key=lambda k: (split_hash(seed, k), k))
        out[matchup] = sorted(keys[: int(round(frac * len(keys)))])
    return out


# --- Reading the logs --------------------------------------------------------------------------------------------


def _shard_task(args: Tuple[str, str, Set[str]]) -> Dict[str, Any]:
    """Reads one shard: per-battle counts for every battle, and the encoded positions of the ``keep`` battles."""
    path, source, keep = args
    from agents.tinypolicy.encoder import Encoder
    from agents.tinypolicy.vocab import Vocabs
    from agents.v1_search.agent import SearchBot
    from arena.decision_log import state_from_dict
    from pkmn_engine.deterministic import DeterministicEngine

    encoder = Encoder(Vocabs.load())
    bot = SearchBot(engine=DeterministicEngine(seed=0))  # evaluate_state never runs the engine
    battles: Dict[str, Dict[str, Any]] = {}
    xs: List[npt.NDArray[np.float16]] = []
    cols: Dict[str, List[Any]] = defaultdict(list)
    for row in read_decisions([path]):
        key = f"{row['run']}/{row['battle_id']}"
        b = battles.setdefault(key, {"source": source, "battle_id": row["battle_id"], "sides": {}, "positions": 0,
                                     "not_own": 0})
        side = row["side"]
        b["challenger"], b["benchmark"] = ((row["agent"], row["opponent"]) if side == "challenger"
                                           else (row["opponent"], row["agent"]))
        b["sides"][side] = row.get("outcome")
        b["positions"] += 1
        b["not_own"] += 0 if row.get("own") else 1
        if row["battle_id"] not in keep or row.get("outcome") not in BINARY:
            continue
        state = state_from_dict(row["state"])
        raw, adj = heuristic_scores(bot, state)
        xs.append(encoder.encode(state).astype(np.float16))
        cols["y"].append(BINARY[row["outcome"]])
        cols["heuristic"].append(raw)
        cols["heuristic_adj"].append(adj)
        cols["turn"].append(int(row.get("turn") or 0))
        cols["battle"].append(key)
        cols["agent"].append(row["agent"])
        cols["opponent"].append(row["opponent"])
        cols["own"].append(bool(row.get("own")))
    x = np.stack(xs) if xs else np.zeros((0, INPUT_DIM), dtype=np.float16)
    return {"battles": battles, "x": x, "cols": dict(cols)}


def build(decisions: PathLike, out_dir: PathLike, dataset_path: PathLike, workers: int = 1,
          split_path: Optional[PathLike] = None) -> Dict[str, Any]:
    """Tags every logged battle, encodes the kept ones, freezes (or reads back) the split, and writes the audit and
    the dataset. Returns the audit."""
    from concurrent.futures import ProcessPoolExecutor

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dirs = run_dirs(decisions)
    sources: Dict[str, Dict[str, Any]] = {}
    for d in dirs:
        records, duplicates = read_results(Path(decisions) / f"{d.name}.results.jsonl")
        sources[d.name] = {"records": records, "duplicate_records": duplicates,
                           "keep": {bid for bid, r in records.items() if is_kept(r)}}
    tasks = [(str(s), d.name, sources[d.name]["keep"]) for d in dirs for s in sorted(d.glob(f"*{SHARD_SUFFIX}"))]
    t0 = time.perf_counter()
    parts: List[Dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=max(1, min(workers, len(tasks)))) as pool:
        for i, part in enumerate(pool.map(_shard_task, tasks), 1):
            parts.append(part)
            print(f"  read {i}/{len(tasks)} shards ({time.perf_counter() - t0:.0f} s)", flush=True)

    battles: Dict[str, Dict[str, Any]] = {}
    for part in parts:
        for key, b in part["battles"].items():
            if key in battles:  # a battle's lines are all in one shard
                raise ValueError(f"battle {key} appears in more than one shard")
            battles[key] = b
    mismatched = 0
    for key, b in battles.items():
        record = sources[b["source"]]["records"].get(b["battle_id"])
        b["record"] = record is not None
        b["tag"], b["fallbacks"] = tag_battle(record)
        b["outcome"] = record.get("outcome") if record else b["sides"].get("challenger")
        b["mirror"] = b["challenger"] == b["benchmark"]
        b["kept"] = is_kept(record)
        if record is not None and "challenger" in b["sides"] and b["sides"]["challenger"] != record["outcome"]:
            mismatched += 1
        b["matchup"] = f"{display(b['challenger'])} v {display(b['benchmark'])}"

    split_file = Path(split_path) if split_path else out / "split.json"
    kept = {k: b["matchup"] for k, b in battles.items() if b["kept"]}
    if split_file.exists():
        frozen = json.loads(split_file.read_text(encoding="utf-8"))
        heldout = {k for keys in frozen["heldout"].values() for k in keys}
        if heldout - set(kept):
            raise ValueError(f"{len(heldout - set(kept))} held-out battles in {split_file} are not in the data")
        print(f"Read the frozen split from {split_file}", flush=True)
    else:
        by_matchup = heldout_battles(kept)
        heldout = {k for keys in by_matchup.values() for k in keys}
        split_file.write_text(json.dumps({
            "issue": 198, "seed": SPLIT_SEED, "heldout_frac": HELDOUT_FRAC,
            "battles": "labeled (win or loss), tagged clean, not a mirror match",
            "method": "per matchup, the round(0.1 * n) battles with the lowest "
                      "blake2b(f'{seed}/{run}/{battle_id}', digest_size=8) (agents.tinypolicy.value_data.split_hash)",
            "kept_battles": len(kept), "heldout_battles": len(heldout), "heldout": by_matchup,
        }, indent=1) + "\n", encoding="utf-8")
        print(f"Froze the split to {split_file}", flush=True)
    for key, b in battles.items():
        b["heldout"] = key in heldout

    audit = make_audit(dirs, sources, battles, mismatched)
    audit["read_seconds"] = round(time.perf_counter() - t0, 1)
    (out / "audit.json").write_text(json.dumps(audit, indent=1) + "\n", encoding="utf-8")
    (out / "audit.md").write_text(audit_markdown(audit), encoding="utf-8")
    assemble(parts, battles).save(dataset_path)
    print(f"Wrote {dataset_path}", flush=True)
    return audit


def assemble(parts: Sequence[Mapping[str, Any]], battles: Mapping[str, Mapping[str, Any]]) -> ValueDataset:
    keys = sorted({k for p in parts for k in p["cols"].get("battle", [])})
    index = {k: i for i, k in enumerate(keys)}
    names = sorted({n for p in parts for c in ("agent", "opponent") for n in p["cols"].get(c, [])})
    name_idx = {n: i for i, n in enumerate(names)}

    def cols(c: str) -> List[Any]:
        return [v for p in parts for v in p["cols"].get(c, [])]

    return ValueDataset(
        x=np.concatenate([p["x"] for p in parts], axis=0),
        y=np.asarray(cols("y"), dtype=np.float32),
        heuristic=np.asarray(cols("heuristic"), dtype=np.float32),
        heuristic_adj=np.asarray(cols("heuristic_adj"), dtype=np.float32),
        turn=np.asarray(cols("turn"), dtype=np.int16),
        battle_idx=np.asarray([index[k] for k in cols("battle")], dtype=np.int32),
        agent_idx=np.asarray([name_idx[n] for n in cols("agent")], dtype=np.int8),
        opponent_idx=np.asarray([name_idx[n] for n in cols("opponent")], dtype=np.int8),
        own=np.asarray(cols("own"), dtype=np.bool_),
        names=names,
        battle_keys=keys,
        battle_source=[battles[k]["source"] for k in keys],
        battle_matchup=[battles[k]["matchup"] for k in keys],
        battle_heldout=np.asarray([battles[k]["heldout"] for k in keys], dtype=np.bool_),
    )


# --- The audit ---------------------------------------------------------------------------------------------------


def make_audit(dirs: Sequence[Path], sources: Mapping[str, Mapping[str, Any]],
               battles: Mapping[str, Mapping[str, Any]], mismatched: int) -> Dict[str, Any]:
    rows = []
    for d in dirs:
        bs = [b for b in battles.values() if b["source"] == d.name]
        records = sources[d.name]["records"]
        labeled = [b for b in bs if b["outcome"] in BINARY]
        tags = Counter(b["tag"] for b in labeled)
        by_agent: Dict[str, Dict[str, int]] = defaultdict(lambda: {"decisions": 0, "battles": 0})
        for b in bs:
            rec = records.get(b["battle_id"])
            for seat in ("challenger", "benchmark"):
                n = int(rec.get(f"{seat}_fallbacks", 0)) if rec else 0
                if n and not b["mirror"]:
                    by_agent[display(rec[seat])]["decisions"] += n
                    by_agent[display(rec[seat])]["battles"] += 1
            if b["mirror"] and b["fallbacks"] > 0:
                by_agent[display(b["challenger"]) + " (both seats)"]["decisions"] += b["fallbacks"]
                by_agent[display(b["challenger"]) + " (both seats)"]["battles"] += 1
        rows.append({
            "source": d.name,
            "matchup": Counter(b["matchup"] for b in bs).most_common(1)[0][0] if bs else "",
            "mirror": any(b["mirror"] for b in bs),
            "sides_logged": dict(Counter("+".join(sorted(b["sides"])) for b in bs)),
            "battles_in_log": len(bs),
            "battles_in_results": len(records),
            "duplicate_records": sources[d.name]["duplicate_records"],
            "battles_joined": sum(1 for b in bs if b["record"]),
            "results_without_log": len(set(records) - {b["battle_id"] for b in bs}),
            "positions": sum(b["positions"] for b in bs),
            "positions_not_own": sum(b["not_own"] for b in bs),
            "draw_battles": len(bs) - len(labeled),
            "fallback_fields": f"{sum(1 for r in records.values() if 'challenger_fallbacks' in r)}/{len(records)}",
            "labeled_battles": len(labeled),
            "clean": tags["clean"], "fallback": tags["fallback"], "unknown": tags["unknown"],
            "fallback_decisions": sum(max(b["fallbacks"], 0) for b in bs),
            "fallbacks_by_agent": dict(by_agent),
            "kept_battles": sum(1 for b in bs if b["kept"]),
            "kept_positions": sum(b["positions"] for b in bs if b["kept"]),
            "heldout_battles": sum(1 for b in bs if b["heldout"]),
        })
    total = {k: sum(r[k] for r in rows) for k in (
        "battles_in_log", "battles_in_results", "battles_joined", "results_without_log", "positions",
        "positions_not_own", "draw_battles", "labeled_battles", "clean", "fallback", "unknown", "fallback_decisions",
        "kept_battles", "kept_positions", "heldout_battles")}
    split: Dict[str, Counter[str]] = defaultdict(Counter)
    for b in battles.values():
        if b["kept"]:
            split[b["matchup"]]["heldout" if b["heldout"] else "train"] += 1
    return {"sources": rows, "total": total, "outcome_mismatches": mismatched,
            "split_by_matchup": {m: dict(c) for m, c in sorted(split.items())}}


def _md_table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def audit_markdown(audit: Mapping[str, Any]) -> str:
    def n(v: int) -> str:
        return f"{v:,}"

    rows, t = audit["sources"], audit["total"]
    kept_positions = sum(r["kept_positions"] for r in rows)
    parts = [
        "# Value net v0: data audit (#198, step 0)\n\n",
        "Every log predates the Mewtwo timing fix (#196). Kept: a win or a loss, tagged clean, not a mirror match.\n\n",
        _md_table(
            ["source", "matchup", "battles (log / results / joined)", "positions", "labeled", "clean", "fallback",
             "unknown", "fallback decisions (battles)", "kept battles", "kept positions", "held out"],
            [[r["source"], r["matchup"] + (" (mirror)" if r["mirror"] else ""),
              f"{n(r['battles_in_log'])} / {n(r['battles_in_results'])} / {n(r['battles_joined'])}",
              n(r["positions"]), n(r["labeled_battles"]), n(r["clean"]), n(r["fallback"]), n(r["unknown"]),
              ", ".join(f"{a} {n(v['decisions'])} ({n(v['battles'])})" for a, v in r["fallbacks_by_agent"].items())
              or "0", n(r["kept_battles"]), n(r["kept_positions"]), n(r["heldout_battles"])] for r in rows]
            + [["**total**", "", f"{n(t['battles_in_log'])} / {n(t['battles_in_results'])} / "
                f"{n(t['battles_joined'])}", n(t["positions"]), n(t["labeled_battles"]), n(t["clean"]),
                n(t["fallback"]), n(t["unknown"]), n(t["fallback_decisions"]), n(t["kept_battles"]),
                n(kept_positions), n(t["heldout_battles"])]]),
        "\n## Split by matchup (kept battles)\n\n",
        _md_table(["matchup", "train battles", "held-out battles"],
                  [[m, n(c.get("train", 0)), n(c.get("heldout", 0))] for m, c in audit["split_by_matchup"].items()]),
        f"\nDrawn battles (no label): {n(t['draw_battles'])}. Positions where the runner played a random move instead "
        f"of the agent's (`own` false, kept: the state is still a real position): {n(t['positions_not_own'])}. "
        f"Battle records with no log: {n(t['results_without_log'])}. Logged outcome disagreeing with the record: "
        f"{audit['outcome_mismatches']}.\n",
    ]
    return "".join(parts)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="The value net's data audit, labeled dataset and frozen split (#198).")
    p.add_argument("--decisions", default="data/decisions", help="Directory of run directories and results files.")
    p.add_argument("--out", required=True, help="Where audit.json, audit.md and split.json go.")
    p.add_argument("--dataset", required=True, help="Where the encoded dataset (.npz) goes.")
    p.add_argument("--split", default=None, help="A frozen split.json to reuse (default: <out>/split.json).")
    p.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = p.parse_args(argv)
    print(audit_markdown(build(args.decisions, args.out, args.dataset, args.workers, args.split)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
