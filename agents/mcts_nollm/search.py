"""Monte Carlo tree search for one Pokémon decision, with no LLM.

Arceus (``agents.arceus``) is a depth-2 minimax that sweeps a fixed set of (our action, their reply) pairs. This search
spends a time budget on the pairs that matter instead. It uses the same three roles ``agents.pokechamp.search.heuristic_roles``
gives that minimax (every legal action of ours, every reply of theirs, ``SearchBot.evaluate_state`` for a leaf) and the same
engine, so any difference in strength is the search.

* Every node is simultaneous-move. Each side picks its own action by UCB over its own statistics ("decoupled" UCT): we
  maximise our mean value, the opponent maximises the negative of it. The tree never asks "what is the opponent's best reply
  to this action", so it needs no min over replies.
* Chance (damage rolls, crits, misses, secondary effects) comes from the engine, which draws fresh randomness each step.
  A joint action's outcomes are its children, and double progressive widening limits them: after ``n`` visits to the edge it
  holds at most ``ceil(K * n ** ALPHA)`` distinct children. Below the limit a visit steps the engine and adds a child. At
  the limit it revisits the least visited child. By default the hidden set of the opponent's Pokémon is drawn once per
  decision (``opponent_view``), exactly as Arceus does. See "Resampling" below for the other setting.
* A new child is scored when it is created: ``SearchBot.evaluate_state`` minus its value at the root, squashed into (-1, 1),
  or +1 / -1 / 0 for a finished battle. The root's value comes off because the evaluation counts only the opponent's revealed
  Pokémon, so early in a battle it sits near +10 for every position and a plain squash would flatten every difference. The next visit to it expands it into a node. A node ``DEPTH`` turns below the root is a leaf and keeps
  its score. A forced switch is not a turn (the engine plays it as a switch-in only), so it costs no depth.
* The loop runs until the time budget is spent. The move is the most visited root action.

Resampling (``MCTS_RESAMPLE=iteration``): each iteration draws a fresh hidden set with the same ``opponent_view`` and the
root plays against that draw. The draw is part of the chance at the root. Two opponent replies can differ between draws (an
unrevealed move exists only in the draws that hold it), so the root keys its opponent replies by action and counts how often
each was available (the root's "availability", as in single-observer ISMCTS). An iteration picks among the replies legal in
its draw, and UCB uses ``ln(availability)`` where it used ``ln(visits)``. A reply seen for the first time is appended to the
root. A new outcome of an edge is stepped from the iteration's draw and carries it below, so the nodes under the root are
determinised by the draw that made their outcome, and an edge at its DPW limit revisits an old outcome and ignores the draw.
Below the root the tree is as before. A root where a side must switch, and an engine with no ``sample_sets`` (the fast sim,
whose filler moves are fixed), keep one draw.

Randomness: tie breaks and child picks use ``random.Random(seed)``, and the engine's own generator is reseeded from the same
seed, so one position, one seed and one iteration count give one decision.
"""

from __future__ import annotations

import math
import os
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from agents.pokechamp.search import Engine, heuristic_roles, opponent_view
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

BUDGET_MS = 8000.0  # sized for Arceus's 10 s clock; 400 fits the CPU League's 500 ms
DEPTH = 2  # turns below the root
DPW_K = 1.0
DPW_ALPHA = 0.5
UCB_C = 0.5  # values are in (-1, 1), but within one decision most of them sit in a band a few tenths wide
SCORE_SCALE = 2.0  # evaluate_state is in "Pokémon" (a healthy one is worth 2): tanh((score - root score) / SCORE_SCALE)
MAX_FORCED_PLIES = 3  # forced switches below the root cost no depth, but this many cap a loop that makes no progress
SEED = 0
RESAMPLE_MODES = ("decision", "iteration")


@dataclass(frozen=True)
class Settings:
    budget_ms: float = BUDGET_MS
    depth: int = DEPTH
    k: float = DPW_K
    alpha: float = DPW_ALPHA
    c: float = UCB_C
    scale: float = SCORE_SCALE
    resample: str = "decision"  # "decision": one hidden-set draw per decision; "iteration": a fresh draw each iteration

    def __post_init__(self) -> None:
        if self.resample not in RESAMPLE_MODES:
            raise ValueError(f"resample must be one of {RESAMPLE_MODES}, not {self.resample!r}")

    @classmethod
    def from_env(cls) -> "Settings":
        """``MCTS_BUDGET_MS``, ``MCTS_DEPTH``, ``MCTS_K``, ``MCTS_ALPHA``, ``MCTS_C``, ``MCTS_SCALE`` and ``MCTS_RESAMPLE``; unset or empty keeps the default."""
        def read(name: str, default, cast):
            return cast(os.environ.get(name, "").strip() or default)

        return cls(read("MCTS_BUDGET_MS", BUDGET_MS, float), read("MCTS_DEPTH", DEPTH, int), read("MCTS_K", DPW_K, float),
                   read("MCTS_ALPHA", DPW_ALPHA, float), read("MCTS_C", UCB_C, float), read("MCTS_SCALE", SCORE_SCALE, float),
                   read("MCTS_RESAMPLE", "decision", str).lower())


