"""The LLM League runner. LLM players play the hosted reference bots, and ``cost`` says what a league costs.

Every player (``<provider>/<model>``, played by ``agents/llm_player``) plays every opponent in the
long-timer format on Showdown's own simulator (``arena.local``, no server), one results file per pair.
``--mock`` puts ``arena.llm_mock`` in place of each model. It sees the same prompts and counts and prices
them as that model, with no API call and no key read. ``cost`` turns a finished run into a cost table.

    # dry run: no key, no call
    python -m arena.llm_league run --mock --battles 5 --out results/llm-league-dry-run-2026-12-11
    python -m arena.llm_league cost results/llm-league-dry-run-2026-12-11 --league-battles 100

    # paid: ask the maintainer first. All players share one dollar cap.
    python -m arena.llm_league run --players deepseek/deepseek-chat --battles 100 --max-usd 5 --out results/...

A paid run needs ``--max-usd``. Its players share one budget file (``ARENA_LLM_BUDGET_FILE``) capped at
that amount per local day, with the token cap off. Once the cap is spent, ``LLMAgent`` plays HeuristicBot
for the rest of the battle (the record says ``llm_fallback``) and the run starts no further pair.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import statistics
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence

from arena.bots import HOSTED_BOTS, LONG_TIMER_FORMAT
from arena.llm import PROVIDERS, DailyBudget, Price, price_for
from arena.llm_mock import TOKENIZERS, Tokenizer

ROSTER: tuple[str, ...] = (
    "deepseek/deepseek-chat",
    "deepseek/deepseek-flash",
    "mistral/mistral-small-latest",
    "mistral/mistral-medium-latest",
    "mistral/mistral-large-latest",
    "anthropic/claude-haiku-5-5",
    "anthropic/claude-sonnet-5-5",
    "anthropic/claude-opus-5-5",
)
OPPONENTS: tuple[str, ...] = tuple(spec for _name, spec in HOSTED_BOTS)  # Magikarp to Arceus
ARENA_NAMES: dict[str, str] = {spec: name for name, spec in HOSTED_BOTS}
REFERENCE = "deepseek"  # the tokenizer the pooled table is counted in: the one measured on this prompt
MANIFEST = "league.json"

# play(challenger, opponent, battles, results_jsonl, battle_format, timeout, workers)
Play = Callable[[str, str, int, str, str, float, int], Any]

_SLUG = re.compile(r"[^A-Za-z0-9_.-]+")


def pair_file(player: str, opponent: str) -> str:
    return f"{_SLUG.sub('-', player)}--vs--{_SLUG.sub('-', opponent)}.jsonl"


@contextlib.contextmanager
def _environ(values: Mapping[str, str], unset: Iterable[str] = ()) -> Iterator[None]:
    """Sets and removes environment variables for the block (the battle workers inherit them), then restores them."""
    saved = {k: os.environ.get(k) for k in [*values, *unset]}
    try:
        os.environ.update(values)
        for name in unset:
            os.environ.pop(name, None)
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _play_local(challenger: str, opponent: str, battles: int, results: str, battle_format: str, timeout: float, workers: int) -> Any:
    from arena.local import run_local_tournament
    from arena.run import battle_timeout

    return run_local_tournament(
        challenger=challenger, benchmark=opponent, matches=battles, battle_format=battle_format, workers=workers,
        timeout_seconds=timeout, battle_timeout_seconds=battle_timeout(None, timeout), results_jsonl=results,
    )


def run_league(
    players: Sequence[str], opponents: Sequence[str], battles: int, out: Path, *, mock: bool,
    max_usd: Optional[float] = None, battle_format: str = LONG_TIMER_FORMAT, timeout: float = 300.0, workers: int = 1,
    log_dir: Optional[Path] = None, play: Optional[Play] = None,
) -> List[Dict[str, str]]:
    """Plays every player against every opponent ``battles`` times and returns the pairs played.

    Writes ``<out>/<player>--vs--<opponent>.jsonl`` per pair and ``<out>/league.json`` (what was asked and
    what was played). LLM logs go to ``log_dir`` (default ``logs/llm-league/<out name>``, ignored by git)."""
    if battles < 1:
        raise ValueError("battles must be at least 1")
    for player in players:
        provider, _, model = player.partition("/")
        price_for(provider, model)  # an unknown provider or an unpriced paid model fails before any battle
        if mock and provider not in TOKENIZERS:
            raise ValueError(f"the mock has no measured tokenizer for {provider!r}; it knows {sorted(TOKENIZERS)}")
        key = PROVIDERS[provider].key_variable
        if not mock and key and not os.environ.get(key, "").strip():
            raise ValueError(f"{player} needs {key}; set it before a paid run")
    if not mock and (max_usd is None or max_usd <= 0):
        raise ValueError("a paid run needs a dollar cap (max_usd); use mock=True for a dry run")
    out.mkdir(parents=True, exist_ok=True)
    log_dir = log_dir or Path("logs/llm-league") / out.name
    env = {"ARENA_LLM_LOG_DIR": str(log_dir), "LANGFUSE_HOST": "",
           "ARCEUS_SIM_WORKERS": os.environ.get("ARCEUS_SIM_WORKERS", "1")}  # one lookahead process, as hosted
    unset: list[str] = []
    budget: Optional[DailyBudget] = None
    if mock:  # nothing in a dry run may reach a provider: drop every key from the workers' environment
        unset = [p.key_variable for p in PROVIDERS.values() if p.key_variable]
    else:
        budget_file = log_dir / "budget.json"
        env.update(ARENA_LLM_BUDGET_FILE=str(budget_file), ARENA_LLM_DAILY_USD=str(max_usd), ARENA_LLM_DAILY_TOKENS="0")
        budget = DailyBudget(budget_file, max_usd=max_usd or 0, max_tokens=0)
    manifest: Dict[str, Any] = {
        "date": date.today().isoformat(), "mock": mock, "format": battle_format, "battles_per_pair": battles,
        "timeout_s": timeout, "players": list(players), "opponents": list(opponents), "max_usd": max_usd, "pairs": [],
    }
    play = play or _play_local
    with _environ(env, unset):
        for player in players:
            for opponent in opponents:
                if budget is not None and budget.exhausted():
                    print(f"The ${max_usd:.2f} cap is spent; stopping before {player} vs {opponent}.", file=sys.stderr)
                    return _finish(out, manifest)
                file = pair_file(player, opponent)
                print(f"{player} vs {ARENA_NAMES.get(opponent, opponent)}: {battles} battles", flush=True)
                play(f"{'llm-mock' if mock else 'llm'}:{player}", opponent, battles, str(out / file), battle_format, timeout, workers)
                manifest["pairs"].append({"player": player, "opponent": opponent, "file": file})
                _write_manifest(out, manifest)
    return _finish(out, manifest)


def _write_manifest(out: Path, manifest: Dict[str, Any]) -> None:
    (out / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def _finish(out: Path, manifest: Dict[str, Any]) -> List[Dict[str, str]]:
    _write_manifest(out, manifest)
    pairs: List[Dict[str, str]] = manifest["pairs"]
    return pairs


# --- the cost table ---------------------------------------------------------------------------------


def _tokenizer(provider: str) -> Tokenizer:
    return TOKENIZERS.get(provider, TOKENIZERS[REFERENCE])


def _chars(tokenizer: Tokenizer, part: str) -> float:
    return tokenizer.prompt_chars if part == "prompt" else tokenizer.reply_chars


def _to_reference(tokens: float, provider: str, part: str) -> float:
    """A count in ``provider``'s tokens as the reference tokenizer would count the same text."""
    return tokens * _chars(_tokenizer(provider), part) / _chars(TOKENIZERS[REFERENCE], part)


