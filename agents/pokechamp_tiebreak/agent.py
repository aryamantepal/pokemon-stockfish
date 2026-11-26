"""PokeChamp's heuristic search, with an LLM that breaks near-ties.

The search is ``agents/pokechamp_nollm``'s: every legal action against every opponent reply, one turn deep,
``POKECHAMP_SAMPLES`` sims per pair (default 8), ``POKECHAMP_LAMBDA`` (default 1.0), scored by SearchBot's
``evaluate_state``. The heuristic decides every move except one case. When the best root actions are within
``POKECHAMP_TIE_MARGIN`` of each other (heuristic units), the LLM scores the position each one leads to and the
highest mean score wins.

For each tied action (at most ``POKECHAMP_TIE_MAX``, best first) the position is one unfinished sim of that
action against the reply that gave it its worst value, scored by ``prompts.evaluate_prompt`` and
``POKECHAMP_TIE_CALLS`` calls averaged, all in parallel. A call that errors, times out, or has no number in
its reply sends that decision back to the heuristic's best pick, and the failure is counted.

Why: the leaf diagnostic (``results/pokechamp-leaf-diagnostic-2026-11-20``) found model scores rank positions
across battles but are noise within a pair, which the heuristic's deterministic scores are not. A tiebreak only
asks for a ranking where the heuristic has none to give.

Settings (environment):
  POKECHAMP_PROVIDER / POKECHAMP_MODEL   default anthropic / claude-haiku-5-5; provider ``fake`` is a free stub
                                         that answers random 1-100 scores (for trials)
  POKECHAMP_TOTAL_USD                    spend cap for the whole run, pinned to the day it starts (default 1.0)
  POKECHAMP_CALL_TIMEOUT                 seconds per call (default 10)
  POKECHAMP_EXTRA_BODY                   JSON merged into each request; for Haiku the default turns thinking off
  POKECHAMP_TIE_MARGIN / _MAX / _CALLS   default ``DEFAULT_MARGIN`` / 3 / 2
  POKECHAMP_TIE_DEADLINE                 seconds for all of a decision's tiebreak calls (default 15)
  POKECHAMP_TIE_MAX_TOKENS               per call (default 32); a model that always thinks needs more
  POKECHAMP_RUN_TAG                      names the budget file, so concurrent runs don't share one
Every searched decision appends a line to ``<ARENA_LLM_LOG_DIR>/tiebreak-decisions.jsonl``, and each battle's
result line carries the ``tb_*`` counts.
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from agents.pokechamp import prompts
from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from agents.pokechamp.search import DecisionTrace, describe_action, heuristic_roles, minimax
from arena.llm import price_from_env, DEFAULT_LOG_DIR, DailyBudget, LLMClient, Price
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

DEFAULT_MARGIN = 0.05  # heuristic units: a tiebreak on 28% of searched decisions (calibration/ in the run folder)
DEFAULT_SAMPLES = 8
DEFAULT_PROVIDER, DEFAULT_MODEL = "anthropic", "claude-haiku-5-5"
CALL_TIMEOUT = 10.0
TIE_DEADLINE = 15.0  # seconds for all of a decision's tiebreak calls; past it the heuristic pick stands
MAX_TOKENS = 32  # a score is a couple of tokens; Haiku's replies averaged 15 output tokens
TERMINAL = 500.0  # search values are +-1000 and up for a finished battle: nothing for a score to break
NUMBER = re.compile(r"-?\d*\.?\d+")
HAIKU_EXTRA = {"thinking": {"type": "disabled"}}


def tied_candidates(values: Sequence[Tuple[Action, float]], margin: float, cap: int) -> List[int]:
    """Indices into ``values`` of the actions within ``margin`` of the best value, best first (earlier index
    first on equal values, as ``minimax`` breaks ties), at most ``cap``. Fewer than two means no tie, and so
    does a best value that is a won or lost battle (``TERMINAL``): every sim ended it, so there is no position."""
    order = sorted(range(len(values)), key=lambda k: -values[k][1])
    if not order or abs(values[order[0]][1]) >= TERMINAL:
        return []
    best = values[order[0]][1]
    return [k for k in order if best - values[k][1] <= margin][:cap]


class UnparsedScore(ValueError):
    """A reply with no number in it."""


def parse_llm_score(text: str) -> float:
    """``prompts.parse_score``, but a reply with no number raises ``UnparsedScore`` instead of reading as 0.5."""
    if NUMBER.search(text) is None:
        raise UnparsedScore(f"no number in reply: {text[:40]!r}")
    return prompts.parse_score(text)


class RandomScoreLLM(FakeLLM):
    """``POKECHAMP_PROVIDER=fake``: costs nothing, answers a random 1-100 for every call."""

    def __init__(self, seed: Optional[int] = None):
        rng = random.Random(seed)
        super().__init__(lambda messages: str(rng.randint(1, 100)))
        self._lock = threading.Lock()
        self.usage: Dict[str, dict] = defaultdict(lambda: {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})
        self._battle = ""
        self.log_dir = Path(os.environ.get("ARENA_LLM_LOG_DIR", "").strip() or DEFAULT_LOG_DIR)

    def start_battle(self, battle_id: str) -> None:
        self._battle = battle_id
        with self._lock:  # FakeLLM keeps every call and event; a long trial only needs the usage counts
            self.calls.clear()
            self.events.clear()

    def chat(self, messages, **kwargs):
        with self._lock:
            result = super().chat(messages, **kwargs)
            self.usage[self._battle]["calls"] += 1
        return result

    def pop_usage(self, battle_id: str) -> dict:
        with self._lock:
            return dict(self.usage.pop(battle_id, None) or {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0})


def make_llm(name: str) -> Tuple[object, dict]:
    """The client for ``POKECHAMP_PROVIDER`` / ``POKECHAMP_MODEL`` and the extra request body for it."""
    provider = os.environ.get("POKECHAMP_PROVIDER", "").strip() or DEFAULT_PROVIDER
    model = os.environ.get("POKECHAMP_MODEL", "").strip() or DEFAULT_MODEL
    raw = os.environ.get("POKECHAMP_EXTRA_BODY", "").strip()
    extra = json.loads(raw) if raw else (dict(HAIKU_EXTRA) if model == "claude-haiku-5-5" else {})
    if provider == "fake":
        return RandomScoreLLM(), {}
    cap = float(os.environ.get("POKECHAMP_TOTAL_USD", "").strip() or 1.0)
    day = date.today()
    tag = os.environ.get("POKECHAMP_RUN_TAG", "").strip()
    timeout = float(os.environ.get("POKECHAMP_CALL_TIMEOUT", "").strip() or CALL_TIMEOUT)
    price = price_from_env()
    llm = LLMClient.from_env(provider, model, agent=name, timeout=timeout, price=price)
    llm.budget = DailyBudget(llm.log_dir / f"total-budget-tiebreak{('-' + tag) if tag else ''}.json", max_usd=cap,
                             max_tokens=0, today=lambda: day)
    return llm, extra


class PokeChampTiebreak(PokeChampAgent):
    def __init__(self, name: str = "", llm=None):
        tag = os.environ.get("POKECHAMP_RUN_TAG", "").strip()
        name = name or f"PokeChampTiebreak{('-' + tag) if tag else ''}"
        extra: dict = {}
        if llm is None:
            llm, extra = make_llm(name)
        super().__init__(name=name, llm=llm)
        self.extra = extra
        if not os.environ.get("POKECHAMP_SAMPLES", "").strip():
            self.samples = DEFAULT_SAMPLES
        self.margin = float(os.environ.get("POKECHAMP_TIE_MARGIN", "").strip() or DEFAULT_MARGIN)
        self.tie_max = int(os.environ.get("POKECHAMP_TIE_MAX", "").strip() or 3)
        self.tie_calls = max(1, int(os.environ.get("POKECHAMP_TIE_CALLS", "").strip() or 2))
        self.max_tokens = int(os.environ.get("POKECHAMP_TIE_MAX_TOKENS", "").strip() or MAX_TOKENS)
        self.tie_deadline = float(os.environ.get("POKECHAMP_TIE_DEADLINE", "").strip() or TIE_DEADLINE)
        self._stats: Dict[str, Counter] = defaultdict(Counter)
        self._log_lock = threading.Lock()
        log_dir = getattr(llm, "log_dir", None) or Path(os.environ.get("ARENA_LLM_LOG_DIR", "").strip() or DEFAULT_LOG_DIR)
        self.decision_log = Path(log_dir) / "tiebreak-decisions.jsonl"

    def choose_action(self, state: BattleState) -> Action:
        # No LLMAgent fallback to HeuristicBot: a spent budget or a failed call already means the search's own pick.
        return self.decide(state)

    def llm_battle_summary(self, battle_id: str) -> dict:
        summary = super().llm_battle_summary(battle_id)
        stats = self._stats.pop(battle_id, Counter())
        reasons = {k.split(":", 1)[1]: v for k, v in stats.items() if k.startswith("fallback:")}
        summary.update(
            tb_decisions=stats["decisions"], tb_ties=stats["ties"], tb_scored=stats["scored"], tb_changed=stats["changed"],
            tb_fallbacks=sum(reasons.values()), tb_fallback_reasons=reasons,
        )
        return summary

    def _decide(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        roles = replace(heuristic_roles(self.engine), trace=self.llm.decision_trace)
        best = minimax(state, 1, roles, self.engine, reduce=self.reduce, samples=self.samples)
        return self._break_tie(state, best, roles.trace)

    def _break_tie(self, state: BattleState, best: Action, trace: DecisionTrace) -> Action:
        stats = self._stats[state.battle_id]
        stats["decisions"] += 1
        values = trace.values or []
        ranked = sorted(v for _, v in values)[::-1]
        record = {"battle": state.battle_id, "turn": state.turn_number, "legal": len(state.get_legal_actions()),
                  "best": round(ranked[0], 4) if ranked else None,
                  "gap": round(ranked[0] - ranked[1], 4) if len(ranked) > 1 else None, "margin": self.margin,
                  "tie": False, "heuristic_pick": describe_action(best), "pick": describe_action(best),
                  "changed": False, "fallback": None}
        # No pair values (the opponent had no replies to search): every value is the same, so nothing to break
        cands = tied_candidates(values, self.margin, self.tie_max) if trace.pair_values else []
        pick = best
        if len(cands) >= 2:
            stats["ties"] += 1
            record["tie"] = True
            pick = self._llm_pick(state, trace, cands, best, record, stats)
        record["pick"] = describe_action(pick)
        record["changed"] = pick != best
        stats["changed"] += record["changed"]
        self._write(record)
        return pick

    def _llm_pick(self, state, trace, cands: List[int], best: Action, record: dict, stats: Counter) -> Action:
        values = trace.values
        rows = [{"action": describe_action(values[k][0]), "value": round(values[k][1], 4), "reply": None,
                 "llm_scores": [], "llm_mean": None} for k in cands]
        record["candidates"] = rows

        def fail(reason: str) -> Action:
            record["fallback"] = reason
            stats[f"fallback:{reason.split(':')[0]}"] += 1
            return best

        if self.llm.budget_exhausted:
            return fail("budget")
        # A candidate whose worst reply ended the battle in every sim has no position to score: drop it, and
        # break the tie among the rest if at least two are left
        kept = []
        for k, row in zip(cands, rows):
            pair = trace.pair_values[k] if trace.pair_values else None
            j = min(range(len(pair)), key=pair.__getitem__) if pair else None
            leaf = trace.leaves.get((k, j)) if trace.leaves is not None and j is not None else None
            if leaf is not None:
                row["reply"] = describe_action(trace.root_replies[j])
                kept.append((k, row, leaf[0]))
        if len(kept) < 2:
            return fail("no_position")
        cands = [k for k, _, _ in kept]
        rows = [row for _, row, _ in kept]
        positions = [position for _, _, position in kept]
        jobs = [(row, prompts.evaluate_prompt(position)) for row, position in zip(rows, positions) for _ in range(self.tie_calls)]

        def ask(job):
            row, messages = job
            reply = self.llm.chat(messages, max_tokens=self.max_tokens,
                                  meta={"role": "tiebreak", "turn": state.turn_number, "candidate": row["action"]}, **self.extra)
            return parse_llm_score(reply.text)

        pool = ThreadPoolExecutor(max_workers=len(jobs))
        futures = [pool.submit(ask, job) for job in jobs]
        done, late = wait(futures, timeout=self.tie_deadline)
        pool.shutdown(wait=False, cancel_futures=True)  # a stalled call finishes in the background, unused
        if late:
            return fail(f"deadline: {len(late)} of {len(futures)} calls unfinished after {self.tie_deadline:g} s")
        errors = []
        for (row, _), future in zip(jobs, futures):
            try:
                row["llm_scores"].append(round(future.result(), 4))
            except UnparsedScore as e:
                errors.append(("unparsed", e))
            except Exception as e:  # LLMError, a timeout, a bad key: the heuristic pick stands
                errors.append(("error", e))
        if errors:
            kind, e = errors[0]
            return fail(f"{kind}: {str(e)[:120]}")
        for row in rows:
            row["llm_mean"] = round(sum(row["llm_scores"]) / len(row["llm_scores"]), 4)
        stats["scored"] += 1
        winner = max(range(len(rows)), key=lambda n: rows[n]["llm_mean"])  # first (best heuristic value) on a tie
        return values[cands[winner]][0]

    def _write(self, record: dict) -> None:
        self.llm.log_event("tiebreak", record, battle_id=record["battle"])
        try:
            with self._log_lock:
                self.decision_log.parent.mkdir(parents=True, exist_ok=True)
                with open(self.decision_log, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record) + "\n")
        except OSError:  # a log line must never cost a move
            pass