def squash(score: float, scale: float = SCORE_SCALE) -> float:
    return math.tanh(score / scale)


def terminal_value(winner: str) -> float:
    return {"p1": 1.0, "p2": -1.0}.get(winner, 0.0)


@dataclass
class Child:
    """One sampled outcome of a joint action. ``value`` is its score from our side; ``node`` appears on its second visit."""

    state1: BattleState
    state2: BattleState
    value: float
    terminal: bool
    turns_left: int
    plies: int
    visits: int = 0
    node: Optional["Node"] = None


@dataclass
class Edge:
    visits: int = 0
    children: List[Child] = field(default_factory=list)


class Node:
    """A position where both sides pick at once. Per-action statistics are kept by each side for itself."""

    def __init__(self, state: BattleState, opp_state: BattleState, ours: List[Action], theirs: List[Action], turns_left: int, plies: int):
        self.state, self.opp_state = state, opp_state
        self.ours, self.theirs = ours, theirs
        self.turns_left, self.plies = turns_left, plies
        self.visits = 0
        self.our_n, self.our_sum = [0] * len(ours), [0.0] * len(ours)  # sums are from the side's own point of view
        self.their_n, self.their_sum = [0] * len(theirs), [0.0] * len(theirs)
        self.their_avail = [0] * len(theirs)  # iterations in which each reply was legal (only kept when the root resamples)
        self.their_index = {a: k for k, a in enumerate(theirs)}
        self.edges: Dict[Tuple[int, int], Edge] = {}

    def mean_ours(self, i: int) -> float:
        return self.our_sum[i] / self.our_n[i] if self.our_n[i] else 0.0


def _forced(state: BattleState) -> bool:
    return bool(state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted)


