"""Does value net v0 change Arceus's moves? A decision-change audit (#198, after #202's offline comparison).

    SHOWDOWN_DIR=$PWD/.showdown python -m agents.tinypolicy.value_audit --decisions data/decisions \\
        --checkpoint value_net.pt --work /tmp/audit --n 2000 --workers 4 \\
        --out results/value-net-v0-2026-12-11/decision-audit.json

Decisions: Arceus's own, in the held-out battles of ``split.json``, where it searches: at least two legal actions and an
opponent on the field (``PokeChampNoLLM.choose_action`` answers the rest without a search). ``--n`` of them are drawn
at random (seed 198).

Each decision is searched four times with Arceus's fixed settings (``agents.arceus.agent``) on ``ShowdownSimEngine``,
which draws every sampled set and roll from ``engine.rng``. Each search starts that stream from the decision's seed, so
two searches play the same sims wherever they play the same pairs, and differ only where the leaf scores send them
apart. The four leaf scores:

- ``current``: ``SearchBot.evaluate_state``, Arceus's leaf score;
- ``unseen_adj``: the same minus 2 per opponent Pokémon not seen yet (``value_data.UNSEEN_VALUE``);
- ``value_net``: the net's P(win) for the leaf as the agent would see it (the opponent moves drawn from a sampled set
  removed; the encoder already hides sampled items, abilities and Tera types), in the leaf score's units through the
  training battles' logistic fit, ``(logit p - b) / a`` (``report.json``'s ``heuristic_fits``);
- ``current_reseeded``: the current score from another seed, for how often Arceus's own sampling changes its move.

A finished battle scores +-1000 in every variant (``search._terminal_value``).

During the ``current`` search every leaf it scores is also scored by the net. Per decision, the Spearman rank
correlation between the two over those leaves (removing a decision's mean does not change it), and pooled over
decisions after removing each decision's mean from each score.

``--work`` keeps one JSON line per decision and one ``.npz`` of leaf scores per decision, so a stopped run resumes.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import numpy.typing as npt

from agents.tinypolicy.value_data import UNSEEN_VALUE, display
from arena.decision_log import action_from_json, read_decisions, shard_paths
from arena.stats import wilson_interval
from pkmn_engine.state import BattleState, PokemonState

SEED = 198
VARIANTS = ("current", "unseen_adj", "value_net", "current_reseeded")
ARCEUS = "Arceus"
DEFAULT_SPLIT = "results/value-net-v0-2026-12-11/split.json"
DEFAULT_REPORT = "results/value-net-v0-2026-12-11/report.json"

PathLike = Union[str, Path]
FloatArray = npt.NDArray[np.float64]
Position = Tuple[BattleState, BattleState]


def decision_seed(key: str, salt: str = "") -> int:
    return int.from_bytes(hashlib.blake2b(f"{SEED}/{key}{salt}".encode(), digest_size=4).digest(), "big") & 0x7fffffff


def agent_view(state: BattleState) -> BattleState:
    """``state`` without the opponent moves a sampled set filled in, as a logged state would hold it. A shallow copy;
    ``state`` is not changed."""
    theirs = list(state.opponent_revealed_team)
    if state.opponent_active is not None and all(p is not state.opponent_active for p in theirs):
        theirs.append(state.opponent_active)
    if not any(m.sampled for p in theirs for m in p.moves):
        return state
    copies: Dict[int, PokemonState] = {}
    for p in theirs:
        c = copy.copy(p)
        c.moves = [m for m in p.moves if not m.sampled]
        copies[id(p)] = c
    view = copy.copy(state)
    view.opponent_revealed_team = [copies[id(p)] for p in state.opponent_revealed_team]
    view.opponent_active = None if state.opponent_active is None else copies[id(state.opponent_active)]
    return view


def unseen(state: BattleState, opp_state: BattleState) -> int:
    """Opponent Pokémon not seen yet, as ``value_data.heuristic_scores`` counts them."""
    return max(0, (state.opponent_team_size or len(state.team)) - len(opp_state.team))


# --- Picking the decisions ---------------------------------------------------------------------------------------


def pick_decisions(decisions: PathLike, split: PathLike, n: int, seed: int = SEED) -> Tuple[List[Dict[str, Any]],
                                                                                            Dict[str, int]]:
    """``n`` of Arceus's searched decisions in the held-out battles, drawn at random, and counts of the pool."""
    frozen = json.loads(Path(split).read_text(encoding="utf-8"))
    heldout = {k for keys in frozen["heldout"].values() for k in keys}
    runs = {k.split("/", 1)[0] for k in heldout}
    shards = [p for d in sorted(Path(decisions).iterdir()) if d.is_dir() for p in shard_paths([d])
              if any(p.name.startswith(r) for r in runs)]
    counts: Dict[str, int] = defaultdict(int)
    pool: List[Dict[str, Any]] = []
    position: Dict[str, int] = defaultdict(int)
    for row in read_decisions(shards):
        key = f"{row['run']}/{row['battle_id']}"
        if key not in heldout or row["agent"] != ARCEUS:
            continue
        index = position[key]
        position[key] += 1
        counts["arceus_decisions"] += 1
        if len(row["legal"]) < 2:
            counts["one_legal_action"] += 1
            continue
        if row["state"]["opponent_active"] is None:
            counts["no_opponent_active"] += 1
            continue
        pool.append({"key": key, "index": index, "turn": row["turn"], "opponent": display(row["opponent"]),
                     "legal": len(row["legal"]), "logged": row["chosen"], "own": row["own"], "state": row["state"]})
    counts["battles"] = len(position)
    counts["searched_pool"] = len(pool)
    pool.sort(key=lambda r: (r["key"], r["index"]))
    rng = np.random.default_rng(seed)
    chosen = sorted(rng.choice(len(pool), size=min(n, len(pool)), replace=False).tolist())
    return [pool[i] for i in chosen], dict(counts)


