"""Arceus whose leaf score also asks how our surviving team matches up against the opponent's unseen Pokémon (#140).

``SearchBot``'s evaluation only counts the opponent Pokémon the search can play, so a Pokémon it has not shown yet moves
every leaf of a decision by the same amount and never changes the move. This agent adds one term that differs between
leaves. Before the search it draws ``CANDIDATES`` Pokémon the opponent might still be hiding, from Showdown's Gen 9
Random Battle table (``species_table.json``, built by ``scripts/build_unseen_table.js``) minus every species the
opponent has shown. For each of our Pokémon it works out, against each candidate at full health, how many hits each
needs to KO the other (best move by ``damage_calc``) and who is faster. At a leaf each of our Pokémon is re-scored
against the candidates with the HP and paralysis it has there, and each candidate is credited with our best answer
among those still standing:

    term = unseen * mean over candidates of (best matchup over our live Pokémon, in -1..1)

``unseen`` is how many opponent Pokémon have not been shown, so the term fades as the opponent's team is revealed.
A leaf that faints or cripples our answer to the likely threats scores lower. The score is the usual one plus
``COEFFICIENT * term``. The search, its settings and its clock are Arceus's.
"""

from __future__ import annotations

import json
import math
import random
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

from agents.arceus.agent import Arceus
from agents.pokechamp.search import Budget, Engine, heuristic_roles, minimax
from pkmn_engine.action import Action
from pkmn_engine.damage_calc import calculate_damage
from pkmn_engine.state import BattleState, MoveInfo, PokemonState, estimate_stat

TABLE_PATH = Path(__file__).with_name("species_table.json")
# One weight, chosen offline before any 500-battle run (results/leaf-unseen-matchup/README.md).
COEFFICIENT = 0.3
# How many unseen Pokémon (species, then a role of it) each decision draws.
CANDIDATES = 40
# Moves a candidate attacks with: the strongest of its role's attacks by power, STAB and accuracy.
CANDIDATE_ATTACKS = 3
NEVER = 99.0  # hits to KO when the move can't do it
TIE = 0.25  # a race to KO in the same number of hits goes to the faster Pokémon, by this much
STATS = ("hp", "atk", "def", "spa", "spd", "spe")

_pool: Optional[List[Tuple[str, str, PokemonState]]] = None


def candidate_pool() -> List[Tuple[str, str, PokemonState]]:
    """(base species, species id, one role's Pokémon at full health) for every role of every species in the table."""
    global _pool
    if _pool is None:
        table = json.loads(TABLE_PATH.read_text(encoding="utf-8"))["species"]
        pool = []
        for species, entry in table.items():
            level = entry["level"]
            stats = {s: estimate_stat(entry["stats"][s], level, s) for s in STATS}
            for role in entry["roles"]:
                moves = _strongest(role, tuple(entry["types"]))
                if not moves:
                    continue
                mon = PokemonState(species=species, types=tuple(entry["types"]), current_hp=stats["hp"],
                                   max_hp=stats["hp"], stats=stats, moves=moves, level=level)
                pool.append((entry["base"], species, mon))
        _pool = pool
    return _pool


def _strongest(attacks: List[List[Any]], types: Tuple[str, ...]) -> List[MoveInfo]:
    def power(a: List[Any]) -> float:
        return float(a[1] * a[2] * (1.5 if a[0] in types else 1.0))

    best = sorted(attacks, key=power, reverse=True)[:CANDIDATE_ATTACKS]
    return [MoveInfo(id=f"{t}{bp}", name=f"{t}{bp}", type=t, base_power=bp, accuracy=acc, category=cat, priority=prio)
            for t, bp, acc, cat, prio in best]


def _best_damage(attacker: PokemonState, defender: PokemonState) -> float:
    return max((calculate_damage(attacker, defender, m) * m.accuracy for m in attacker.moves), default=0.0)


def _id(species: str) -> str:
    return "".join(c for c in species.lower() if c.isalnum())


