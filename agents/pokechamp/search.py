"""Depth-limited minimax with pluggable "roles" at the nodes.

A search node needs three things, bundled in ``Roles``:
  1. ``propose(state)``: our candidate actions,
  2. ``predict(opp_state)``: the opponent's likely replies (``opp_state`` is the battle from their side),
  3. ``evaluate(state, opp_state)``: a score for a position, from our side (higher is better).

``heuristic_roles`` fills them in with SearchBot's code: every legal action, every reply, and
``evaluate_state``. It is free and fast, so write ``search`` against it first. ``llm_roles`` fills them
in with the LLM functions below; swap them in one at a time once the search works.

Pokémon turns are simultaneous: both sides pick, then the turn resolves. So one ply of minimax is
"for each of our actions, for each of their replies, step the engine once":

    result = engine.step(state, opp_state, ours, theirs)
    result.state1, result.state2   # the next position, from our side and from theirs
    result.winner                  # "p1" (us), "p2", "draw", or None while the battle goes on

Call count: with ``a`` candidates and ``r`` replies, depth ``d`` reaches ``(a * r) ** d`` leaves.
4 x 4 at depth 2 is 256 leaves, so an LLM ``evaluate`` at every leaf is 256 calls per decision.
Count them with ``FakeLLM`` before you spend money.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Generator, List, Optional, Protocol, Tuple

from agents.pokechamp import prompts
from agents.v0_heuristic.agent import HeuristicBot
from agents.v1_search.agent import SearchBot
from arena.llm import LLMClient
from pkmn_engine.action import Action
from pkmn_engine.deterministic import StepResult
from pkmn_engine.state import BattleState


class Engine(Protocol):
    """``DeterministicEngine`` (fast, rough) or ``ShowdownSimEngine`` (Showdown's own rules, needs Node)."""

    def step(self, s1: BattleState, s2: BattleState, action1: Action, action2: Action) -> StepResult: ...


LEAF_WORKERS = 8  # LLM leaf scores sent at once; each is an independent HTTP call

Position = Tuple[BattleState, BattleState]  # (our view, the opponent's view)
Job = Tuple[BattleState, BattleState, List[Tuple[Action, Action]], int]  # a position, its (ours, theirs) pairs, its rounds
Rounds = Generator[List[StepResult], None, None]  # one list of step results per round
Reduce = Callable[[List[float]], float]  # folds one action's values over the opponent's replies, in reply order


def describe_action(action: Action) -> str:
    """An action as a short string for logs: ``move:earthquake``, ``move:earthquake+tera``, ``switch:garchomp``."""
    return f"{action.type.value}:{action.choice}" + ("+tera" if action.terastallize else "")


@dataclass
class DecisionTrace:
    """What one decision's search saw at the root, for ``PokeChampAgent`` to log. Set on the LLM client
    (``llm.decision_trace``) before the search. Each field keeps the first thing offered, which is the
    root's: the proposed actions, the predicted replies, and each candidate's value."""

    proposed: Optional[List[Action]] = None
    replies: Optional[List[Action]] = None
    values: Optional[List[Tuple[Action, float]]] = None
    # At depth 2 (``_pruned_values``): True when every kept action got its second turn (the values are depth-2 values),
    # False when the time budget ran out first (the values are the depth-1 ones), None when depth 2 wasn't tried.
    depth2_completed: Optional[bool] = None
    # The root call's values for every candidate, kept when ``values`` is later replaced by the deeper values of the
    # kept actions (one turn deep under ``_pruned_values``, else the search's depth); the opponent's replies; and the
    # mean over sims of each (candidate, reply) pair (candidates x replies; None when there were no replies).
    root_values: Optional[List[Tuple[Action, float]]] = None
    root_replies: Optional[List[Action]] = None
    pair_values: Optional[List[List[float]]] = None
    _claimed: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def note_proposed(self, actions: List[Action]) -> None:
        with self._lock:
            if self.proposed is None:
                self.proposed = list(actions)

    def note_replies(self, actions: List[Action]) -> None:
        with self._lock:
            if self.replies is None:
                self.replies = list(actions)

    def claim_values(self) -> bool:
        """True for the first caller only: the root ``_action_values`` call."""
        with self._lock:
            first, self._claimed = not self._claimed, True
            return first

    def to_log(self) -> dict:
        """The candidates (with a value where the search gave one) and the replies, as JSON-ready data."""
        if self.values is not None:
            candidates = [{"action": describe_action(a), "value": round(v, 4)} for a, v in self.values]
        else:
            candidates = [{"action": describe_action(a), "value": None} for a in self.proposed or []]
        return {"candidates": candidates, "replies": [describe_action(a) for a in self.replies or []]}


class SearchTimeout(Exception):
    """The time budget ran out inside a second-turn search, or the decision was answered without the search."""


@dataclass
class Budget:
    """One decision's time limit: ``expired()`` turns true ``ms`` after ``Budget.start``, or once ``cancelled``.
    ``clock`` is injectable for tests.

    A caller that must answer by the deadline whatever the search is doing (``PokeChampNoLLM``) runs the search on
    another thread, reads ``first_turn`` at the deadline, and sets ``cancelled`` so the search stops at its next check:
    before each sample round, and before each kept pair's deeper turns."""

    deadline: float
    clock: Callable[[], float] = time.monotonic
    depth2_completed: Optional[bool] = None  # set by ``_pruned_values``; None until it has run
    # (rounds played, values): the root's one-turn values over the sample rounds played so far, rewritten after each
    # round (``_action_values``' ``report``). Every action has the same rounds, so the values compare.
    first_turn: Optional[Tuple[int, List[Tuple[Action, float]]]] = None
    cancelled: bool = False

    @classmethod
    def start(cls, ms: float, clock: Callable[[], float] = time.monotonic) -> "Budget":
        return cls(deadline=clock() + ms / 1000.0, clock=clock)

    def expired(self) -> bool:
        return self.cancelled or self.clock() >= self.deadline


@dataclass
class Roles:
    propose: Callable[[BattleState], List[Action]]
    predict: Callable[[BattleState], List[Action]]
    evaluate: Callable[[BattleState, BattleState], float]
    evaluate_many: Optional[Callable[[List[Position]], List[float]]] = None  # scores a batch at once
    trace: Optional[DecisionTrace] = None  # filled with the root's candidates and values when set
    # With several samples, score only the first unfinished sim of each pair and give that score to all of
    # its unfinished sims; finished ones still count as wins or losses. One LLM leaf call per pair, not N.
    one_leaf_per_pair: bool = False
    budget: Optional[Budget] = None  # when set, ``_pruned_values`` stops deepening once it expires
    # At the root of ``_pruned_values`` only: extra score per candidate, added to its one-turn value when choosing which
    # ``top_k`` actions get the deeper turns (``agents/arceus_rank``). It never changes a value, only which actions are
    # kept; None keeps the plain order.
    rank_bonus: Optional[Callable[[BattleState, List[Action]], List[float]]] = None

    def evaluate_all(self, positions: List[Position]) -> List[float]:
        if self.evaluate_many is not None:
            return self.evaluate_many(positions)
        return [self.evaluate(state, opp_state) for state, opp_state in positions]


def heuristic_roles(engine: Engine, sweep_value: Optional[float] = None, monotone_eval: bool = True) -> Roles:
    """No LLM: every legal action, every opponent reply, SearchBot's evaluation."""
    bot = (SearchBot(engine=engine, monotone_eval=monotone_eval) if sweep_value is None
           else SearchBot(engine=engine, sweep_value=sweep_value, monotone_eval=monotone_eval))
    return Roles(
        propose=lambda state: state.get_legal_actions(),
        predict=lambda opp_state: SearchBot._replies(engine, opp_state),
        evaluate=bot.evaluate_state,
    )


def llm_roles(llm: LLMClient, leaf_workers: int = LEAF_WORKERS) -> Roles:
    """The paper's three LLM roles. Leaves are one call per (ours, theirs) pair however many sims each pair
    has, so ``POKECHAMP_SAMPLES`` adds simulator work, not paid calls."""
    return Roles(
        propose=lambda state: candidate_actions(llm, state),
        predict=lambda opp_state: opponent_actions(llm, opp_state),
        evaluate=lambda state, opp_state: evaluate_leaf(llm, state),
        evaluate_many=lambda positions: evaluate_leaves(llm, [state for state, _ in positions], leaf_workers),
        one_leaf_per_pair=True,
        trace=getattr(llm, "decision_trace", None),
    )


def opponent_view(state: BattleState, engine: Optional[Engine] = None) -> BattleState:
    """The battle from the opponent's side, with moves filled in for the ones it hasn't shown.

    The filler has to be something ``engine`` can play. Showdown's simulator rejects SearchBot's
    ``guessTYPE`` stand-ins, so on an engine with ``sample_sets`` each revealed opponent gets the
    rest of one sampled random-battle set: real moves marked ``sampled``, and the set's item,
    ability and Tera type where its own are unknown (marked ``*_sampled``), so every step plays
    the same set. Otherwise, as on the fast sim, it gets the guessed STAB attacks."""
    sample = getattr(engine, "sample_sets", None)
    if sample is None:
        return SearchBot()._opponent_view(state)
    opp = SearchBot()._opponent_view(state, guess=False)
    for mon, drawn in zip(opp.team, sample(opp.team)):
        mon.moves.extend(drawn.moves)
        if mon.item == "unknown_item":
            mon.item, mon.item_sampled = drawn.item, True
        if not mon.ability and drawn.ability:
            mon.ability, mon.ability_sampled = drawn.ability, True
        if not mon.tera_type and drawn.tera_type:
            mon.tera_type, mon.tera_sampled = drawn.tera_type, True
    return opp


# --- The LLM's three roles --------------------------------------------------


def _with_tool_pick(actions: List[Action], state: BattleState) -> List[Action]:
    """The LLM's shortlist plus HeuristicBot's pick, so a bad answer still leaves a sound action to try.
    Falls back to every legal action when the LLM named none."""
    shortlist = list(actions) or list(state.get_legal_actions())
    pick = HeuristicBot().choose_action(state)
    if pick not in shortlist:
        shortlist.append(pick)
    return shortlist


def candidate_actions(llm: LLMClient, state: BattleState) -> List[Action]:
    """Role 1: the LLM's shortlist of our actions (use ``prompts.propose_prompt`` and ``prompts.parse_actions``).

    PokeChamp adds tool picks to the shortlist (the best one-step move, the best switch), so a bad
    LLM answer can't leave the search with nothing good to try. Never return an empty list."""
    reply = llm.chat(prompts.propose_prompt(state), meta={"role": "propose", "turn": state.turn_number})
    actions = _with_tool_pick(prompts.parse_actions(reply.text, state), state)
    trace = getattr(llm, "decision_trace", None)
    if trace is not None:
        trace.note_proposed(actions)
    return actions


def opponent_actions(llm: LLMClient, opp_state: BattleState) -> List[Action]:
    """Role 2: the opponent's likely replies. ``opp_state`` is already from their side."""
    reply = llm.chat(prompts.predict_prompt(opp_state), meta={"role": "predict", "turn": opp_state.turn_number})
    actions = _with_tool_pick(prompts.parse_actions(reply.text, opp_state), opp_state)
    trace = getattr(llm, "decision_trace", None)
    if trace is not None:
        trace.note_replies(actions)
    return actions


def evaluate_leaf(llm: LLMClient, state: BattleState) -> float:
    """Role 3: the LLM's score for a position, from our side (use ``prompts.evaluate_prompt`` and ``parse_score``)."""
    reply = llm.chat(prompts.evaluate_prompt(state), meta={"role": "evaluate", "turn": state.turn_number})
    return prompts.parse_score(reply.text)


def evaluate_leaves(llm: LLMClient, states: List[BattleState], workers: int = LEAF_WORKERS) -> List[float]:
    """``evaluate_leaf`` for several positions, ``workers`` calls at a time, in the order given."""
    if len(states) <= 1:
        return [evaluate_leaf(llm, state) for state in states]
    with ThreadPoolExecutor(max_workers=min(workers, len(states))) as pool:
        return list(pool.map(lambda state: evaluate_leaf(llm, state), states))


# --- Search ----------------------------------------------------------------


def mixed_reduce(lam: float) -> Reduce:
    """``lam`` times the worst reply plus ``1 - lam`` times the mean over replies; 1.0 is plain ``min``."""
    if lam >= 1.0:
        return min
    return lambda values: lam * min(values) + (1 - lam) * sum(values) / len(values)


def search_settings() -> Tuple[int, Reduce]:
    """``(samples, reduce)`` from ``POKECHAMP_SAMPLES`` (default 1) and ``POKECHAMP_LAMBDA`` (default 1.0)."""
    samples = int(os.environ.get("POKECHAMP_SAMPLES", "").strip() or 1)
    lam = float(os.environ.get("POKECHAMP_LAMBDA", "").strip() or 1.0)
    return samples, mixed_reduce(lam)


def depth_settings() -> Tuple[int, int, int]:
    """``(depth, top_k, samples2)`` from ``POKECHAMP_DEPTH`` (default 1), ``POKECHAMP_TOPK`` (default 3, 0 = no
    pruning) and ``POKECHAMP_SAMPLES2`` (default 2). ``top_k`` and ``samples2`` only matter from depth 2 on
    (``search._pruned_values``, which handles depth 3 and deeper too; each turn costs about ``top_k * samples2`` times
    the one before, see ``_deepen``). ``replies_setting`` reads the separate reply count."""
    def read(name: str, default: int) -> int:
        return int(os.environ.get(name, "").strip() or default)

    return read("POKECHAMP_DEPTH", 1), read("POKECHAMP_TOPK", 3), max(1, read("POKECHAMP_SAMPLES2", 2))


def replies_setting(top_k: int) -> int:
    """How many of the opponent's replies are kept per kept action: ``POKECHAMP_TOPK_REPLIES``, default ``top_k``."""
    return max(1, int(os.environ.get("POKECHAMP_TOPK_REPLIES", "").strip() or top_k))


def _terminal_value(winner: str, depth: int) -> float:
    """A finished battle's score. ``depth`` is the turns left when it ended, so a sooner win scores
    higher and a sooner loss lower: the search takes a KO now over the same KO next turn."""
    if winner == "p1":
        return 1000.0 + depth
    elif winner == "p2":
        return -1000.0 - depth
    return 0.0


def _action_values(engine: Engine, state: BattleState, opp_state: BattleState, depth: int, roles: Roles,
                   reduce: Reduce = min, samples: int = 1, keep: Optional[dict] = None,
                   interruptible: bool = False, report: Optional[Budget] = None) -> List[Tuple[Action, float]]:
    """Each proposed action with its value over the opponent's replies, ``depth`` turns deep.

    ``reduce`` folds an action's per-reply values, listed in the order ``roles.predict`` returned the
    replies. The default, ``min``, is the worst case.

    ``samples`` is how many times each (ours, theirs) pair is simulated; a pair's value is the mean
    over them, so one unlucky damage roll, crit or miss can't decide it. With more than one sample,
    an engine with ``step_many`` plays each sample in one round trip for every pair, sharing one seed;
    one sample steps each pair on its own, as before.

    ``keep``, when given, is filled for ``_pruned_values`` with ``candidates``, ``replies``, ``pairs`` (the
    pair list), ``pair_values`` (mean per pair) and ``rounds`` (each sample's step results, parallel to ``pairs``).
    It is left empty when there are no replies.

    ``predict`` runs once per node: the opponent's options don't depend on which action we pick.
    On the last turn the positions are collected first and scored in one ``evaluate_all`` batch,
    so LLM leaf scores go out in parallel.

    ``interruptible`` raises ``SearchTimeout`` between sample rounds once ``roles.budget`` has expired
    (``_pruned_values`` sets it for its second-turn searches). A cancelled ``roles.budget`` raises it there whatever
    ``interruptible`` says.

    ``report``, at depth 1, gets ``Budget.first_turn`` after every sample round: the values over the rounds played so
    far. The leaves are then scored round by round instead of all at the end; the values come out the same.
    (Not with ``one_leaf_per_pair``, which scores each pair once, at the end.)

    At depth 1 every round goes to the engine at once (``_rounds``). Deeper, each round's positions are searched before
    the next round is played."""
    trace = roles.trace if roles.trace is not None and roles.trace.claim_values() else None  # set at the root only
    node = _Node.of(roles, state, opp_state)
    if not node.replies:
        flat = _unsearched(roles, state, opp_state, node)
        if trace is not None:
            trace.values = trace.root_values = flat
            trace.root_replies = []
        return flat
    if trace is not None and keep is None:
        keep = {}  # only read for the trace
    jobs = [(state, opp_state, node.steps, max(1, samples))]
    source = _rounds(engine, jobs, roles.budget) if depth == 1 else _rounds_one_by_one(engine, jobs)
    try:
        result = _node_values(engine, node, depth, roles, reduce, samples, source, keep, interruptible, report)
    finally:
        source.close()
    if trace is not None:
        trace.values = trace.root_values = result
        trace.root_replies = list(node.replies)
        trace.pair_values = keep["pair_values"] if keep else None
    return result


@dataclass
class _Node:
    """A search node's candidates, the opponent's replies, and every (candidate, reply) pair: as indexes (``pairs``)
    and as actions (``steps``)."""

    candidates: List[Action]
    replies: List[Action]
    pairs: List[Tuple[int, int]]
    steps: List[Tuple[Action, Action]]

    @classmethod
    def of(cls, roles: Roles, state: BattleState, opp_state: BattleState) -> "_Node":
        candidates, replies = roles.propose(state), roles.predict(opp_state)
        pairs = [(i, j) for i in range(len(candidates)) for j in range(len(replies))]
        return cls(candidates, replies, pairs, [(candidates[i], replies[j]) for i, j in pairs])


def _unsearched(roles: Roles, state: BattleState, opp_state: BattleState, node: _Node) -> List[Tuple[Action, float]]:
    """Every candidate valued at the position as it stands, for a node with no replies to search the opponent's side
    with: an empty min or mean would call every action a sure win."""
    here = roles.evaluate(state, opp_state)
    return [(ours, here) for ours in node.candidates]


def _rounds(engine: Engine, jobs: List[Job], budget: Optional[Budget]) -> Rounds:
    """Each job's sample rounds, job by job: one list of step results per round, in the job's pair order. A job is
    ``(state, opp_state, steps, rounds)``. An engine with ``step_rounds`` (``ShowdownSimEngine``) gets every round in
    one request and plays them while the caller reads the ones already done, with the results one ``step_many`` call
    per round would give; it skips what is left once ``budget`` runs out. Otherwise each round is played when it is
    read (``_rounds_one_by_one``). The caller must ``close()`` it."""
    step_rounds = getattr(engine, "step_rounds", None)
    if step_rounds is None or any(n < 2 for *_, n in jobs):  # one sample steps each pair on its own seed
        return _rounds_one_by_one(engine, jobs)
    rounds: Rounds = step_rounds(jobs, time_limit=None if budget is None else budget.deadline - budget.clock())
    return rounds


def _rounds_one_by_one(engine: Engine, jobs: List[Job]) -> Rounds:
    """``_rounds`` with one engine call per round, made when the round is read: ``step_many`` with several samples (a
    seed per round), else ``step`` for each pair."""
    for state, opp_state, steps, n in jobs:
        step_many = getattr(engine, "step_many", None) if n > 1 else None
        for _ in range(n):
            if step_many is not None:
                yield step_many(state, opp_state, steps)
            else:
                yield [engine.step(state, opp_state, ours, theirs) for ours, theirs in steps]


def _node_values(engine: Engine, node: _Node, depth: int, roles: Roles, reduce: Reduce, samples: int,
                 source: Rounds, keep: Optional[Dict[str, Any]] = None, interruptible: bool = False,
                 report: Optional[Budget] = None) -> List[Tuple[Action, float]]:
    """``_action_values`` for a node with replies, reading its ``samples`` rounds from ``source``."""
    candidates, replies, pairs = node.candidates, node.replies, node.pairs
    totals: List[List[float]] = [[0.0] * len(replies) for _ in candidates]
    leaves: List[Tuple[int, int, Position]] = []
    rounds: List[List[StepResult]] = []
    budget = roles.budget
    report = report if depth == 1 and not roles.one_leaf_per_pair else None
    leaf_values: List[float] = []  # with ``report``: each leaf's value, scored the round it was reached
    for _ in range(max(1, samples)):
        if budget is not None and (budget.cancelled or (interruptible and budget.expired())):
            raise SearchTimeout
        try:
            results = next(source)
        except TimeoutError:  # the engine skipped the round: the budget had run out
            raise SearchTimeout from None
        rounds.append(results)
        for (i, j), result in zip(pairs, results):
            if result.winner:
                totals[i][j] += _terminal_value(result.winner, depth)
            elif depth == 1:
                leaves.append((i, j, (result.state1, result.state2)))
            else:
                totals[i][j] += search(engine, result.state1, result.state2, depth - 1, roles, reduce, samples)
        if report is not None:
            leaf_values += roles.evaluate_all([position for _, _, position in leaves[len(leaf_values):]])
            so_far = [row[:] for row in totals]
            for (i, j, _), value in zip(leaves, leaf_values):  # the order the final sum below uses
                so_far[i][j] += value
            played = len(rounds)
            report.first_turn = (played, [(ours, reduce([v / played for v in vs]))
                                          for ours, vs in zip(candidates, so_far)])
    if roles.one_leaf_per_pair:
        unfinished: Dict[Tuple[int, int], int] = {}
        for i, j, _ in leaves:
            unfinished[i, j] = unfinished.get((i, j), 0) + 1
        firsts: Dict[Tuple[int, int], Position] = {}
        for i, j, position in leaves:
            firsts.setdefault((i, j), position)
        for (i, j), value in zip(firsts, roles.evaluate_all(list(firsts.values()))):
            totals[i][j] += value * unfinished[i, j]
    else:
        scored = leaf_values if report is not None else roles.evaluate_all([position for _, _, position in leaves])
        for (i, j, _), value in zip(leaves, scored):
            totals[i][j] += value
    n = max(1, samples)
    values = [(ours, reduce([v / n for v in vs])) for ours, vs in zip(candidates, totals)]
    if keep is not None:
        keep.update(candidates=candidates, replies=replies, pairs=pairs, rounds=rounds,
                    pair_values=[[v / n for v in vs] for vs in totals])
    return values


def search(engine: Engine, state: BattleState, opp_state: BattleState, depth: int, roles: Roles,
           reduce: Reduce = min, samples: int = 1, interruptible: bool = False) -> float:
    """Value of the position with ``depth`` turns left: max over ``roles.propose`` of ``reduce`` over
    ``roles.predict`` (``min`` by default).

    At ``depth == 0``, return ``roles.evaluate(state, opp_state)``. When a step ends the battle
    (``result.winner``), score it as a large win or loss instead of searching further. ``interruptible``
    is for ``_action_values``."""
    if depth == 0:
        return roles.evaluate(state, opp_state)
    return max((value for _, value in _action_values(engine, state, opp_state, depth, roles, reduce, samples, interruptible=interruptible)), default=-float("inf"))


def _deepen(engine: Engine, state: BattleState, opp_state: BattleState, depth: int, roles: Roles, reduce: Reduce,
            samples: int, top_k: int, top_k_replies: int, samples2: int,
            interruptible: bool) -> List[Tuple[Action, float]]:
    """``depth`` turns deep for the actions that look best after one turn, and only those. Recursive:
    ``_pruned_values`` is the root call (``interruptible=False``), the deeper levels are its own calls on
    the positions the kept pairs reach (``interruptible=True``, so a spent budget raises ``SearchTimeout``).

    1. Search every (ours, theirs) pair one turn deep with ``samples`` sims each, as at depth 1. At
       ``depth == 1`` that is the whole search.
    2. Keep our ``top_k`` actions by that value. For each, keep the ``top_k_replies`` replies that scored
       lowest for us (the opponent's best answers).
    3. For each kept pair, take its first ``samples2`` sims from step 1 and search the position each
       reached with this same function at ``depth - 1`` (``samples2`` sims per pair at that level too).
       A pair's value is the mean over those sims of the best action's value there; a sim that ended the
       battle scores as a win or loss (``_terminal_value`` with ``depth`` turns left).
    4. An action's value is ``reduce`` over its kept replies.

    Only the kept actions come back, each scored ``depth`` turns deep. Where the pruning drops nothing
    (``top_k`` and ``top_k_replies`` at or above the number of actions and replies) this is the full search
    with ``samples2`` sims below the root.

    Cost, in rounds of one step per (action, reply) pair, with ``k = top_k * top_k_replies``:
    ``R(1, s) = s`` and ``R(d, s) = s + k * samples2 * R(d - 1, samples2)``. Depth 2 with top_k = 2,
    samples = 8, samples2 = 2 is 8 + 4 * 2 * 2 = 24 rounds. Depth 3 is 8 + 8 * (2 + 8 * 2) = 152 rounds,
    6.3 times as many (about 6,000 steps against 1,000 at 40 pairs a turn). Each extra turn multiplies the
    cost by about ``k * samples2``, so depth 3 needs a long clock or a small ``top_k``.

    With ``roles.budget`` the deeper turns are anytime: kept pairs are searched best action first, worst
    replies first, and the deadline is checked before each pair and between sample rounds. At the root, if
    time runs out before every kept action is done, the depth-1 values of all actions come back instead (a
    partial deeper value for some actions can't be compared with a depth-1 value for the rest).

    At depth 2 the positions below are searched one turn deep, and every round of all of them goes to the engine in
    one request (``_best_one_turn``), in the order above, so the engine draws the same seeds as one call per round."""
    keep: dict = {}
    first = _action_values(engine, state, opp_state, 1, roles, reduce, samples, keep=keep, interruptible=interruptible,
                           report=None if interruptible else roles.budget)
    if depth == 1 or not keep:
        return first
    pair_values, rounds, pairs = keep["pair_values"], keep["rounds"], keep["pairs"]
    index = {pair: k for k, pair in enumerate(pairs)}
    bonus = [0.0] * len(first)
    if roles.rank_bonus is not None and not interruptible:  # the root only
        bonus = list(roles.rank_bonus(state, [a for a, _ in first]))
    ranked = sorted(range(len(first)), key=lambda i: -(first[i][1] + bonus[i]))  # stable: a tie keeps the proposed order
    # (action, [(reply, its first samples2 sims)]), best action first: a budget that runs out has spent its time on the
    # likeliest actions
    kept = []
    for i in ranked[:top_k]:
        worst_first = sorted(range(len(keep["replies"])), key=lambda j: pair_values[i][j])
        kept.append((i, [(j, [r[index[i, j]] for r in rounds[:samples2]]) for j in worst_first[:top_k_replies]]))
    below = [o for _, kept_replies in kept for _, outcomes in kept_replies for o in outcomes if not o.winner]
    best: Generator[float, None, None]
    if depth == 2:
        best = _best_one_turn(engine, [(o.state1, o.state2) for o in below], roles, reduce, samples2)
    else:
        best = (max((v for _, v in _deepen(engine, o.state1, o.state2, depth - 1, roles, reduce, samples2, top_k,
                                           top_k_replies, samples2, interruptible=True)), default=-float("inf"))
                for o in below)
    values = {}
    try:
        for i, kept_replies in kept:
            per_reply = []
            for j, outcomes in kept_replies:
                if roles.budget is not None and roles.budget.expired():
                    raise SearchTimeout
                per_reply.append(sum(_terminal_value(o.winner, depth) if o.winner else next(best)
                                     for o in outcomes) / len(outcomes))
            values[i] = reduce(per_reply)
    except SearchTimeout:
        if interruptible:
            raise
        _note_depth2(roles, False)
        return first
    finally:
        best.close()
    result = [(keep["candidates"][i], values[i]) for i in sorted(values)]
    if not interruptible:
        _note_depth2(roles, True)
        if roles.trace is not None:
            roles.trace.values = result
    return result


def _best_one_turn(engine: Engine, positions: List[Position], roles: Roles, reduce: Reduce,
                   samples: int) -> Generator[float, None, None]:
    """For each position in turn, the value of its best action one turn deep with ``samples`` sims per pair: ``max``
    over ``_action_values`` at depth 1, interrupted by a spent budget. Every round of every position goes to the engine
    in one request (``_rounds``)."""
    nodes = [_Node.of(roles, state, opp_state) for state, opp_state in positions]
    source = _rounds(engine, [(state, opp_state, node.steps, max(1, samples))
                              for (state, opp_state), node in zip(positions, nodes) if node.replies], roles.budget)
    try:
        for (state, opp_state), node in zip(positions, nodes):
            values = (_node_values(engine, node, 1, roles, reduce, samples, source, interruptible=True) if node.replies
                      else _unsearched(roles, state, opp_state, node))
            yield max((v for _, v in values), default=-float("inf"))
    finally:
        source.close()


def _pruned_values(engine: Engine, state: BattleState, opp_state: BattleState, roles: Roles, reduce: Reduce,
                   samples: int, top_k: int, samples2: int, depth: int = 2,
                   top_k_replies: Optional[int] = None) -> List[Tuple[Action, float]]:
    """``depth`` turns deep (default 2) for the ``top_k`` actions that look best after one turn, and
    their ``top_k_replies`` (default ``top_k``) worst replies. See ``_deepen``, which does the work.

    The deepest turn's completion is recorded for ``DecisionTrace.depth2_completed`` and
    ``Budget.depth2_completed``: True when every kept pair got all its turns, False when the budget
    ran out and the depth-1 values came back."""
    return _deepen(engine, state, opp_state, depth, roles, reduce, samples, top_k,
                   top_k if top_k_replies is None else top_k_replies, samples2, interruptible=False)


def _note_depth2(roles: Roles, completed: bool) -> None:
    """Record whether the deeper turns finished for every kept action."""
    if roles.budget is not None:
        roles.budget.depth2_completed = completed
    if roles.trace is not None:
        roles.trace.depth2_completed = completed


def minimax(state: BattleState, depth: int, roles: Roles, engine: Engine, reduce: Reduce = min,
            samples: int = 1, top_k: int = 0, samples2: int = 2, top_k_replies: Optional[int] = None) -> Action:
    """The root: build ``opponent_view(state, engine)``, then return the proposed action with the best value.

    The root is ``search``'s top layer, except it remembers which action produced the best value.
    On a tie, the action proposed first wins. At ``depth >= 2`` with ``top_k > 0`` the deeper turns are
    searched only for the best ``top_k`` actions and their ``top_k_replies`` (default ``top_k``) worst replies
    (``_pruned_values``); ``top_k = 0`` searches every pair at every level, which is ``(pairs * samples) ** depth`` steps."""
    assert depth >= 1, "minimax needs at least one turn of lookahead"
    opp_state = opponent_view(state, engine)
    if depth >= 2 and top_k > 0:
        values = _pruned_values(engine, state, opp_state, roles, reduce, samples, top_k, samples2,
                                depth=depth, top_k_replies=top_k_replies)
    else:
        values = _action_values(engine, state, opp_state, depth, roles, reduce, samples, report=roles.budget)
    return max(values, key=lambda pair: pair[1])[0]