# --- One process's searches --------------------------------------------------------------------------------------


class Auditor:
    """A process's engine, net and evaluators."""

    def __init__(self, checkpoint: PathLike, fit: Tuple[float, float], sim_workers: int):
        import torch

        from agents.tinypolicy import encoder as enc
        from agents.tinypolicy.encoder import Encoder
        from agents.tinypolicy.value_net import ValueNet
        from agents.tinypolicy.vocab import Vocabs
        from pkmn_engine.showdown_sim import ShowdownSimEngine, available

        if not available():
            raise RuntimeError("Showdown's simulator is not installed: set SHOWDOWN_DIR (Arceus searches on it)")
        torch.set_num_threads(1)
        ckpt = torch.load(str(checkpoint), map_location="cpu")
        if ckpt["encoder"] != enc.layout():
            raise ValueError(f"{checkpoint} was trained on another encoder layout")
        cfg = ckpt["config"]
        self.net = ValueNet(ckpt["vocab_sizes"], d_embed=cfg["d_embed"], hidden=tuple(cfg["hidden"]),
                            dropout=cfg["dropout"])
        self.net.load_state_dict(ckpt["state_dict"])
        self.net.eval()
        self.encoder = Encoder(Vocabs.load())
        self.a, self.b = fit
        self.sim_workers = sim_workers
        self.engine = ShowdownSimEngine(seed=0, workers=sim_workers)

    def encode(self, states: Sequence[BattleState]) -> FloatArray:
        """The net's inputs; no rows when a round's every sim ended the battle (no leaf to score)."""
        from agents.tinypolicy.encoder import INPUT_DIM

        if not states:
            return np.zeros((0, INPUT_DIM))
        return np.stack([self.encoder.encode(agent_view(s)).astype(np.float64) for s in states])

    def net_logits(self, x: FloatArray) -> FloatArray:
        import torch

        if not len(x):
            return np.zeros(0)
        with torch.no_grad():
            out: FloatArray = self.net(torch.from_numpy(x).float()).double().numpy()
        return out

    def net_scores(self, positions: List[Position]) -> List[float]:
        """The net's leaf values in the leaf score's units."""
        logits = self.net_logits(self.encode([s for s, _ in positions]))
        return [float(v) for v in (logits - self.b) / self.a]

    def search(self, state: BattleState, variant: str, seed: int,
               record: Optional[List[Tuple[float, FloatArray, int]]] = None) -> str:
        """Arceus's choice for ``state`` with ``variant``'s leaf score, its engine stream started at ``seed``.
        ``record`` gets each scored leaf: (the current leaf score, the leaf encoded for the net, turns below the
        root)."""
        from agents.arceus import agent as arceus
        from agents.pokechamp.search import describe_action, heuristic_roles, minimax, mixed_reduce

        roles = heuristic_roles(self.engine, None, True)
        current: Callable[[BattleState, BattleState], float] = roles.evaluate
        if variant == "unseen_adj":
            roles.evaluate = lambda s, o: current(s, o) - UNSEEN_VALUE * unseen(s, o)
        elif variant == "value_net":
            roles.evaluate = lambda s, o: self.net_scores([(s, o)])[0]
            roles.evaluate_many = self.net_scores
        elif record is not None:
            root = state.turn_number

            def recorded(s: BattleState, o: BattleState) -> float:
                value = current(s, o)
                record.append((value, self.encoder.encode(agent_view(s)).astype(np.float64), s.turn_number - root))
                return value

            roles.evaluate = recorded
        self.engine.rng.seed(seed)
        action = minimax(state, arceus.DEPTH, roles, self.engine, reduce=mixed_reduce(arceus.LAMBDA),
                         samples=arceus.SAMPLES, top_k=arceus.TOP_K, samples2=arceus.SAMPLES2,
                         top_k_replies=arceus.TOP_K_REPLIES)
        return describe_action(action)

    def audit(self, decision: Mapping[str, Any], leaves_dir: Path) -> Dict[str, Any]:
        from agents.pokechamp.search import describe_action
        from arena.decision_log import state_from_dict
        from pkmn_engine.showdown_sim import ShowdownSimEngine

        key = f"{decision['key']}#{decision['index']}"
        out: Dict[str, Any] = {k: decision[k] for k in ("key", "index", "turn", "opponent", "legal", "own")}
        out["logged"] = None if decision["logged"] is None else describe_action(action_from_json(decision["logged"]))
        record: List[Tuple[float, FloatArray, int]] = []
        seconds: Dict[str, float] = {}
        try:
            for variant in VARIANTS:
                t0 = time.perf_counter()
                seed = decision_seed(key, "/reseeded" if variant == "current_reseeded" else "")
                out[variant] = self.search(state_from_dict(decision["state"]), variant, seed,
                                           record if variant == "current" else None)
                seconds[variant] = round(time.perf_counter() - t0, 3)
        except Exception as e:  # RuntimeError: the simulator could not play the position (Arceus uses the fast sim)
            out["error"] = f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:300]}"
            if not self.engine.alive:
                self.engine.kill()
                self.engine = ShowdownSimEngine(seed=0, workers=self.sim_workers)
            return out
        out["seconds"] = seconds
        heuristic = np.asarray([v for v, _, _ in record])
        net = self.net_logits(np.stack([x for _, x, _ in record]) if record else np.zeros((0, 0)))
        depth = np.asarray([d for _, _, d in record], dtype=np.int8)
        np.savez_compressed(leaves_dir / f"{safe_name(key)}.npz", heuristic=heuristic.astype(np.float32),
                            net_logit=net.astype(np.float32), depth=depth)
        out["leaves"] = int(len(record))
        out["leaves_turn1"] = int((depth == 1).sum())
        out["spearman"] = spearman(heuristic, net)
        out["spearman_turn1"] = spearman(heuristic[depth == 1], net[depth == 1])
        return out


