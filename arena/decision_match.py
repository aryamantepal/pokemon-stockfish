"""Play a decision model against Porimon under the protocol of #224 and #225, with one dollar cap over both seats.

    python -m arena.decision_match --provider jev --options bare --matches 10 --seed 224 --out results/jev-bare-smoke

That prints the estimated calls and cost and stops. Add ``--allow-spend`` to play. The cap (``--max-usd``, $8) counts
everything both seats have spent on ``--budget-file``, across worker processes and earlier runs, and never resets.
When it is reached the run stops. Turns played after that point use the fallback, and are counted as fallbacks.

``--out`` gets ``results.jsonl`` (a line per battle), ``decisions.jsonl.gz`` (a line per decision of the decision
model), ``summary.json``, ``replays/`` and ``llm-logs/`` (every prompt and reply of both seats). Compare two runs on
the same seed with ``python -m arena.paired A/results.jsonl B/results.jsonl``.
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

from arena.envfile import load_env_file
from arena.llm import LLMConfigError, TotalBudget, price_for
from arena.stats import wilson_interval

FORMAT = "gen9randombattlelongtimer"
AGENTS = {"jev": ("agents/jev/agent.py", "typesafe", "jev-1.16.0"),
          "gemini": ("agents/gemini_decision/agent.py", "gemini", "gemini-decision-2")}
PORIMON = "agents/porimon/agent.py"
DECISION_CLOCK_S = 300.0
# For the estimate, rounded up. Porimon: results/porimon-2026-12-07. Tokens a call: docs/decision-models.md.
PORIMON_USD_PER_BATTLE = 0.015
CALLS_PER_BATTLE = 30
TOKENS_PER_CALL = {"bare": 1500, "annotated": 3000}


class CapReached(RuntimeError):
    """The shared dollar cap ran out during the run."""


def estimate_usd(provider: str, model: str, options: str, matches: int, benchmark: str) -> Dict[str, float]:
    calls = matches * CALLS_PER_BATTLE
    tokens = calls * TOKENS_PER_CALL[options]
    model_usd = price_for(provider, model).cost(tokens, 0)
    opponent_usd = matches * PORIMON_USD_PER_BATTLE if benchmark == PORIMON else 0.0
    for path, other, default in AGENTS.values():  # the other decision model, on the same options
        if benchmark == path:
            opponent_usd = price_for(other, default).cost(tokens, 0)
    return {"calls": calls, "model_usd": model_usd, "opponent_usd": opponent_usd, "total_usd": model_usd + opponent_usd}


def configure(provider: str, model: str, options: str, out: Path, max_usd: float, budget_file: Path) -> None:
    """Sets the environment the agents' processes inherit. Tracing is off whatever ``.env.local`` says."""
    for name in [n for n in os.environ if n.startswith("LANGFUSE_")]:
        del os.environ[name]
    os.environ.update({
        f"DECISION_MODEL_{provider.upper()}": model, "DECISION_OPTIONS": options,
        "PORIMON_PROVIDER": "deepseek", "PORIMON_MODEL": "deepseek-chat", "PORIMON_TOOLS": "precomputed",
        "PORIMON_MEMORY_DIR": "off",
        "ARENA_LLM_TOTAL_USD": str(max_usd), "ARENA_LLM_TOTAL_PATH": str(budget_file.resolve()),
        "ARENA_LLM_LOG_DIR": str((out / "llm-logs").resolve()),
    })


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def decision_rows(out: Path, seed: int, provider: Optional[str] = None) -> Iterator[Dict[str, Any]]:
    """The decision lines of the run's logs, with the battle's index, seed and the side the model played. When the
    opponent is a decision model too, its lines are here as well: ``provider`` tells them apart."""
    for path in sorted((out / "llm-logs").glob("*/*.jsonl")):
        for row in read_jsonl(path):
            if row.get("event") == "decision" and "variant" in row:
                index = int(row["battle"].rsplit("-", 1)[1]) - 1
                yield {"battle_id": row["battle"], "index": index, "seed": seed, "side": "p1" if (index % 2 == 0) == (provider in (None, row["provider"])) else "p2",
                       **{k: v for k, v in row.items() if k not in ("event", "battle")}}


