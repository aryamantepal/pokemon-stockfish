"""Per-tag pass rates with Wilson intervals, and cost per decision against the no-LLM baseline.

A ``Record`` is one case's outcome. ``summarize`` groups them by (tag, kind) and ``render_markdown`` prints the
table the README and the results folders use. ``python tests/evals/eval_report.py compare a/summary.json
b/summary.json`` lines two runs up, the first being the baseline.
"""

from __future__ import annotations

import json
import statistics
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from eval_metrics import wilson


@dataclass
class Record:
    tag: str
    kind: str  # what was checked, e.g. "recall@k"
    case_id: str
    passed: bool
    message: str = ""
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0
    chance: Optional[float] = None  # the pass rate a random answer would get on this case
    size: Optional[int] = None  # how many actions the role returned
    error: bool = False  # the model call failed (not a wrong answer)
    raw: List[str] = field(default_factory=list)


def _row(records: List[Record]) -> dict:
    n = len(records)
    k = sum(r.passed for r in records)
    lo, hi = wilson(k, n)
    chances = [r.chance for r in records if r.chance is not None]
    passed = [r for r in records if r.passed]
    latencies = [r.latency_s for r in records]
    sizes = [r.size for r in records if r.size is not None]
    return {
        "n": n, "passed": k, "rate": k / n if n else None, "ci_low": lo, "ci_high": hi,
        "chance": sum(chances) / len(chances) if chances else None,
        "errors": sum(r.error for r in records),
        "mean_size": sum(sizes) / len(sizes) if sizes else None,
        "calls_per_case": sum(r.calls for r in records) / n if n else 0.0,
        "tokens_per_case": sum(r.prompt_tokens + r.completion_tokens for r in records) / n if n else 0.0,
        "cost_per_case": sum(r.cost_usd for r in records) / n if n else 0.0,
        "latency_mean_s": statistics.fmean(latencies) if latencies else 0.0,
        "latency_p50_s": statistics.median(latencies) if latencies else 0.0,
        # the cost of the cases it got right, spread over those cases: what a correct decision costs
        "calls_per_correct": sum(r.calls for r in passed) / len(passed) if passed else None,
        "tokens_per_correct": sum(r.prompt_tokens + r.completion_tokens for r in passed) / len(passed) if passed else None,
        "cost_per_correct": sum(r.cost_usd for r in passed) / len(passed) if passed else None,
        "latency_per_correct_s": statistics.fmean(r.latency_s for r in passed) if passed else None,
    }


def summarize(records: List[Record], meta: Optional[dict] = None) -> dict:
    groups: Dict[str, List[Record]] = {}
    by_tag: Dict[str, List[Record]] = {}
    for r in records:
        groups.setdefault(f"{r.tag}/{r.kind}", []).append(r)
        by_tag.setdefault(r.tag, []).append(r)
    return {"meta": meta or {}, "tags": {t: _row(v) for t, v in sorted(by_tag.items())},
            "kinds": {k: _row(v) for k, v in sorted(groups.items())}}


def _pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{100 * x:.0f}%"


def _num(x: Optional[float], digits: int = 1) -> str:
    return "-" if x is None else f"{x:.{digits}f}"


def render_markdown(summary: dict) -> str:
    meta = summary.get("meta", {})
    lines = []
    if meta:
        lines.append("Backend: " + ", ".join(f"{k} = {v}" for k, v in meta.items()))
        lines.append("")
    lines += ["| tag / check | pass | n | rate | 95% Wilson | chance | errors |", "|---|---|---|---|---|---|---|"]
    for name, row in summary["kinds"].items():
        lines.append(f"| {name} | {row['passed']} | {row['n']} | {_pct(row['rate'])} | "
                     f"{_pct(row['ci_low'])} to {_pct(row['ci_high'])} | {_pct(row['chance'])} | {row['errors']} |")
    lines += ["", "Cost per case (a case is one role call, or one scored pair for evaluate):", "",
              "| tag / check | calls | tokens | USD | mean s | median s | s per correct case |", "|---|---|---|---|---|---|---|"]
    for name, row in summary["kinds"].items():
        lines.append(f"| {name} | {_num(row['calls_per_case'])} | {_num(row['tokens_per_case'], 0)} | "
                     f"{row['cost_per_case']:.4f} | {_num(row['latency_mean_s'], 3)} | {_num(row['latency_p50_s'], 3)} | "
                     f"{_num(row['latency_per_correct_s'], 3)} |")
    return "\n".join(lines) + "\n"


def render_compare(base: dict, other: dict) -> str:
    """Side by side: pass rate and cost per case, with the other run's calls and seconds as multiples of the baseline's."""
    b, o = base["kinds"], other["kinds"]
    lines = [f"Baseline: {base['meta'].get('backend')}   Other: {other['meta'].get('backend')}", "",
             "| tag / check | baseline rate | other rate | other tokens/case | other USD/case | other s/case | baseline s/case | slowdown |",
             "|---|---|---|---|---|---|---|---|"]
    for name in sorted(set(b) & set(o)):
        slow = o[name]["latency_mean_s"] / b[name]["latency_mean_s"] if b[name]["latency_mean_s"] else None
        lines.append(f"| {name} | {_pct(b[name]['rate'])} ({b[name]['passed']}/{b[name]['n']}) | "
                     f"{_pct(o[name]['rate'])} ({o[name]['passed']}/{o[name]['n']}) | {_num(o[name]['tokens_per_case'], 0)} | "
                     f"{o[name]['cost_per_case']:.4f} | {_num(o[name]['latency_mean_s'], 3)} | {_num(b[name]['latency_mean_s'], 3)} | "
                     f"{_num(slow, 1)}x |")
    return "\n".join(lines) + "\n"


def write_outputs(out_dir: Path, records: List[Record], meta: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize(records, meta)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    (out_dir / "report.md").write_text(render_markdown(summary))
    with open(out_dir / "cases.jsonl", "w") as f:
        for r in records:
            f.write(json.dumps(asdict(r)) + "\n")
    return summary


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "compare":
        print(render_compare(json.loads(Path(sys.argv[2]).read_text()), json.loads(Path(sys.argv[3]).read_text())))
    else:
        sys.exit(__doc__)
