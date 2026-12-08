"""The things an eval can run a role against: the no-LLM baseline, or an LLM through PokeChamp's own role functions.

Each backend answers the three questions the search asks, one position at a time, and reports what the answer cost:

    propose(state, opp_state)  -> Out(value=[Action, ...])   our candidate actions
    predict(state, opp_state)  -> Out(value=[Action, ...])   the opponent's likely replies
    evaluate(state, opp_state) -> Out(value=float)           a score for the position, from our side

``state`` is our view and ``opp_state`` the same position from the opponent's side with its unrevealed moves
filled in, as the search builds them (``search.opponent_view``). The LLM backend calls ``candidate_actions``,
``opponent_actions`` and ``evaluate_leaf`` from ``agents/pokechamp/search.py`` unchanged, through a counting
wrapper around the client, so what is measured is the code PokeChamp ships.

Nothing here reads ``.env.local`` or spends money by itself. ``make_backend("llm:<provider>/<model>")`` refuses a
paid provider unless the caller passes ``allow_spend=True`` and a dollar cap, and the unit tests build the LLM
backend over ``FakeLLM``.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

from agents.pokechamp import prompts, search
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from arena.llm import PROVIDERS, ChatResult, DailyBudget, LLMClient, price_for
from eval_metrics import action_key
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0  # wall-clock time of the role call, simulator work included


@dataclass
class Out:
    value: Any
    usage: Usage = field(default_factory=Usage)
    raw: List[str] = field(default_factory=list)  # the model's replies, for the legality checks and the trace
    llm_only: Optional[List[Action]] = None  # the actions parsed from the reply, before PokeChamp's tool pick is added
    fallback: bool = False  # Porimon: the model gave no usable answer and the fallback played


class CountingLLM:
    """Wraps an ``LLMClient`` (or ``FakeLLM``): the same ``chat``, plus a record of each call's reply and usage."""

    def __init__(self, llm: Any):
        self.llm = llm
        self.results: List[ChatResult] = []
        self.decision_trace = None  # ``search`` reads this attribute

    def chat(self, messages, **kwargs) -> ChatResult:
        result = self.llm.chat(messages, **kwargs)
        self.results.append(result)
        return result

    def __getattr__(self, name: str):
        return getattr(self.llm, name)

    def take(self) -> List[ChatResult]:
        taken, self.results = self.results, []
        return taken


def _usage(results: Sequence[ChatResult], seconds: float) -> Usage:
    return Usage(calls=len(results), prompt_tokens=sum(r.prompt_tokens for r in results),
                 completion_tokens=sum(r.completion_tokens for r in results),
                 cost_usd=sum(r.cost_usd for r in results), latency_s=seconds)


def _top_by_key(values: Sequence[Tuple[Action, float]], k: int) -> List[Action]:
    """The ``k`` best distinct keys, best first (a Tera variant is the same key as the plain move)."""
    best: dict = {}
    for action, value in values:
        key = action_key(action)
        if key not in best or value > best[key][1]:
            best[key] = (action, value)
    ranked = sorted(best.values(), key=lambda pair: -pair[1])
    return [a for a, _ in ranked[:k]]


class HeuristicBackend:
    """No LLM. ``propose`` and ``predict`` rank each side's actions by one turn of lookahead on Showdown's
    simulator, scored by SearchBot's evaluation, and keep the top ``k``, so they are comparable to an LLM's
    three-item shortlist. ``evaluate`` is ``SearchBot.evaluate_state`` itself."""

    name = "heuristic"
    is_llm = False
    score_range = 10.0  # its scores run from about -2 to 10, not 0 to 1: tolerances scale with this

    def __init__(self, engine: Any, k: int = prompts.TOP_N, samples: int = 4):
        self.engine, self.k, self.samples = engine, k, samples
        self.roles = search.heuristic_roles(engine)

    def _ranked(self, state: BattleState, opp_state: BattleState) -> List[Action]:
        values = search._action_values(self.engine, state, opp_state, 1, self.roles, min, self.samples)
        return _top_by_key(values, self.k)

    def propose(self, state: BattleState, opp_state: BattleState) -> Out:
        start = time.perf_counter()
        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            # A forced switch is not searched (PokeChampAgent asks propose alone): HeuristicBot's pick first
            pick = HeuristicBot().choose_action(state)
            actions = [pick] + [a for a in state.get_legal_actions() if a != pick][: self.k - 1]
        else:
            actions = self._ranked(state, opp_state)
        return Out(actions, Usage(latency_s=time.perf_counter() - start))

    def predict(self, state: BattleState, opp_state: BattleState) -> Out:
        start = time.perf_counter()
        actions = self._ranked(opp_state, state)  # the same lookahead, played from their side
        return Out(actions, Usage(latency_s=time.perf_counter() - start))

    def evaluate(self, state: BattleState, opp_state: BattleState) -> Out:
        start = time.perf_counter()
        score = SearchBot(engine=self.engine).evaluate_state(state, opp_state)
        return Out(float(score), Usage(latency_s=time.perf_counter() - start))


_BARE_NUMBER = re.compile(r"^\s*\d+(\.\d+)?%?\s*$")


