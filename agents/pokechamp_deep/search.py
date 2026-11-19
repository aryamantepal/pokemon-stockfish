"""Depth-2 minimax that fits the clock: pruned, cached and parallel.

Plain depth 2 over ``a`` candidates and ``r`` replies makes about ``1 + 1 + a*r*(2 + a*r)`` LLM calls
(341 for a = r = 4), one after another. This search keeps depth 2 and cuts the calls three ways:

* Prune. The root steps every candidate against every reply and scores those positions (depth 1).
  Only the best ``ROOT_KEEP`` candidates are searched a second ply, and for each only its
  ``REPLY_KEEP`` worst replies (the ones that set its minimax value). A second-ply node considers
  its first ``NODE_CANDIDATES`` actions and ``NODE_REPLIES`` replies. If the root already has a forced
  win it returns without a second ply.
* Cache. ``CachingLLM`` answers a repeated prompt from memory within one decision, thread-safe.
* Parallelise. Propose and predict at the root run together, then all second-ply nodes' propose and
  predict calls run together, then every second-ply leaf is scored in one ``evaluate_all`` batch.
  All ``engine.step`` calls stay on the calling thread (the engine is not thread-safe); only LLM
  calls go to threads, and only when ``roles.parallel_safe``.

Worst case is ``worst_case_calls()`` = 42 calls in 4 sequential waves, against 341 in about 340.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple, TypeVar

from agents.pokechamp import prompts
from agents.pokechamp.search import Engine, Position, Roles, _terminal_value, opponent_view
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

ROOT_KEEP = 2  # root candidates searched a second ply
REPLY_KEEP = 2  # per kept candidate, its lowest-valued replies searched a second ply
NODE_CANDIDATES = 2  # our actions considered inside a second-ply node
NODE_REPLIES = 2  # replies considered inside a second-ply node
MAX_CALLS = 60  # the budget a decision must stay under
FORCED_WIN = 1000.0  # a depth-1 value at or above this is a forced win: stop searching

T = TypeVar("T")


def worst_case_calls() -> int:
    """Most LLM calls one decision can make, before the cache removes any repeats."""
    candidates = prompts.TOP_N + 1  # the LLM's picks plus HeuristicBot's
    root_leaves = candidates * candidates
    nodes = ROOT_KEEP * REPLY_KEEP
    return 2 + root_leaves + 2 * nodes + nodes * NODE_CANDIDATES * NODE_REPLIES


class CachingLLM:
    """Wraps an LLM client for one decision: a prompt already asked is not asked again.

    Thread-safe. Two threads asking the same prompt share one call. Failures are not cached.
    ``calls`` counts the calls that reached the wrapped client."""

    def __init__(self, llm):
        self._llm = llm
        self._lock = threading.Lock()
        self._cache: dict = {}
        self.calls = 0

    def __getattr__(self, name):
        # Anything else (such as the agent's ``decision_trace``) comes from the wrapped client
        return getattr(self._llm, name)

    def chat(self, messages, **kwargs):
        key = json.dumps(list(messages), sort_keys=True)
        with self._lock:
            future = self._cache.get(key)
            owner = future is None
            if owner:
                future = self._cache[key] = Future()
                self.calls += 1
        if owner:
            try:
                future.set_result(self._llm.chat(messages, **kwargs))
            except BaseException as error:
                with self._lock:
                    del self._cache[key]
                future.set_exception(error)
        return future.result()


def _run_together(roles: Roles, thunks: Sequence[Callable[[], T]]) -> List[T]:
    """Run LLM-only thunks in threads when the roles allow it, else one by one, in order."""
    if len(thunks) <= 1 or not roles.parallel_safe:
        return [thunk() for thunk in thunks]
    with ThreadPoolExecutor(max_workers=len(thunks)) as pool:
        return [future.result() for future in [pool.submit(thunk) for thunk in thunks]]


@dataclass
class _Node:
    state: BattleState
    opp_state: BattleState
    candidates: List[Action]
    replies: List[Action]


def _step_grid(engine: Engine, node: _Node, turns_left: int) -> Tuple[List[List[Optional[float]]], List[Tuple[int, int, Position]]]:
    """Step every candidate against every reply. Finished battles get their value now; the rest come
    back as (row, column, position) leaves to score."""
    values: List[List[Optional[float]]] = [[None] * len(node.replies) for _ in node.candidates]
    leaves: List[Tuple[int, int, Position]] = []
    for i, ours in enumerate(node.candidates):
        for j, theirs in enumerate(node.replies):
            result = engine.step(node.state, node.opp_state, ours, theirs)
            if result.winner:
                values[i][j] = _terminal_value(result.winner, turns_left)
            else:
                leaves.append((i, j, (result.state1, result.state2)))
    return values, leaves


def _row_min(row: Sequence[Optional[float]]) -> float:
    return min((v for v in row if v is not None), default=float("inf"))


def _deeper_value(node_values: Sequence[Sequence[Optional[float]]], ply_1: float) -> float:
    """A second-ply node's value: max over our actions of min over their replies. A node with no
    actions or no replies keeps its ply-1 score, since an empty min is inf and would read as a sure win."""
    rows = [row for row in node_values if any(v is not None for v in row)]
    return max(_row_min(row) for row in rows) if rows else ply_1


def minimax_deep(state: BattleState, roles: Roles, engine: Engine) -> Action:
    """Depth-2 minimax, pruned. See the module docstring. On a tie the action proposed first wins."""
    opp = opponent_view(state, engine)
    candidates, replies = _run_together(roles, [lambda: roles.propose(state), lambda: roles.predict(opp)])
    if not replies:  # nothing to search against; an empty min would make every action a sure win
        return candidates[0]

    # Ply 1: every pair, all leaves scored in one batch.
    root = _Node(state, opp, candidates, replies)
    values, leaves = _step_grid(engine, root, 2)
    for (i, j, _), value in zip(leaves, roles.evaluate_all([position for _, _, position in leaves])):
        values[i][j] = value
    shallow = [_row_min(row) for row in values]
    best = max(range(len(candidates)), key=lambda i: shallow[i])
    if shallow[best] >= FORCED_WIN:
        return candidates[best]

    # Ply 2: the best candidates, against their most dangerous replies.
    kept = sorted(range(len(candidates)), key=lambda i: -shallow[i])[:ROOT_KEEP]
    targets: List[Tuple[int, int, Position]] = []
    leaf_at = {(i, j): position for i, j, position in leaves}
    for i in kept:
        worst = sorted((j for j in range(len(replies)) if (i, j) in leaf_at), key=lambda j: values[i][j])
        targets += [(i, j, leaf_at[(i, j)]) for j in worst[:REPLY_KEEP]]

    def expand(position: Position) -> Tuple[List[Action], List[Action]]:
        s1, s2 = position
        return roles.propose(s1), roles.predict(s2)

    answers = _run_together(roles, [lambda p=position: expand(p) for _, _, position in targets])
    nodes = [_Node(s1, s2, ours[:NODE_CANDIDATES], theirs[:NODE_REPLIES])
             for (_, _, (s1, s2)), (ours, theirs) in zip(targets, answers)]
    grids = [_step_grid(engine, node, 1) for node in nodes]
    all_leaves = [(n, i, j, position) for n, (_, node_leaves) in enumerate(grids) for i, j, position in node_leaves]
    for (n, i, j, _), value in zip(all_leaves, roles.evaluate_all([position for *_, position in all_leaves])):
        grids[n][0][i][j] = value
    for (i, j, _), (node_values, _) in zip(targets, grids):
        values[i][j] = _deeper_value(node_values, values[i][j])

    return candidates[max(kept, key=lambda i: _row_min(values[i]))]
