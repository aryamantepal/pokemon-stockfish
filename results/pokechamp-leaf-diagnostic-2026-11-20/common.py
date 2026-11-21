"""Shared helpers for the leaf diagnostic scripts."""

from __future__ import annotations

import json
import pickle
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

POSITIONS = HERE / "positions.pkl"
POSITIONS_JSONL = HERE / "positions.jsonl"
GROUND_TRUTH = HERE / "ground_truth.jsonl"
HEURISTIC = HERE / "heuristic.jsonl"
LOG_GLOB = ROOT / "results" / "pokechamp-ablation-2026-11-20" / "llm-leaf"


def load_positions(path: Path = POSITIONS) -> list[dict]:
    """The records ``record_positions.py`` appended: one pickled dict per position."""
    out = []
    with open(path, "rb") as f:
        while True:
            try:
                out.append(pickle.load(f))
            except EOFError:
                return out


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