class LLMBackend:
    """An LLM in all three roles, through ``agents/pokechamp/search.py``'s role functions."""

    is_llm = True
    score_range = 1.0

    def __init__(self, llm: Any, name: str = "llm"):
        self.counting = CountingLLM(llm)
        self.name = name

    def _run(self, fn, state: BattleState, with_actions: bool = False) -> Out:
        start = time.perf_counter()
        value = fn(self.counting, state)
        seconds = time.perf_counter() - start
        results = self.counting.take()
        raw = [r.text for r in results]
        llm_only = None
        if with_actions and raw:
            llm_only = prompts.parse_actions(raw[-1], state)
        return Out(value, _usage(results, seconds), raw, llm_only)

    def propose(self, state: BattleState, opp_state: BattleState) -> Out:
        return self._run(search.candidate_actions, state, with_actions=True)

    def predict(self, state: BattleState, opp_state: BattleState) -> Out:
        return self._run(search.opponent_actions, opp_state, with_actions=True)

    def evaluate(self, state: BattleState, opp_state: BattleState) -> Out:
        return self._run(search.evaluate_leaf, state)


def reply_is_clean_actions(raw: str, state: BattleState) -> Tuple[bool, str]:
    """True when every non-empty line of an action reply names a legal action: no invented moves, no prose."""
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return False, "empty reply"
    legal = prompts.parse_actions(raw, state)
    if len(legal) < len(lines):
        unparsed = [ln for ln in lines if not prompts.parse_actions(ln, state)]
        return False, f"{len(unparsed)} of {len(lines)} lines name no legal action: {unparsed[:3]}"
    return True, ""


class PorimonBackend:
    """Porimon (``agents/porimon``) choosing one action. Only ``propose`` applies: the agent has no search, so there is
    nothing to predict or score. ``Out.value`` is the action the agent would play (its fallback after a bad answer),
    and ``Out.raw`` the model's replies, so the legality checks see a bad answer even when the fallback hides it.
    Memory is empty here: a recorded position has no earlier turns and the note store is a fresh directory."""

    is_llm = True
    score_range = 1.0

    def __init__(self, llm: Any, name: str, tools: bool, memory_dir: str):
        from agents.porimon.agent import PorimonAgent

        self.counting = CountingLLM(llm)
        self.agent = PorimonAgent(llm=self.counting, tools="tools" if tools else "precomputed", memory_dir=memory_dir, reflect=False)
        self.name = name

    def propose(self, state: BattleState, opp_state: BattleState) -> Out:
        self.agent.reset(f"eval-{id(state)}")  # a fresh short-term memory per position
        self.agent.fallback_used = False
        start = time.perf_counter()
        action = self.agent.choose_action(state)
        seconds = time.perf_counter() - start
        results = self.counting.take()
        out = Out([action], _usage(results, seconds), [r.text for r in results])
        out.fallback = self.agent.fallback_used
        return out

    @staticmethod
    def reply_check(raw: str, state: BattleState) -> Tuple[bool, str]:
        from agents.porimon.agent import reply_action_number

        if reply_action_number(raw, len(state.get_legal_actions())) is None:
            return False, f"no listed action number in the last reply: {raw[:80]!r}"
        return True, ""


def reply_is_bare_number(raw: str) -> bool:
    return bool(_BARE_NUMBER.match(raw))


# --- choosing a backend from the command line ---


class EvalConfigError(Exception):
    pass


def parse_spec(spec: str) -> Tuple[str, Optional[str], Optional[str]]:
    """``heuristic`` or ``llm:<provider>/<model>``."""
    if spec == "heuristic":
        return "heuristic", None, None
    for prefix in ("llm", "porimon", "porimon-tools"):
        if spec.startswith(prefix + ":") and "/" in spec[len(prefix) + 1:]:
            provider, model = spec[len(prefix) + 1:].split("/", 1)
            return prefix, provider, model
    raise EvalConfigError(
        f"--eval-backend must be 'heuristic', 'llm:<provider>/<model>', 'porimon:<provider>/<model>' or "
        f"'porimon-tools:<provider>/<model>', got {spec!r}")


def is_paid(provider: str, model: str) -> bool:
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise EvalConfigError(f"unknown provider {provider!r}; choose from {sorted(PROVIDERS)}")
    return price_for(provider, model).input_per_m > 0 or price_for(provider, model).output_per_m > 0


def make_backend(spec: str, engine: Any, allow_spend: bool = False, max_usd: float = 0.0,
                 log_dir: Optional[str] = None, budget_path: Optional[str] = None) -> Any:
    kind, provider, model = parse_spec(spec)
    if kind == "heuristic":
        return HeuristicBackend(engine)
    assert provider and model
    if is_paid(provider, model):
        if not allow_spend:
            raise EvalConfigError(
                f"{provider}/{model} is a paid model. Pass --eval-allow-spend and --eval-max-usd N once the maintainer has approved the spend.")
        if max_usd <= 0:
            raise EvalConfigError("a paid run needs --eval-max-usd greater than 0")
    budget = None
    if budget_path:
        budget = DailyBudget(budget_path, max_usd=max_usd if max_usd > 0 else 0.0)
    if kind.startswith("porimon"):
        import tempfile

        client = LLMClient.from_env(provider, model, agent="PorimonEval", log_dir=log_dir, budget=budget, retries=0)
        return PorimonBackend(client, f"{kind}:{provider}/{model}", kind == "porimon-tools", tempfile.mkdtemp(prefix="porimon-eval-"))
    client = LLMClient.from_env(provider, model, agent="PokeChampEval", log_dir=log_dir, budget=budget)
    return LLMBackend(client, name=f"{provider}/{model}")