class UnseenMatchup:
    """How our team fares against Pokémon the opponent might be hiding, fixed for one decision."""

    def __init__(self, state: BattleState, candidates: int = CANDIDATES):
        revealed = {_id(m.species) for m in (state.opponent_revealed_team or [])}
        if state.opponent_active is not None:
            revealed.add(_id(state.opponent_active.species))
        size = state.opponent_team_size
        self.unseen = 0 if size is None else max(0, size - len(revealed))
        self.row: Dict[str, int] = {m.species: i for i, m in enumerate(state.team)}
        self.max_hp = np.array([max(1, m.max_hp) for m in state.team], dtype=float)
        self.ready = False
        self.candidates: Set[str] = set()
        if not self.unseen or not state.team:
            return
        rng = random.Random(zlib.crc32(state.battle_id.encode()) + state.turn_number)
        pool = [c for c in candidate_pool() if c[0] not in revealed and c[1] not in revealed]
        species = sorted({c[1] for c in pool})
        chosen = rng.sample(species, min(candidates, len(species)))
        self.candidates = set(chosen)
        roles = {s: [c for c in pool if c[1] == s] for s in chosen}
        mons = [rng.choice(roles[s])[2] for s in chosen]
        n, k = len(state.team), len(mons)
        kill, taken, fast, fast_par = (np.full((n, k), NEVER) for _ in range(4))
        for i, mine in enumerate(state.team):
            for j, theirs in enumerate(mons):
                ours = _best_damage(mine, theirs)
                kill[i, j] = math.ceil(theirs.max_hp / ours) if ours > 0 else NEVER
                taken[i, j] = _best_damage(theirs, mine) / self.max_hp[i]
                speed = mine.stats.get("spe", 100)
                fast[i, j] = 1.0 if speed > theirs.stats["spe"] else 0.0
                fast_par[i, j] = 1.0 if speed / 2 > theirs.stats["spe"] else 0.0
        self.kill, self.taken, self.fast, self.fast_par = kill, taken, fast, fast_par
        self.ready = True

    def term(self, state: BattleState) -> float:
        """``unseen`` times our team's mean best matchup against the candidates, with the HP and status of ``state``."""
        if not self.ready:
            return 0.0
        best = self.best(state)
        return -float(self.unseen) if best is None else float(self.unseen * best.mean())

    def best(self, state: BattleState) -> Optional[np.ndarray]:
        """For each candidate, the best matchup (-1 to 1) among our Pokémon still standing in ``state``; None if none is."""
        rows, hp, paralysed = [], [], []
        for mon in state.team:
            i = self.row.get(mon.species)
            if i is None or mon.is_fainted:
                continue
            rows.append(i)
            hp.append(mon.hp_fraction)
            paralysed.append(mon.status == "par")
        if not rows:
            return None
        rows_a = np.array(rows)
        fraction = np.array(hp)[:, None]
        taken = self.taken[rows_a]
        kill = self.kill[rows_a]
        hits_in = np.where(taken > 0, np.ceil(fraction / np.maximum(taken, 1e-9)), NEVER)
        speed = np.where(np.array(paralysed)[:, None], self.fast_par[rows_a], self.fast[rows_a])
        margin = np.clip(hits_in - kill, -2.0, 2.0) / 2.0
        tied = hits_in == kill
        score = np.where(tied, np.where(speed > 0, TIE, -TIE), margin)
        score = np.where((hits_in >= NEVER) & (kill >= NEVER), 0.0, score)
        return score.max(axis=0)


class ArceusUnseen(Arceus):
    coefficient = COEFFICIENT

    def __init__(self, name: str = "ArceusUnseen"):
        super().__init__(name=name)

    def _search(self, state: BattleState, engine: Engine, budget: Optional[Budget]) -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        if self.coefficient:
            matchup = UnseenMatchup(state)
            base, weight = roles.evaluate, self.coefficient
            roles.evaluate = lambda mine, theirs: base(mine, theirs) + weight * matchup.term(mine)
        return minimax(state, self.depth, roles, engine, reduce=self.reduce,
                       samples=self.samples, top_k=self.top_k, samples2=self.samples2,
                       top_k_replies=self.top_k_replies)
