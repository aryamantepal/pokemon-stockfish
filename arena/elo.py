"""ELO rating engine and tournament leaderboard tracker for Pokémon Stockfish."""

from __future__ import annotations

from typing import Dict, List, Tuple


def calculate_expected_score(rating_a: float, rating_b: float) -> float:
    """Computes expected score of player A against player B."""
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def calculate_elo_update(
    rating_a: float,
    rating_b: float,
    score_a: float,
    k_factor: float = 32.0,
) -> Tuple[float, float]:
    """Calculates updated ratings for both players after a match.

    score_a should be 1.0 for win, 0.5 for draw, and 0.0 for loss.
    """
    expected_a = calculate_expected_score(rating_a, rating_b)
    expected_b = 1.0 - expected_a

    new_rating_a = rating_a + k_factor * (score_a - expected_a)
    score_b = 1.0 - score_a
    new_rating_b = rating_b + k_factor * (score_b - expected_b)

    return round(new_rating_a, 1), round(new_rating_b, 1)


class EloRatingTracker:
    """Maintains agent ELO ratings and generates leaderboard standings."""

    def __init__(self, default_rating: float = 1500.0, k_factor: float = 32.0):
        self.default_rating = default_rating
        self.k_factor = k_factor
        self.ratings: Dict[str, float] = {}
        self.matches_played: Dict[str, int] = {}

    def get_rating(self, player_name: str) -> float:
        """Returns the current rating of the player or default rating if unranked."""
        return self.ratings.get(player_name, self.default_rating)

    def record_match(
        self,
        player_a: str,
        player_b: str,
        score_a: float,
    ) -> Tuple[float, float]:
        """Record the outcome of a match and update ratings.

        score_a: 1.0 = Player A win, 0.5 = Draw, 0.0 = Player B win.
        """
        r_a = self.get_rating(player_a)
        r_b = self.get_rating(player_b)

        new_a, new_b = calculate_elo_update(r_a, r_b, score_a, k_factor=self.k_factor)

        self.ratings[player_a] = new_a
        self.ratings[player_b] = new_b
        self.matches_played[player_a] = self.matches_played.get(player_a, 0) + 1
        self.matches_played[player_b] = self.matches_played.get(player_b, 0) + 1

        return new_a, new_b

    def get_leaderboard(self) -> List[Tuple[str, float, int]]:
        """Returns list of (player_name, rating, matches_played) sorted by rating descending."""
        standings = [
            (name, rating, self.matches_played.get(name, 0))
            for name, rating in self.ratings.items()
        ]
        standings.sort(key=lambda x: x[1], reverse=True)
        return standings
