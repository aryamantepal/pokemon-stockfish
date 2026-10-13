"""Daily Red odds simulator and Wordle-style share card generator."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass
from typing import List, Optional

from agents.v0_heuristic.agent import HeuristicBot
from arena.sim import BattleSimulator
from pkmn_engine.agent import BaseAgent
from pkmn_engine.daily import auto_draft, generate_daily_draft_pool, get_boss_team


@dataclass
class DailyOddsReport:
    date_str: str
    matches: int
    wins: int
    win_rate: float
    difficulty: str
    avg_turns: float


def get_difficulty_label(win_rate: float) -> str:
    """Categorizes daily odds into player-facing difficulty tiers."""
    if win_rate >= 75.0:
        return "Easy"
    elif win_rate >= 50.0:
        return "Moderate"
    elif win_rate >= 25.0:
        return "Challenging"
    elif win_rate >= 10.0:
        return "Hard"
    else:
        return "Brutal"


def calculate_daily_odds(
    date_str: str,
    matches: int = 50,
    agent: Optional[BaseAgent] = None,
) -> DailyOddsReport:
    """Simulates matches between the Stockfish baseline and Red's boss team for a daily seed."""
    bot = agent if agent is not None else HeuristicBot(name="Stockfish-Draft")
    boss_bot = HeuristicBot(name="Champion-Red")

    drafted_team = auto_draft(generate_daily_draft_pool(date_str))
    boss_team = get_boss_team("red")

    # Seed from the date so a given day's odds are stable across runs
    seed = int(hashlib.sha256(date_str.strip().encode("utf-8")).hexdigest()[:8], 16)
    sim = BattleSimulator(max_turns=100, seed=seed)
    wins = 0
    total_turns = 0

    for i in range(matches):
        res = sim.run_battle(
            agent1=bot,
            agent2=boss_bot,
            team1=copy.deepcopy(drafted_team),
            team2=copy.deepcopy(boss_team),
            battle_id=f"daily-{date_str}-{i+1}",
        )
        if res.winner == bot.name:
            wins += 1
        total_turns += res.turns

    win_rate = (wins / max(1, matches)) * 100.0
    difficulty = get_difficulty_label(win_rate)
    avg_turns = total_turns / max(1, matches)

    return DailyOddsReport(
        date_str=date_str,
        matches=matches,
        wins=wins,
        win_rate=win_rate,
        difficulty=difficulty,
        avg_turns=avg_turns,
    )


def generate_share_card(
    day_number: int,
    won: bool,
    turns: int,
    casualties: int,
    difficulty: str,
    odds_pct: float,
    url: str = "https://pokemon-stockfish.app",
) -> str:
    """Generates a spoiler-free Wordle-style emoji recap card for players to share."""
    outcome_icon = "🏆 Victory" if won else "💀 Defeat"
    team_size = 6
    survivors = max(0, team_size - casualties)

    # Emoji grid: Green for survivors, Red/Black for fainted
    emojis = ("🟩 " * survivors) + ("🟥 " * casualties)
    emojis = emojis.strip()

    card = (
        f"Daily Red #{day_number} — {difficulty} ({odds_pct:.0f}% odds)\n"
        f"{outcome_icon} in {turns} turns | {casualties} casualties\n"
        f"{emojis}\n"
        f"{url}"
    )
    return card