def safe_name(key: str) -> str:
    return key.replace("/", "__").replace("#", "_")


def spearman(x: FloatArray, y: FloatArray) -> Optional[float]:
    """Spearman's rho with ties averaged; None with fewer than 3 points or a constant side."""
    from scipy.stats import rankdata

    if len(x) < 3 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return None
    rx, ry = rankdata(x), rankdata(y)
    return float(np.corrcoef(rx, ry)[0, 1])


_AUDITOR: Optional[Auditor] = None


def _init(checkpoint: str, fit: Tuple[float, float], sim_workers: int) -> None:
    global _AUDITOR
    _AUDITOR = Auditor(checkpoint, fit, sim_workers)


def _task(args: Tuple[Dict[str, Any], str]) -> Dict[str, Any]:
    decision, leaves_dir = args
    assert _AUDITOR is not None
    return _AUDITOR.audit(decision, Path(leaves_dir))


# --- The summary -------------------------------------------------------------------------------------------------


def rate(k: int, n: int) -> Dict[str, Any]:
    lo, hi = wilson_interval(k, n)
    return {"k": k, "n": n, "rate": k / n if n else None, "wilson95": [lo, hi]}


def quantiles(values: Sequence[float]) -> Dict[str, Any]:
    if not values:
        return {"n": 0}
    v = np.asarray(values)
    return {"n": int(len(v)), "mean": float(v.mean()), "median": float(np.median(v)),
            "q25": float(np.percentile(v, 25)), "q75": float(np.percentile(v, 75)),
            "share_below_0": float((v < 0).mean()), "share_above_0.5": float((v > 0.5).mean())}


def pooled_demeaned_spearman(leaves_dir: Path, keys: Sequence[str], turn1: bool = False) -> Optional[float]:
    """Spearman over every leaf of every decision, after removing each decision's mean from each score."""
    hs: List[FloatArray] = []
    ns: List[FloatArray] = []
    for key in keys:
        with np.load(leaves_dir / f"{safe_name(key)}.npz") as d:
            h, n, depth = d["heuristic"].astype(np.float64), d["net_logit"].astype(np.float64), d["depth"]
        if turn1:
            h, n = h[depth == 1], n[depth == 1]
        if len(h):
            hs.append(h - h.mean())
            ns.append(n - n.mean())
    if not hs:
        return None
    return spearman(np.concatenate(hs), np.concatenate(ns))