def _from_reference(tokens: float, provider: str, part: str) -> float:
    return tokens * _chars(TOKENIZERS[REFERENCE], part) / _chars(_tokenizer(provider), part)


def _usd(price: Price, prompt: float, completion: float) -> float:
    """``Price.cost`` for the fractional token counts of a projection."""
    return (prompt * price.input_per_m + completion * price.output_per_m) / 1_000_000


@dataclass
class Shape:
    """One opponent's battles from a run, pooled over the players and counted in reference tokens."""

    opponent: str
    battles: int = 0
    turns: int = 0
    calls: int = 0
    prompt: float = 0.0
    completion: float = 0.0
    per_battle: List[float] = field(default_factory=list)  # total tokens of each battle


def load_run(folder: Path) -> tuple[Dict[str, Any], List[tuple[str, str, Dict[str, Any]]]]:
    """The manifest and every battle record as (player, opponent, record)."""
    manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    rows = []
    for pair in manifest["pairs"]:
        for line in (folder / pair["file"]).read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append((pair["player"], pair["opponent"], json.loads(line)))
    return manifest, rows


def shapes(rows: Sequence[tuple[str, str, Dict[str, Any]]]) -> tuple[Dict[str, Shape], int]:
    """Per opponent, in the order first seen. Battles that fell back to HeuristicBot or were never played are left
    out, because their token counts stop early; the second value is how many."""
    out: Dict[str, Shape] = {}
    skipped = 0
    for player, opponent, r in rows:
        if r.get("llm_fallback") or r.get("unplayed"):
            skipped += 1
            continue
        provider = player.partition("/")[0]
        s = out.setdefault(opponent, Shape(opponent))
        prompt = _to_reference(r["llm_prompt_tokens"], provider, "prompt")
        completion = _to_reference(r["llm_completion_tokens"], provider, "completion")
        s.battles += 1
        s.turns += r["turns"]
        s.calls += r["llm_calls"]
        s.prompt += prompt
        s.completion += completion
        s.per_battle.append(prompt + completion)
    return out, skipped


