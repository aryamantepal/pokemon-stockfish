"""Predicts the hidden part of an opponent's random-battle set from what the battle has shown (#228).

``SetPredictor`` keeps, for each opponent Pokémon, the evidence seen so far this battle: its moves, item, ability, Tera
type, and whether it led. The prior is a table of whole sets per species with how often Showdown's generator gives each
(``data/randbats_set_prior_gen9.json.gz``, from ``scripts/build_set_prior.js``). The belief is every set of the species
that agrees with the evidence, weighted by those counts, which is Bayes' rule when the evidence is exact.

Against ``ShowdownSimEngine.sample_sets``, which draws one random set that fits the current view:

- it returns the likeliest set (``top``) and the odds (``belief``), not a random draw;
- it remembers an item after it is knocked off or used up, and an ability or Tera type after it changes;
- its counts come from whole teams, so they follow the generator's team rules, and the lead has its own counts.

When no set agrees (Trick, Skill Swap, a move called by another move), it drops the item, then the ability, then the Tera
type, as the sampler does, and last keeps the sets with the most revealed moves. Call ``reset`` for a new battle and
``update`` once per decision.
"""

from __future__ import annotations

import functools
import gzip
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple

from pkmn_engine.state import BattleState, PokemonState

PRIOR_PATH = Path(__file__).with_name("data") / "randbats_set_prior_gen9.json.gz"
OTHER_SLOT_WEIGHT = 1e-3  # a lead's set counted elsewhere in teams (and the reverse): only matters when nothing else fits


@dataclass(frozen=True)
class PriorSet:
    item: str  # "" for none
    ability: str
    tera: str
    moves: FrozenSet[str]
    as_lead: int  # how often the generator gave it to a lead, and to the other five slots
    not_lead: int


@dataclass
class Evidence:
    """What a battle has shown of one opponent Pokémon. Each of item, ability and Tera type is the first one seen."""

    moves: Dict[str, None] = field(default_factory=dict)  # in the order seen
    item: Optional[str] = None
    ability: Optional[str] = None
    tera: Optional[str] = None
    lead: bool = False


Belief = List[Tuple[PriorSet, float]]  # the sets that fit, with probabilities that sum to 1


def to_id(name: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


@functools.lru_cache(maxsize=1)
def load_prior() -> Tuple[Dict[str, List[PriorSet]], Dict[str, str]]:
    """``(sets by species id, forme id -> the species id teams are built with)``."""
    with gzip.open(PRIOR_PATH, "rt", encoding="utf-8") as f:
        data = json.load(f)
    names = data["names"]
    sets = {species: [PriorSet(names[item], names[ability], names[tera], frozenset(names[m] for m in moves), lead, rest)
                      for item, ability, tera, moves, lead, rest in rows]
            for species, rows in data["species"].items()}
    return sets, data["aliases"]


class SetPredictor:
    def __init__(self) -> None:
        self.sets, self.aliases = load_prior()
        self.seen: Dict[str, Evidence] = {}

    def reset(self) -> None:
        self.seen = {}

    def species_key(self, species: str) -> str:
        """The species id the table and the evidence use (a team never holds two formes of one species)."""
        sid = to_id(species)
        return self.aliases.get(sid, sid)

    def update(self, state: BattleState) -> None:
        """Adds what ``state`` shows of the opponent's Pokémon. The first Pokémon revealed is the lead."""
        for i, mon in enumerate(state.opponent_revealed_team):
            self.observe(mon, lead=i == 0)

    def observe(self, mon: PokemonState, lead: bool = False) -> None:
        """Adds what one view of a Pokémon shows. Values a sampler filled in (``*_sampled``, ``sampled``) are no evidence."""
        e = self.seen.setdefault(self.species_key(mon.species), Evidence(lead=lead))
        for move in mon.moves:
            if not move.sampled:
                e.moves.setdefault(to_id(move.id))
        if e.item is None and mon.item and mon.item != "unknown_item" and not mon.item_sampled:
            e.item = to_id(mon.item)
        if e.ability is None and mon.ability and not mon.ability_sampled:
            e.ability = to_id(mon.ability)
        if e.tera is None and mon.tera_type and not mon.tera_sampled:
            e.tera = to_id(mon.tera_type)

    def belief(self, species: str) -> Belief:
        """The sets ``species`` can have given the evidence. Empty for a species the generator doesn't use."""
        key = self.species_key(species)
        table = self.sets.get(key)
        if not table:
            return []
        e = self.seen.get(key, Evidence())
        possible = frozenset().union(*(s.moves for s in table))
        moves = frozenset(e.moves) & possible  # a move no set has (called, copied) says nothing about the set
        item, ability, tera = e.item, e.ability, e.tera
        for dropped in range(4):
            if dropped == 1:
                item = None
            elif dropped == 2:
                ability = None
            elif dropped == 3:
                tera = None
            fits = [s for s in table if moves <= s.moves and (item is None or s.item == item)
                    and (ability is None or s.ability == ability) and (tera is None or s.tera == tera)]
            if fits:
                break
        else:
            most = max(len(moves & s.moves) for s in table)
            fits = [s for s in table if len(moves & s.moves) == most]
        weights = [s.as_lead + OTHER_SLOT_WEIGHT * s.not_lead if e.lead else s.not_lead + OTHER_SLOT_WEIGHT * s.as_lead
                   for s in fits]
        total = sum(weights)
        return [(s, w / total) for s, w in zip(fits, weights)]

    def top(self, species: str) -> Optional[PriorSet]:
        """The single best guess: the set that fits the evidence and whose item, ability, Tera type and moves have the
        highest summed probability, so it gets the most parts right on average. None without a belief."""
        belief = self.belief(species)
        if not belief:
            return None
        odds: Dict[Tuple[str, str], float] = defaultdict(float)
        for s, p in belief:
            for part in _parts(s):
                odds[part] += p
        return max(belief, key=lambda b: (sum(odds[part] for part in _parts(b[0])), b[1]))[0]


def _parts(s: PriorSet) -> List[Tuple[str, str]]:
    return [("item", s.item), ("ability", s.ability), ("tera", s.tera), *(("move", m) for m in sorted(s.moves))]