def summarize(rows: Sequence[Mapping[str, Any]], pool: Mapping[str, int], leaves_dir: Path) -> Dict[str, Any]:
    done = [r for r in rows if "error" not in r]
    out: Dict[str, Any] = {"pool": dict(pool), "decisions": len(rows), "searched": len(done),
                           "errors": len(rows) - len(done), "battles": len({r["key"] for r in done})}
    out["differs_from_current"] = {v: rate(sum(r[v] != r["current"] for r in done), len(done))
                                   for v in VARIANTS[1:]}
    logged = [r for r in done if r["own"] and r["logged"] is not None]
    out["current_differs_from_logged"] = rate(sum(r["current"] != r["logged"] for r in logged), len(logged))
    out["by_opponent"] = {}
    for opponent in sorted({r["opponent"] for r in done}):
        sub = [r for r in done if r["opponent"] == opponent]
        out["by_opponent"][opponent] = {v: rate(sum(r[v] != r["current"] for r in sub), len(sub))
                                        for v in VARIANTS[1:]}
    out["seconds_per_search"] = {v: float(np.mean([r["seconds"][v] for r in done])) for v in VARIANTS}
    out["leaves_per_decision"] = quantiles([float(r["leaves"]) for r in done])
    keys = [f"{r['key']}#{r['index']}" for r in done]
    out["spearman_per_decision"] = {
        "all_leaves": quantiles([r["spearman"] for r in done if r["spearman"] is not None]),
        "first_turn_leaves": quantiles([r["spearman_turn1"] for r in done if r["spearman_turn1"] is not None]),
        "undefined": sum(r["spearman"] is None for r in done),
    }
    out["spearman_pooled_demeaned"] = {"all_leaves": pooled_demeaned_spearman(leaves_dir, keys),
                                       "first_turn_leaves": pooled_demeaned_spearman(leaves_dir, keys, turn1=True)}
    changed = [r["spearman"] for r in done if r["value_net"] != r["current"] and r["spearman"] is not None]
    same = [r["spearman"] for r in done if r["value_net"] == r["current"] and r["spearman"] is not None]
    out["spearman_by_net_change"] = {"changed": quantiles(changed), "unchanged": quantiles(same)}
    return out


# --- The run -----------------------------------------------------------------------------------------------------


def read_rows(path: Path) -> Iterator[Dict[str, Any]]:
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Value net v0: how often each leaf score changes Arceus's move (#198).")
    p.add_argument("--decisions", default="data/decisions")
    p.add_argument("--split", default=DEFAULT_SPLIT)
    p.add_argument("--report", default=DEFAULT_REPORT, help="report.json with the leaf score's logistic fit.")
    p.add_argument("--checkpoint", required=True, help="value_net.pt of the run in --report.")
    p.add_argument("--work", required=True, help="Per-decision rows and leaf scores (resumable).")
    p.add_argument("--out", required=True, help="Where the summary JSON goes.")
    p.add_argument("--n", type=int, default=2000)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--sim-workers", type=int, default=2)
    args = p.parse_args(argv)

    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    fit = (float(report["heuristic_fits"]["heuristic"]["a"]), float(report["heuristic_fits"]["heuristic"]["b"]))
    work = Path(args.work)
    leaves_dir = work / "leaves"
    leaves_dir.mkdir(parents=True, exist_ok=True)
    rows_path = work / "rows.jsonl"
    t0 = time.perf_counter()
    decisions, pool = pick_decisions(args.decisions, args.split, args.n)
    print(f"{pool['searched_pool']:,} searched decisions of Arceus's in {pool['battles']} held-out battles; "
          f"auditing {len(decisions):,} ({time.perf_counter() - t0:.0f} s)", flush=True)
    done = {f"{r['key']}#{r['index']}" for r in read_rows(rows_path)}
    todo = [d for d in decisions if f"{d['key']}#{d['index']}" not in done]
    with ProcessPoolExecutor(max_workers=args.workers, initializer=_init,
                             initargs=(args.checkpoint, fit, args.sim_workers)) as pool_ex, \
            open(rows_path, "a", encoding="utf-8") as f:
        for i, row in enumerate(pool_ex.map(_task, [(d, str(leaves_dir)) for d in todo]), 1):
            f.write(json.dumps(row) + "\n")
            f.flush()
            if i % 50 == 0 or i == len(todo):
                print(f"  {len(done) + i}/{len(decisions)} ({time.perf_counter() - t0:.0f} s)", flush=True)
    wanted = {f"{d['key']}#{d['index']}" for d in decisions}
    rows = [r for r in read_rows(rows_path) if f"{r['key']}#{r['index']}" in wanted]
    summary = summarize(rows, pool, leaves_dir)
    summary.update({"n_requested": args.n, "seed": SEED, "checkpoint_run": report.get("run_id"),
                    "chosen_config": report.get("chosen"), "leaf_fit": {"a": fit[0], "b": fit[1]},
                    "wall_seconds": round(time.perf_counter() - t0, 1)})
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("searched", "errors", "differs_from_current",
                                              "spearman_per_decision", "spearman_pooled_demeaned")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