def _price(player: str) -> Price:
    provider, _, model = player.partition("/")
    return price_for(provider, model)


def cost_report(folder: Path, league_battles: int = 100, players: Optional[Sequence[str]] = None) -> tuple[str, Dict[str, Any]]:
    """The cost table as Markdown, and the same numbers as a dict.

    The per-opponent table pools every battle of the run in reference (DeepSeek) tokens. Each model's
    projection converts that pool to its own tokenizer and prices it; a league is ``league_battles``
    battles against each opponent in the run."""
    manifest, rows = load_run(folder)
    pools, skipped = shapes(rows)
    if not pools:
        raise ValueError(f"no usable battles in {folder}")
    players = list(players or manifest["players"])
    opponents = list(pools)
    n_battles = sum(s.battles for s in pools.values())

    lines = [f"Run: `{folder.as_posix()}`, {'mock (no API call)' if manifest['mock'] else 'paid'}, "
             f"{manifest['format']}, {n_battles} battles"
             + (f" ({skipped} left out: fallback or unplayed)" if skipped else "") + ".", ""]
    lines += [f"Per opponent, all players pooled, in {REFERENCE} tokens:", "",
              "| opponent | battles | turns per battle | calls per battle | prompt tokens per call | tokens per turn | tokens per battle (min to max) |",
              "|---|---|---|---|---|---|---|"]
    table_opponents: List[Dict[str, Any]] = []
    for s in pools.values():
        tokens = s.prompt + s.completion
        row = {"opponent": s.opponent, "name": ARENA_NAMES.get(s.opponent, s.opponent), "battles": s.battles,
               "turns_per_battle": s.turns / s.battles, "calls_per_battle": s.calls / s.battles,
               "prompt_tokens_per_call": s.prompt / max(1, s.calls), "tokens_per_turn": tokens / max(1, s.turns),
               "tokens_per_battle": tokens / s.battles, "tokens_per_battle_min": min(s.per_battle),
               "tokens_per_battle_max": max(s.per_battle)}
        table_opponents.append(row)
        lines.append(f"| {row['name']} | {s.battles} | {row['turns_per_battle']:.1f} | {row['calls_per_battle']:.1f} | "
                     f"{row['prompt_tokens_per_call']:,.0f} | {row['tokens_per_turn']:,.0f} | "
                     f"{row['tokens_per_battle']:,.0f} ({row['tokens_per_battle_min']:,.0f} to {row['tokens_per_battle_max']:,.0f}) |")
    total = {k: sum(getattr(s, k) for s in pools.values()) for k in ("turns", "calls", "prompt", "completion")}
    all_tokens = total["prompt"] + total["completion"]
    lines.append(f"| all | {n_battles} | {total['turns'] / n_battles:.1f} | {total['calls'] / n_battles:.1f} | "
                 f"{total['prompt'] / max(1, total['calls']):,.0f} | {all_tokens / max(1, total['turns']):,.0f} | "
                 f"{all_tokens / n_battles:,.0f} |")

    league_size = league_battles * len(opponents)
    lines += ["", f"Per model, projected from the pool. A league is {league_battles} battles against each of "
              f"{', '.join(ARENA_NAMES.get(o, o) for o in opponents)}: {league_size} battles a model.", "",
              "| model | USD per M tokens (in / out) | tokens per turn | tokens per battle | USD per battle | USD per 100 battles | USD for the league | USD per battle in its own battles (count) |",
              "|---|---|---|---|---|---|---|---|"]
    own: Dict[str, List[float]] = {}
    for player, _opponent, r in rows:
        if not (r.get("llm_fallback") or r.get("unplayed")):
            own.setdefault(player, []).append(r["llm_cost_usd"])
    table_models: List[Dict[str, Any]] = []
    for player in players:
        provider = player.partition("/")[0]
        price = _price(player)
        league_usd = 0.0
        for s in pools.values():
            prompt = _from_reference(s.prompt / s.battles, provider, "prompt")
            completion = _from_reference(s.completion / s.battles, provider, "completion")
            league_usd += _usd(price, prompt, completion) * league_battles
        prompt = _from_reference(total["prompt"] / n_battles, provider, "prompt")
        completion = _from_reference(total["completion"] / n_battles, provider, "completion")
        usd = _usd(price, prompt, completion)
        mine = own.get(player)
        row = {"player": player, "input_per_m": price.input_per_m, "output_per_m": price.output_per_m,
               "tokens_per_turn": (prompt + completion) * n_battles / max(1, total["turns"]),
               "tokens_per_battle": prompt + completion, "usd_per_battle": usd, "usd_per_100": usd * 100,
               "usd_league": league_usd, "own_battles": len(mine or []),
               "own_usd_per_battle": statistics.fmean(mine) if mine else None}
        table_models.append(row)
        own_text = f"{row['own_usd_per_battle']:.4f} ({len(mine)})" if mine else "not played"
        lines.append(f"| {player} | {price.input_per_m:.2f} / {price.output_per_m:.2f} | {row['tokens_per_turn']:,.0f} | "
                     f"{row['tokens_per_battle']:,.0f} | {usd:.4f} | {usd * 100:.2f} | {league_usd:.2f} | {own_text} |")
    everyone = sum(r["usd_league"] for r in table_models)
    lines += ["", f"The whole league, {len(players)} models: {league_size * len(players):,} battles, USD {everyone:.2f}."]
    data = {"run": folder.as_posix(), "mock": manifest["mock"], "format": manifest["format"], "battles": n_battles,
            "skipped": skipped, "reference_tokenizer": REFERENCE, "league_battles_per_opponent": league_battles,
            "opponents": table_opponents, "models": table_models, "league_usd_all_models": everyone}
    return "\n".join(lines) + "\n", data