class MCTS:
    """One decision's search tree. ``run`` grows it until the budget ends, ``best_action`` reads the root."""

    def __init__(self, state: BattleState, engine: Engine, settings: Settings = Settings(), *, seed: int = SEED, sweep_value: Optional[float] = None):
        self.engine, self.settings = engine, settings
        self.rng = random.Random(seed)
        if hasattr(engine, "rng"):
            engine.rng = random.Random(seed)
        self.roles = heuristic_roles(engine, sweep_value)
        self.iterations = 0
        self.slowest = 0.0  # the longest iteration so far, in seconds
        self.state = state
        opp_state = opponent_view(state, engine)
        self.resample = (settings.resample == "iteration" and hasattr(engine, "sample_sets")
                         and not _forced(state) and not _forced(opp_state))
        self.base = self.roles.evaluate(state, opp_state)  # what a leaf's score is measured from
        self.root = self._node(state, opp_state, settings.depth, 0)

    def _node(self, state: BattleState, opp_state: BattleState, turns_left: int, plies: int) -> Node:
        ours, theirs = self.roles.propose(state), self.roles.predict(opp_state)
        # The engine plays a forced switch with no turn and ignores the other side's choice: one stand-in for it will do
        if _forced(state) and not _forced(opp_state):
            theirs = theirs[:1]
        elif _forced(opp_state) and not _forced(state):
            ours = ours[:1]
        return Node(state, opp_state, ours, theirs, turns_left, plies)

    def run(self, deadline: float, max_iterations: int = 10**9, clock: Callable[[], float] = time.monotonic) -> None:
        """Iterate until ``deadline``, never starting an iteration that the slowest one so far says would end after it."""
        root = self.root
        if not root.ours or not root.theirs:
            return
        last = clock()
        while self.iterations < max_iterations:
            now = clock()
            if self.iterations:
                self.slowest = max(self.slowest, now - last)
                if now + self.slowest >= deadline:
                    break
            last = now
            self._simulate(root, resample=self.resample)
            self.iterations += 1

    def best_action(self) -> Action:
        """The most visited root action; a tie goes to the higher mean, then to a random one."""
        root = self.root
        key = lambda i: (root.our_n[i], root.mean_ours(i))
        best = max(map(key, range(len(root.ours))))
        return root.ours[self.rng.choice([i for i in range(len(root.ours)) if key(i) == best])]

    # --- one iteration ---

    def _ucb(self, visits: List[int], sums: List[float], total: int, among: Optional[List[int]] = None, avail: Optional[List[int]] = None) -> int:
        """The action with the best mean + C * sqrt(ln N / n); an untried one first. Ties go to a random one.
        ``among`` limits the choice to those indices, and ``avail[k]`` replaces ``total`` as N for action k."""
        log_total = math.log(total + 1)
        scores = {}
        for k in (range(len(visits)) if among is None else among):
            n = visits[k]
            log_n = log_total if avail is None else math.log(avail[k] + 1)
            scores[k] = math.inf if n == 0 else sums[k] / n + self.settings.c * math.sqrt(log_n / n)
        best = max(scores.values())
        return self.rng.choice([k for k, v in scores.items() if v == best])

    def _admit(self, node: Node, opp_state: BattleState) -> List[int]:
        """The indices of ``node.theirs`` that are legal in this draw. A reply seen for the first time is added, and each is counted as available."""
        here = []
        for action in self.roles.predict(opp_state):
            k = node.their_index.get(action)
            if k is None:
                k = node.their_index[action] = len(node.theirs)
                node.theirs.append(action)
                node.their_n.append(0)
                node.their_sum.append(0.0)
                node.their_avail.append(0)
            node.their_avail[k] += 1
            here.append(k)
        return here

    def _simulate(self, node: Node, resample: bool = False) -> float:
        """One pass from ``node`` down to a leaf. Returns the leaf's value from our side and backs it up.
        With ``resample`` (the root only) the opponent's hidden set is drawn afresh and ``node`` plays against that draw."""
        i = self._ucb(node.our_n, node.our_sum, node.visits)
        if resample:
            drawn = opponent_view(self.state, self.engine)
            j = self._ucb(node.their_n, node.their_sum, node.visits, self._admit(node, drawn), node.their_avail)
        else:
            drawn = node.opp_state
            j = self._ucb(node.their_n, node.their_sum, node.visits)
        edge = node.edges.setdefault((i, j), Edge())
        edge.visits += 1
        limit = math.ceil(self.settings.k * edge.visits ** self.settings.alpha)
        if len(edge.children) < limit:
            child = self._expand(node, i, j, drawn)
            edge.children.append(child)
        else:
            child = min(edge.children, key=lambda c: c.visits)
        value = self._descend(child)
        node.visits += 1
        node.our_n[i] += 1
        node.our_sum[i] += value
        node.their_n[j] += 1
        node.their_sum[j] -= value
        return value

    def _expand(self, node: Node, i: int, j: int, opp_state: BattleState) -> Child:
        """Steps the engine on the joint action from ``opp_state`` (the node's own, or this iteration's draw) and scores the position it reaches."""
        result = self.engine.step(node.state, opp_state, node.ours[i], node.theirs[j])
        forced = _forced(node.state) or _forced(opp_state)
        turns_left, plies = node.turns_left - (0 if forced else 1), node.plies + 1
        if result.winner:
            return Child(result.state1, result.state2, terminal_value(result.winner), True, turns_left, plies)
        score = squash(self.roles.evaluate(result.state1, result.state2) - self.base, self.settings.scale)
        return Child(result.state1, result.state2, score, False, turns_left, plies)

    def _descend(self, child: Child) -> float:
        child.visits += 1
        # A new child keeps the score it was created with. From its second visit it is a node, unless it ends the battle or the depth.
        if child.terminal or child.visits == 1 or child.turns_left <= 0 or child.plies >= self.settings.depth + MAX_FORCED_PLIES:
            return child.value
        if child.node is None:
            child.node = self._node(child.state1, child.state2, child.turns_left, child.plies)
            if not child.node.ours or not child.node.theirs:
                return child.value
        return self._simulate(child.node)


def mcts(
    state: BattleState,
    engine: Engine,
    settings: Optional[Settings] = None,
    *,
    seed: int = SEED,
    max_iterations: int = 10**9,
    started: Optional[float] = None,
    clock: Callable[[], float] = time.monotonic,
    sweep_value: Optional[float] = None,
) -> Tuple[Action, MCTS]:
    """Pick our action for ``state``. The clock starts at ``started`` (default now) and the loop stops ``budget_ms`` later."""
    settings = settings or Settings()
    start = clock() if started is None else started
    tree = MCTS(state, engine, settings, seed=seed, sweep_value=sweep_value)
    tree.run(start + settings.budget_ms / 1000.0, max_iterations, clock)
    return tree.best_action(), tree
