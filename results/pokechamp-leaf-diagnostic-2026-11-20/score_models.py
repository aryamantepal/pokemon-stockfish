"""Step 5: score every recorded position with an LLM, with a hard dollar cap. PAID unless ``--dry-run``.

Each single position is scored ``--repeats`` times (3), each sim of a pair group once, with the prompt the search
uses (``evaluate_prompt``). Every call is appended to ``scores-<model>.jsonl``: raw reply, parsed score, tokens,
cost and latency. A rerun skips calls already in that file, so a crash costs nothing twice.

``--price-in`` and ``--price-out`` (USD per million tokens) and, for a real run, ``--cap-usd`` are required. Before
each call the script reserves that call's worst case (the largest sampled prompt times 1.25, plus ``max_tokens``
of output). It skips the call if spent + reserved + worst case would pass the cap, so concurrent workers can't
overshoot it. Billing for thinking tokens is the one thing it can only bound by ``max_tokens``.

``--dry-run`` makes no paid call. For ``anthropic`` it counts the tokens of a sample of prompts with the free
``count_tokens`` endpoint; for ``deepseek`` it scales the prompt characters by the tokens-per-character ratio in
the logged DeepSeek calls. It prints the call count and the projected cost.

    python score_models.py --model claude-haiku-5-5 --provider anthropic --price-in 0.10 --price-out 0.50 --dry-run
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from common import HERE, LOG_GLOB, POSITIONS_JSONL, read_jsonl

from agents.pokechamp.prompts import parse_score
from arena.envfile import load_env_file
from arena.llm import DailyBudget, LLMClient, LLMError, Price

# Thinking off, per model. Checked with the free ``models.retrieve`` capabilities (2026-11-20): Haiku 5.5 accepts
# ``disabled``; Sonnet 5.5 rejects ``disabled`` and accepts ``between_tools`` (thinking off, tool-call progress
# notes only); Opus 5.5 accepts only ``adaptive``, so it keeps its thinking and gets a larger ``max_tokens``.
THINKING_OFF = {
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}},
    "claude-sonnet-5-5": {"thinking": {"type": "between_tools"}},
    "deepseek-v4-pro": {"thinking": {"type": "disabled"}},
}
MAX_TOKENS = {"claude-opus-5-5": 1024}
DEFAULT_MAX_TOKENS = 256  # the original run set none; a bare number is 2 to 3 tokens, prose replies are rare
RESERVE_MARGIN = 1.25  # on the largest sampled prompt, for prompts the sample didn't include
SAMPLE_PROMPTS = 12
NUMBER = re.compile(r"-?\d*\.?\d+")


def build_calls(rows: list[dict], repeats: int) -> list[dict]:
    """Singles ``repeats`` times each, pair-group sims once."""
    return [{"id": r["id"], "rep": rep, "kind": r["kind"], "group": r["group"], "messages": r["prompt"]}
            for r in rows for rep in range(repeats if r["kind"] == "single" else 1)]


def prompt_chars(messages: list[dict]) -> int:
    return sum(len(m["content"]) for m in messages)


def deepseek_tokens_per_char() -> float:
    """Prompt tokens per prompt character in the logged DeepSeek leaf calls."""
    tokens = chars = 0
    for path in glob.glob(str(LOG_GLOB / "*" / "*.jsonl")):
        with open(path, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if row.get("prompt_tokens") and row.get("messages"):
                    tokens += row["prompt_tokens"]
                    chars += prompt_chars(row["messages"])
    if not chars:
        raise SystemExit("no logged DeepSeek calls under " + str(LOG_GLOB))
    return tokens / chars


def anthropic_input_tokens(model: str, sample: list[list[dict]]) -> list[int]:
    """Input tokens for each sampled prompt from the free ``count_tokens`` endpoint (no tokens are generated)."""
    import anthropic

    client = anthropic.Anthropic()
    counts = []
    for messages in sample:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [m for m in messages if m["role"] != "system"]
        counts.append(client.messages.count_tokens(model=model, system=system, messages=rest).input_tokens)
    return counts


def sample_prompts(calls: list[dict]) -> list[list[dict]]:
    """The longest prompt plus an even spread of the others."""
    unique = list({c["id"]: c["messages"] for c in calls}.values())
    longest = max(unique, key=prompt_chars)
    step = max(1, len(unique) // (SAMPLE_PROMPTS - 1))
    return [longest] + unique[::step][: SAMPLE_PROMPTS - 1]


def estimate_input_tokens(args, calls: list[dict], count_tokens: Optional[Callable] = None) -> tuple[float, float, str]:
    """``(mean tokens per call, largest sampled prompt, how it was estimated)``."""
    if args.provider == "anthropic" and (count_tokens or _has_key("ANTHROPIC_API_KEY")):
        counts = (count_tokens or anthropic_input_tokens)(args.model, sample_prompts(calls))
        mean_sample = sum(counts[1:]) / max(1, len(counts) - 1)
        return mean_sample, max(counts), f"count_tokens on {len(counts)} sampled prompts"
    ratio = deepseek_tokens_per_char()
    chars = [prompt_chars(c["messages"]) for c in calls]
    how = f"logged DeepSeek ratio {ratio:.3f} tokens/char"
    if args.provider == "anthropic":
        how += " (no ANTHROPIC_API_KEY: Anthropic's tokenizer will differ)"
    return ratio * sum(chars) / len(chars), ratio * max(chars), how


def _has_key(name: str) -> bool:
    import os

    return bool(os.environ.get(name, "").strip())


def worst_case_cost(price: Price, max_input: float, max_tokens: int) -> float:
    return price.cost(int(max_input * RESERVE_MARGIN) + 1, max_tokens)


def dry_run(args, calls: list[dict], count_tokens: Optional[Callable] = None) -> dict:
    mean_in, max_in, how = estimate_input_tokens(args, calls, count_tokens)
    price = Price(args.price_in, args.price_out)
    expected = price.cost(int(mean_in * len(calls)), int(args.assume_out_tokens * len(calls)))
    ceiling = len(calls) * worst_case_cost(price, max_in, args.max_tokens)
    summary = {"model": args.model, "provider": args.provider, "calls": len(calls), "mean_input_tokens": round(mean_in, 1),
               "input_tokens_total": int(mean_in * len(calls)), "input_estimate": how, "assumed_output_tokens_per_call": args.assume_out_tokens,
               "projected_usd": round(expected, 6), "ceiling_usd_if_every_call_hits_max_tokens": round(ceiling, 6),
               "max_tokens": args.max_tokens, "extra_body": args.extra_body}
    print(json.dumps(summary, indent=1))
    if args.cap_usd is not None and ceiling > args.cap_usd:
        print(f"note: the ceiling ${ceiling:.2f} is above --cap-usd ${args.cap_usd}; the run reserves worst cases and may stop early")
    return summary


class Reserve:
    """Spent dollars plus the worst case of calls in flight, behind one lock."""

    def __init__(self, cap: float, spent: float = 0.0):
        self.cap, self.spent, self.reserved = cap, spent, 0.0
        self._lock = threading.Lock()

    def take(self, worst: float) -> bool:
        with self._lock:
            if self.spent + self.reserved + worst > self.cap:
                return False
            self.reserved += worst
            return True

    def settle(self, worst: float, actual: float) -> None:
        with self._lock:
            self.reserved -= worst
            self.spent += actual


def run(args, calls: list[dict], chat: Callable, max_input: float) -> dict:
    out = Path(args.out) / f"scores-{args.model}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done, spent = set(), 0.0
    if out.exists():
        for row in read_jsonl(out):
            if row.get("error") is None:  # a failed call is retried
                done.add((row["id"], row["rep"]))
            spent += row.get("cost_usd") or 0.0
    todo = [c for c in calls if (c["id"], c["rep"]) not in done]
    price = Price(args.price_in, args.price_out)
    worst = worst_case_cost(price, max_input, args.max_tokens)
    reserve, lock = Reserve(args.cap_usd, spent), threading.Lock()
    stats = {"done_before": len(done), "attempted": 0, "errors": 0, "skipped_for_cap": 0, "consecutive_errors": 0}

    def one(call):
        if stats["consecutive_errors"] >= 5 or not reserve.take(worst):
            with lock:
                stats["skipped_for_cap"] += 1
            return
        row = {"id": call["id"], "rep": call["rep"], "kind": call["kind"], "group": call["group"], "model": args.model}
        try:
            result = chat(call["messages"])
            reply = result.text
            row.update(raw=reply, score=parse_score(reply), parse_failed=NUMBER.search(reply) is None,
                       prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
                       cost_usd=result.cost_usd, latency_ms=result.latency_ms, error=None)
            reserve.settle(worst, result.cost_usd)
            fail = False
        except LLMError as e:
            row.update(raw=None, score=None, parse_failed=False, cost_usd=0.0, error=str(e)[:300])
            reserve.settle(worst, 0.0)
            fail = True
        with lock:
            stats["attempted"] += 1
            stats["errors"] += fail
            stats["consecutive_errors"] = stats["consecutive_errors"] + 1 if fail else 0
            with open(out, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(one, todo))
    stats["spent_usd"] = round(reserve.spent, 4)
    stats["left_to_do"] = stats["skipped_for_cap"]
    print(json.dumps(stats, indent=1))
    return stats


def parse_args(argv: Optional[list[str]] = None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--model", required=True)
    p.add_argument("--provider", required=True, choices=["anthropic", "deepseek"])
    p.add_argument("--price-in", type=float, required=True, help="USD per million input tokens")
    p.add_argument("--price-out", type=float, required=True, help="USD per million output tokens")
    p.add_argument("--cap-usd", type=float, default=None, help="required unless --dry-run")
    p.add_argument("--dry-run", action="store_true", help="no paid call: print the call count and projected cost")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--max-tokens", type=int, default=None)
    p.add_argument("--extra-body", default=None, help="JSON merged into the request; default turns thinking off where the model allows")
    p.add_argument("--assume-out-tokens", type=float, default=3.0, help="output tokens per call for the dry-run projection")
    p.add_argument("--positions", default=str(POSITIONS_JSONL))
    p.add_argument("--out", default=str(HERE))
    args = p.parse_args(argv)
    if args.price_in < 0 or args.price_out < 0:
        p.error("prices must not be negative")
    if not args.dry_run and not args.cap_usd:
        p.error("a real run needs --cap-usd greater than 0")
    args.extra_body = json.loads(args.extra_body) if args.extra_body else THINKING_OFF.get(args.model, {})
    args.max_tokens = args.max_tokens or MAX_TOKENS.get(args.model, DEFAULT_MAX_TOKENS)
    return args


def make_chat(args) -> Callable:
    """A paid ``chat`` for the model, with ``LLMClient``'s own dollar cap as a second guard."""
    client = LLMClient.from_env(args.provider, args.model, agent=f"leaf-diagnostic-{args.model}", log_dir=Path(args.out) / "logs",
                                price=Price(args.price_in, args.price_out), timeout=60.0,
                                budget=DailyBudget(Path(args.out) / "logs" / f"budget-{args.model}.json", max_usd=args.cap_usd, max_tokens=0))
    return lambda messages: client.chat(messages, max_tokens=args.max_tokens, **args.extra_body)


def main(argv: Optional[list[str]] = None, make_chat_fn: Callable = make_chat, count_tokens: Optional[Callable] = None) -> None:
    args = parse_args(argv)
    rows = read_jsonl(Path(args.positions))
    calls = build_calls(rows, args.repeats)
    if args.dry_run:
        dry_run(args, calls, count_tokens)
        return
    _, max_in, how = estimate_input_tokens(args, calls, count_tokens)  # the Anthropic path is the free count_tokens
    print(f"{len(calls)} calls planned; worst case per call ${worst_case_cost(Price(args.price_in, args.price_out), max_in, args.max_tokens):.5f} ({how})")
    run(args, calls, make_chat_fn(args), max_in)


if __name__ == "__main__":
    load_env_file(HERE.parents[1] / ".env.local")  # keys only reach this process; never printed
    main()
