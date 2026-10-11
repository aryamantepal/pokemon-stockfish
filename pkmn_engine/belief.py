"""Bayesian belief tracking for hidden opponent information (moves, items, abilities)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set


COMMON_OU_ITEMS = [
    "leftovers",
    "heavy-duty boots",
    "choice scarf",
    "choice band",
    "choice specs",
    "life orb",
    "focus sash",
]


@dataclass
class PokemonBelief:
    species: str
    revealed_moves: Set[str] = field(default_factory=set)
    item_probabilities: Dict[str, float] = field(
        default_factory=lambda: {item: 1.0 / len(COMMON_OU_ITEMS) for item in COMMON_OU_ITEMS}
    )
    revealed_item: Optional[str] = None
    revealed_ability: Optional[str] = None
    is_choice_locked: bool = False

    def eliminate_item(self, item_name: str) -> None:
        """Eliminate an item and normalize remaining probabilities."""
        target = item_name.strip().lower()
        if target in self.item_probabilities:
            del self.item_probabilities[target]
            total = sum(self.item_probabilities.values())
            if total > 0:
                for k in self.item_probabilities:
                    self.item_probabilities[k] /= total

    def confirm_item(self, item_name: str) -> None:
        """Confirm a specific held item."""
        target = item_name.strip().lower()
        self.revealed_item = target
        self.item_probabilities = {target: 1.0}

    @property
    def most_likely_item(self) -> Optional[str]:
        if self.revealed_item:
            return self.revealed_item
        if not self.item_probabilities:
            return None
        return max(self.item_probabilities, key=self.item_probabilities.get)


class BeliefState:
    """Tracks probability distributions over opponent hidden state as specified in AGENTS.md."""

    def __init__(self) -> None:
        self.pokemon_beliefs: Dict[str, PokemonBelief] = {}

    def get_belief(self, species: str) -> PokemonBelief:
        key = species.strip().lower()
        if key not in self.pokemon_beliefs:
            self.pokemon_beliefs[key] = PokemonBelief(species=species)
        return self.pokemon_beliefs[key]

    def update_move_revealed(self, species: str, move_id: str) -> None:
        belief = self.get_belief(species)
        belief.revealed_moves.add(move_id.strip().lower())

    def update_hazard_damage(self, species: str, took_damage: bool) -> None:
        """Update beliefs based on hazard damage.

        Taking damage from Stealth Rock/Spikes infers item != Heavy-Duty Boots.
        Taking 0 damage on entry infers Heavy-Duty Boots (or Magic Guard).
        """
        belief = self.get_belief(species)
        if took_damage:
            belief.eliminate_item("heavy-duty boots")
        else:
            belief.confirm_item("heavy-duty boots")

    def update_speed_observation(self, species: str, outsped_speed: float, base_speed: int) -> None:
        """Infer potential Choice Scarf when outspeeding a threat faster than max natural speed."""
        belief = self.get_belief(species)
        # Approximate max neutral speed at level 100: (base * 2 + 36) * 1.1
        max_natural_speed = (base_speed * 2 + 36) * 1.1
        if outsped_speed > max_natural_speed:
            belief.item_probabilities["choice scarf"] = 0.8
            # Rebalance
            remaining = 0.2 / max(1, len(belief.item_probabilities) - 1)
            for k in belief.item_probabilities:
                if k != "choice scarf":
                    belief.item_probabilities[k] = remaining