def _rate(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    wins, n = sum(r["outcome"] == "win" for r in records), len(records)
    low, high = wilson_interval(wins, n)
    return {"wins": wins, "battles": n, "rate": wins / n if n else None, "wilson95": [round(low, 4), round(high, 4)]}


def summarize_run(records: List[Dict[str, Any]], decisions: List[Dict[str, Any]]) -> Dict[str, Any]:
    def total(name: str) -> float:
        return sum(r.get(name) or 0 for r in records)

    sides: Dict[str, List[Dict[str, Any]]] = {"p1": [], "p2": []}
    for r in records:
        sides["p1" if int(r["battle_id"].rsplit("-", 1)[1]) % 2 else "p2"].append(r)
    latency = sorted(d["latency_ms"] for d in decisions if "latency_ms" in d)
    n = max(1, len(records))
    return {
        "overall": _rate(records), "p1": _rate(sides["p1"]), "p2": _rate(sides["p2"]),
        "decisions": len(decisions), "fallback_decisions": int(total("llm_fallback_decisions")),
        "illegal_choices": int(total("llm_illegal_choices")), "api_errors": int(total("llm_api_errors")),
        "timeouts": int(total("timeouts")), "agent_exceptions": int(total("agent_exceptions")),
        "random_moves": int(total("random_moves")),
        "benchmark_fallback_battles": sum(bool(r.get("benchmark_llm_fallback")) for r in records),
        "models_reported": sorted({str(d["model_reported"]) for d in decisions if "model_reported" in d}),
        "latency_mean_ms": round(sum(latency) / len(latency), 1) if latency else None,
        "latency_p95_ms": latency[math.ceil(0.95 * len(latency)) - 1] if latency else None,
        "calls_per_battle": total("llm_calls") / n, "input_tokens_per_battle": total("llm_prompt_tokens") / n,
        "usd_per_battle": total("llm_cost_usd") / n, "benchmark_usd_per_battle": total("benchmark_llm_cost_usd") / n,
        "usd": total("llm_cost_usd") + total("benchmark_llm_cost_usd"),
    }


def _commit() -> str:
    done = subprocess.run(["git", "describe", "--always", "--dirty", "--abbrev=12"], capture_output=True, text=True)
    return done.stdout.strip() or "unknown"


def play(challenger: str, benchmark: str, *, out: Path, matches: int, seed: int, workers: int = 1, first_battle: int = 1,
         settings: Optional[Dict[str, Any]] = None, provider: Optional[str] = None) -> Dict[str, Any]:
    """Plays the battles with the environment ``configure`` set, and writes ``out``'s files. Returns the summary."""
    from arena.local import BattleResult, run_local_tournament

    cap = TotalBudget.from_total_env(os.environ)
    if cap is None:
        raise LLMConfigError("no total budget: call configure first")
    before = cap.spent_usd

    def stop_at_the_cap(_: BattleResult) -> None:
        if cap.exhausted():
            raise CapReached(f"${cap.spent_usd:.2f} of ${cap.max_usd:.2f} spent")

    results, stopped = out / "results.jsonl", ""
    stalled: Optional[int] = None
    try:
        stats = run_local_tournament(
            challenger, benchmark, matches=matches, battle_format=FORMAT, workers=workers,
            timeout_seconds=DECISION_CLOCK_S, battle_timeout_seconds=40 * DECISION_CLOCK_S, seed=seed,
            results_jsonl=str(results), on_result=stop_at_the_cap, first_battle=first_battle, replay_dir=str(out / "replays"))
        stalled = stats.stalled_battles
    except CapReached as e:
        stopped = f"cap reached: {e}"
    decisions = list(decision_rows(out, seed, provider))
    with gzip.open(out / "decisions.jsonl.gz", "wt", encoding="utf-8") as f:
        f.writelines(json.dumps(row) + "\n" for row in decisions)
    cap.exhausted()  # reads what the workers spent
    summary = {**(settings or {}), "commit": _commit(), "format": FORMAT, "seed": seed, "first_battle": first_battle,
               "matches_asked": matches, "stalled_battles": stalled, "stopped": stopped,
               **summarize_run(read_jsonl(results), [d for d in decisions if provider in (None, d["provider"])]),
               "usd_added_to_cap": cap.spent_usd - before, "usd_total_on_cap": cap.spent_usd}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="A decision model against Porimon (#224, #225). Spends nothing without --allow-spend.")
    p.add_argument("--provider", choices=sorted(AGENTS), required=True)
    p.add_argument("--model", help="Default: jev-1.16.0 or gemini-decision-2.")
    p.add_argument("--options", choices=["bare", "annotated"], required=True)
    p.add_argument("--benchmark", default=PORIMON, help="Default: Porimon. v0-heuristic and v1-search are free opponents; agents/jev/agent.py is the other decision model.")
    p.add_argument("--matches", type=int, default=10)
    p.add_argument("--first-battle", type=int, default=1)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--max-usd", type=float, default=8.0)
    p.add_argument("--budget-file", type=Path, default=Path("logs/decision-match/total-budget.json"))
    p.add_argument("--allow-spend", action="store_true", help="Make the calls. Needs the maintainer's OK (AGENTS.md).")
    args = p.parse_args(argv)
    if args.matches < 1 or args.workers < 1 or args.first_battle < 1:
        p.error("--matches, --workers and --first-battle must be at least 1")
    path, provider, default_model = AGENTS[args.provider]
    model = args.model or default_model
    try:
        estimate = estimate_usd(provider, model, args.options, args.matches, args.benchmark)
        budget = TotalBudget(args.budget_file, args.max_usd)
    except LLMConfigError as e:
        p.error(str(e))
    left = args.max_usd - budget.spent_usd
    print(f"{model}, {args.options} options, {args.matches} battles against {args.benchmark}: about {estimate['calls']:.0f} "
          f"decision calls (${estimate['model_usd']:.2f}) plus the opponent (${estimate['opponent_usd']:.2f}), "
          f"${estimate['total_usd']:.2f} in all. ${left:.2f} of the ${args.max_usd:.2f} cap is left.")
    if budget.exhausted() or estimate["total_usd"] > left:
        p.error("the estimate does not fit what is left of the cap (or the budget file can't be read)")
    if not args.allow_spend:
        print("Nothing was called. Add --allow-spend to play.")
        return 0
    if args.out.exists() and any(args.out.iterdir()):
        p.error(f"{args.out} is not empty: give each run its own folder")
    args.out.mkdir(parents=True, exist_ok=True)
    load_env_file()
    configure(provider, model, args.options, args.out, args.max_usd, args.budget_file)
    summary = play(path, args.benchmark, out=args.out, matches=args.matches, seed=args.seed, workers=args.workers,
                   first_battle=args.first_battle, provider=provider, settings={"model": model, "options": args.options, "benchmark": args.benchmark})
    print(json.dumps(summary, indent=2))
    return 1 if summary["stopped"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
