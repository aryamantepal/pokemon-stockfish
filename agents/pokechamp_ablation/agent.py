"""PokeChamp with the LLM in exactly one role, to find which role costs it games.

``POKECHAMP_LLM_ROLE`` picks the role the LLM plays; SearchBot's code (``search.heuristic_roles``) plays the other two:

* ``propose``: the LLM's shortlist of our actions (plus HeuristicBot's pick, as in PokeChamp)
* ``opponent``: the LLM's prediction of the opponent's replies (plus HeuristicBot's pick)
* ``leaf``: the LLM scores leaf positions, one call per (ours, theirs) pair (``Roles.one_leaf_per_pair``)

The search is ``POKECHAMP_SAMPLES`` sims per pair with ``POKECHAMP_LAMBDA`` (``search.search_settings``), and
``POKECHAMP_DEPTH``, ``POKECHAMP_TOPK``, ``POKECHAMP_TOPK_REPLIES`` and ``POKECHAMP_SAMPLES2`` set how deep (``search.depth_settings``; depth 1 by default).
Every decision with more than one legal action searches, forced switches included.

``POKECHAMP_TOTAL_USD`` is a spend cap for the whole run that doesn't reset at midnight: the budget's
day is pinned to the day the agent starts. Past it, ``LLMAgent`` plays its fallback and flags the battle.
"""

from __future__ import annotations

import functools
import json
import os
from dataclasses import replace
from datetime import date

from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp import search
from agents.pokechamp.search import depth_settings, heuristic_roles, llm_roles, minimax, replies_setting
from arena.llm import DailyBudget, LLMClient, Price
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

ROLES = ("propose", "opponent", "leaf")
# The leaf role sends one call per pair, about 100 a decision: twice PokeChamp's 8 at once keeps it inside the 60 s clock
search.LEAF_WORKERS = 16
CALL_TIMEOUT = 20.0  # seconds; DeepSeek took at most 7.2 s per call over 3,000 calls


def _root_only(root, inner):
    """``root`` for the first call (the decision's own position), ``inner`` after it. Deeper searches call
    ``propose`` once per node, so without this an LLM proposer would be asked at every node of depth 2."""
    called = False

    def propose(state):
        nonlocal called
        if called:
            return inner(state)
        called = True
        return root(state)
    return propose


class PokeChampAblation(PokeChampAgent):
    def __init__(self, name: str = ""):
        self.role = os.environ.get("POKECHAMP_LLM_ROLE", "").strip()
        tag = os.environ.get("POKECHAMP_RUN_TAG", "").strip()
        if self.role not in ROLES:
            raise ValueError(f"POKECHAMP_LLM_ROLE must be one of {ROLES}, not {self.role!r}")
        name = name or f"PokeChampLLM-{self.role}{('-' + tag) if tag else ''}"
        provider = os.environ.get("POKECHAMP_PROVIDER", "").strip() or "deepseek"
        model = os.environ.get("POKECHAMP_MODEL", "").strip() or "deepseek-chat"
        cap = float(os.environ.get("POKECHAMP_TOTAL_USD", "").strip() or 1.0)
        day = date.today()
        # A stalled provider must fail inside the 60 s clock: two tries of CALL_TIMEOUT, then the fallback plays
        # that decision and the battle is flagged. At 120 s a stuck call forfeits every battle until it returns.
        timeout = float(os.environ.get("POKECHAMP_CALL_TIMEOUT", "").strip() or CALL_TIMEOUT)
        # POKECHAMP_PRICE_IN / _OUT (USD per million tokens) override arena.llm.PRICES, for a model it doesn't list
        price_in = os.environ.get("POKECHAMP_PRICE_IN", "").strip()
        price = Price(float(price_in), float(os.environ["POKECHAMP_PRICE_OUT"])) if price_in else None
        llm = LLMClient.from_env(provider, model, agent=name, timeout=timeout, price=price)
        # POKECHAMP_EXTRA_BODY: JSON merged into every request, e.g. {"thinking": {"type": "disabled"}} for a reasoning model
        extra = json.loads(os.environ.get("POKECHAMP_EXTRA_BODY", "").strip() or "{}")
        if extra:
            llm.chat = functools.partial(llm.chat, **extra)
        llm.budget = DailyBudget(llm.log_dir / f"total-budget-{self.role}{('-' + tag) if tag else ''}.json", max_usd=cap, max_tokens=0, today=lambda: day)
        super().__init__(name=name, llm=llm)

    def roles(self):
        heuristic, llm = heuristic_roles(self.engine), llm_roles(self.llm)
        if self.role == "propose":
            return replace(heuristic, propose=_root_only(llm.propose, heuristic.propose), trace=llm.trace)
        if self.role == "opponent":
            return replace(heuristic, predict=llm.predict, trace=llm.trace)
        return replace(heuristic, evaluate=llm.evaluate, evaluate_many=llm.evaluate_many, trace=llm.trace,
                       one_leaf_per_pair=True)

    def _decide(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if len(legal) <= 1 or state.opponent_active is None:
            return legal[0] if legal else Action.create_move("struggle")
        depth, top_k, samples2 = depth_settings()
        return minimax(state, depth, self.roles(), self.engine, reduce=self.reduce, samples=self.samples,
                       top_k=top_k, samples2=samples2, top_k_replies=replies_setting(top_k))