# --- command line -----------------------------------------------------------------------------------


def _split(text: str) -> List[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="LLM League: LLM players against the reference bots, and what it costs.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="play every player against every opponent")
    run.add_argument("--out", type=Path, required=True, help="folder for the per-pair results files and league.json")
    run.add_argument("--players", default=",".join(ROSTER), help="comma-separated <provider>/<model>. Default: the priced roster")
    run.add_argument("--opponents", default=",".join(OPPONENTS), help="comma-separated agent keywords. Default: the five hosted bots")
    run.add_argument("--battles", type=int, default=5, help="battles per player and opponent. Default: 5")
    run.add_argument("--mock", action="store_true", help="dry run: no API call, no key; tokens and USD as each model would count them")
    run.add_argument("--max-usd", type=float, default=None, help="paid run only, required: one dollar cap for all players")
    run.add_argument("--format", default=LONG_TIMER_FORMAT, help=f"battle format. Default: {LONG_TIMER_FORMAT}")
    run.add_argument("--timeout", type=float, default=300.0, help="seconds per decision. Default: 300, the LLM League's turn limit")
    run.add_argument("--workers", type=int, default=1, help="battles at once. Default: 1")

    cost = sub.add_parser("cost", help="the cost table of a finished run")
    cost.add_argument("folder", type=Path)
    cost.add_argument("--league-battles", type=int, default=100, help="battles per model and opponent in the projected league. Default: 100")
    cost.add_argument("--players", default=None, help="models to project. Default: the run's players")

    args = parser.parse_args(argv)
    if args.command == "run":
        if not args.mock and args.max_usd is None:
            parser.error("a paid run needs --max-usd (or pass --mock for a dry run)")
        try:
            run_league(_split(args.players), _split(args.opponents), args.battles, args.out, mock=args.mock,
                       max_usd=args.max_usd, battle_format=args.format, timeout=args.timeout, workers=args.workers)
        except ValueError as e:
            parser.error(str(e))
        print(f"Results in {args.out}/; cost table: python -m arena.llm_league cost {args.out}")
    else:
        text, data = cost_report(args.folder, args.league_battles, _split(args.players) if args.players else None)
        (args.folder / "cost.md").write_text(text, encoding="utf-8")
        (args.folder / "cost.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(text)


if __name__ == "__main__":
    main()
