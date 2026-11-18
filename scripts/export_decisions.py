#!/usr/bin/env python3
"""Export a decision dataset from LLM battle logs and a results file.

An LLM agent writes ``logs/llm/<date>/<battle>.jsonl`` (one line per LLM call, plus one ``decision``
line per decision from ``PokeChampAgent``). ``arena.run --results-jsonl`` writes the outcome of each
battle. This joins the two on the battle id and writes one row per decision:

    battle_id, agent, model, turn, position (the text of that turn's propose prompt),
    forced_switch, candidates (action and search value), chosen, replies,
    leaf_scores (the LLM's score for each position it evaluated that turn),
    eval_components (SearchBot's evaluation terms for the position, for fit_evaluation.py),
    outcome (win/loss/draw for the challenger), score (1, 0 or 0.5)

Usage:
    python -m arena.run --challenger agents/pokechamp/agent.py --benchmark v0-heuristic \\
        --matches 20 --engine showdown --timeout 60 --results-jsonl results/pc.jsonl
    python scripts/export_decisions.py --results-jsonl results/pc.jsonl --out results/pc-decisions.jsonl

    --logs-dir DIR   where the LLM logs are (default: ARENA_LLM_LOG_DIR or logs/llm)
    --out PATH       a .csv file gets one row per decision with list fields as JSON text; anything
                     else is JSON lines (default: decisions.jsonl)
    --include-fallback   also keep battles where the agent played its fallback (dropped by default,
                     because the LLM did not choose those moves)

Fast-sim battle ids repeat from run to run ("battle-1"), so point ``--logs-dir`` at a fresh
directory for each run (set ``ARENA_LLM_LOG_DIR`` when you run it). A decision is matched to a
result by battle id and by agent name. Leaf scores and the propose prompt are taken from the
calls logged just before the decision line, so a decision that fell back to the fallback bot
(no decision line) contributes nothing.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

SCORES = {"win": 1.0, "loss": 0.0, "draw": 0.5}
LIST_FIELDS = ("candidates", "replies", "leaf_scores", "eval_components")
FIELDS = ["battle_id", "agent", "model", "turn", "position", "forced_switch", "candidates", "chosen",
          "replies", "leaf_scores", "eval_components", "outcome", "score"]


def read_jsonl(path: Path) -> Iterator[dict]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue  # a half-written last line


def load_results(path: Path) -> Dict[tuple, dict]:
    """Result lines keyed by (battle id, challenger name)."""
    return {(r["battle_id"], r["challenger"]): r for r in read_jsonl(path)}


def parse_score(text: Optional[str]) -> Optional[float]:
    match = re.search(r"-?\d*\.?\d+", text or "")
    return float(match.group()) if match else None


def user_text(record: dict) -> Optional[str]:
    """The last user message of a call: the position and the question."""
    for message in reversed(record.get("messages") or []):
        if message.get("role") == "user":
            return message.get("content")
    return None


def decisions_in_log(path: Path) -> Iterator[dict]:
    """The decisions in one battle log, each with the propose prompt and leaf scores logged before it.

    Calls are written in order and a decision line is written when the decision is made, so the calls
    since the last decision belong to this one. Calls for an earlier turn (from a decision that fell
    back and wrote no line) are dropped."""
    pending: List[dict] = []
    for record in read_jsonl(path):
        if record.get("event") != "decision":
            pending.append(record)
            continue
        turn = record.get("turn")
        # A call or decision with no turn number belongs to this decision; comparing None would raise.
        calls = [c for c in pending
                 if turn is None or (c.get("meta") or {}).get("turn") is None or c["meta"]["turn"] >= turn]
        pending = []
        propose = next((c for c in calls if (c.get("meta") or {}).get("role") == "propose"
                        and (c.get("meta") or {}).get("turn") == turn), None)
        leaves = [{"turn": c["meta"].get("turn"), "score": parse_score(c.get("response"))}
                  for c in calls if (c.get("meta") or {}).get("role") == "evaluate" and not c.get("error")]
        yield {**record, "position": user_text(propose) if propose else None,
               "leaf_scores": [x for x in leaves if x["score"] is not None]}


def export(logs_dir: Path, results: Dict[tuple, dict], include_fallback: bool = False) -> List[dict]:
    rows = []
    for path in sorted(logs_dir.glob("**/*.jsonl")):
        if path.name.startswith("budget-"):
            continue
        for d in decisions_in_log(path):
            result = results.get((d.get("battle"), d.get("agent")))
            if result is None:
                continue
            if result.get("llm_fallback") and not include_fallback:
                continue
            rows.append({
                "battle_id": d["battle"], "agent": d.get("agent"), "model": d.get("model"), "turn": d.get("turn"),
                "position": d["position"], "forced_switch": d.get("forced_switch"),
                "candidates": d.get("candidates"), "chosen": d.get("chosen"), "replies": d.get("replies"),
                "leaf_scores": d["leaf_scores"], "eval_components": d.get("eval_components"),
                "outcome": result["outcome"], "score": SCORES.get(result["outcome"]),
            })
    return rows


def write_rows(rows: Iterable[dict], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".csv":
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: json.dumps(v) if k in LIST_FIELDS else v for k, v in row.items()})
    else:
        with open(out, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export a decision dataset from LLM logs and a results file.")
    parser.add_argument("--results-jsonl", required=True, type=Path, help="The file arena.run --results-jsonl wrote.")
    parser.add_argument("--logs-dir", type=Path, default=Path(os.environ.get("ARENA_LLM_LOG_DIR") or "logs/llm"))
    parser.add_argument("--out", type=Path, default=Path("decisions.jsonl"))
    parser.add_argument("--include-fallback", action="store_true")
    args = parser.parse_args(argv)
    rows = export(args.logs_dir, load_results(args.results_jsonl), args.include_fallback)
    write_rows(rows, args.out)
    print(f"Wrote {len(rows)} decisions from {len({r['battle_id'] for r in rows})} battles to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
