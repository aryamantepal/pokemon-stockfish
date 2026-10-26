"""Rank challengers by win rate against one served bot.

``arena.serve --results`` appends one JSON object per finished battle, from the
bot's point of view (``outcome`` ``"won"`` / ``"lost"`` / ``"tied"``). The Arena
front page has a board for each hosted bot. It fetches every copy of that bot
(``/results/Mewtwo.jsonl``, ``/results/Mewtwo2.jsonl``, ...) and joins them before
applying the same rules as ``standings``. Nothing is rewritten: blank lines, broken JSON, and
rows this module does not understand are skipped, so a file already on disk
still loads.

A game is a finished battle with a winner. Ties are not games — they have no
winner, so they count toward neither the win rate nor the minimum. The
challenger won when the bot's ``outcome`` is ``"lost"``. Agents and everyone
else are separate boards. An agent is a name whose letters and digits end in
``bot`` or ``agent``, or a hosted Arena bot (``Magikarp``, and ``Magikarp2``
for a numbered copy). The hosted names are Pokémon, so the suffix alone would
file them under people. Within a board the order is win rate, then games
played, then name.

Challengers below the cutoff are not ranked but are not hidden: ``provisional``
lists them, most games first, then by name, so a newcomer shows up from their
first game and sees how many more they need.

``MIN_GAMES`` is the only cutoff. The front page copies it (``var MIN_GAMES``
in ``deploy/site/index.html``); the tests keep the two equal.

Copies of one bot (``Mewtwo.jsonl``, ``Mewtwo2.jsonl``, ...) are one
board. ``load_copy_results`` joins those files the way the front page joins
them, and then ``standings`` ranks the combined lines.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from arena.bots import is_hosted_username, to_id

# Finished games (a win or a loss) before a challenger is ranked.
MIN_GAMES = 20


def challenger_id(name: str) -> str:
    """Lowercase letters and digits, matching the front page's ``toId``."""
    return to_id(name)


def is_agent(name: str) -> bool:
    """True for the agents board.

    A name whose id ends in ``bot`` or ``agent`` (``AshBot``, ``RookAgent``),
    or a hosted bot and its numbered copies (``Magikarp``, ``Magikarp2``).
    ``Botany`` and ``Red`` are people. Numbered copies of someone else's bot
    (``AshBot2``) are people: the suffix has to be the end of the name.
    """
    ident = challenger_id(name)
    return ident.endswith("bot") or ident.endswith("agent") or is_hosted_username(name)


@dataclass(frozen=True)
class Standing:
    name: str
    wins: int
    games: int

    @property
    def win_rate(self) -> float:
        return self.wins / self.games


@dataclass(frozen=True)
class Leaderboard:
    agents: tuple[Standing, ...]
    people: tuple[Standing, ...]
    battles: int
    boss_wins: int
    provisional: tuple[Standing, ...] = ()

    @property
    def boss_win_rate(self) -> Optional[float]:
        if self.battles == 0:
            return None
        return self.boss_wins / self.battles


def parse_results(text: str) -> list[dict[str, Any]]:
    """JSON objects from a results file. Blank lines and non-JSON lines are skipped."""
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def load_results(path: str | Path) -> list[dict[str, Any]]:
    """Read one results JSONL file. The front page joins every copy first; see ``load_copy_results``."""
    return parse_results(Path(path).read_text(encoding="utf-8"))


def load_copy_results(paths: Iterable[str | Path]) -> list[dict[str, Any]]:
    """Read every copy of a bot as one board.

    ``paths`` is ``Mewtwo.jsonl``, ``Mewtwo2.jsonl``, and so on, in that
    order. A path that is not a file contributes an empty string, the same as a
    front-page fetch that 404s. The texts are joined with newlines
    (``parts.join('\\n')`` in ``deploy/site/index.html``) before parsing, and
    that joined text is what ``rankResults`` ranks.
    """
    from arena.bots import merge_result_logs

    parts: list[str] = []
    for path in paths:
        file = Path(path)
        parts.append(file.read_text(encoding="utf-8") if file.is_file() else "")
    return parse_results(merge_result_logs(parts))


def standings(records: Iterable[Mapping[str, Any]], min_games: int = MIN_GAMES) -> Leaderboard:
    """Rank challengers in ``records``, which are one bot's result lines.

    Pass several files' records, concatenated, to merge them onto one board.
    ``min_games`` below 1 is rejected: a rate needs a finished game, and the
    cutoff is ``MIN_GAMES``.
    """
    if min_games < 1:
        raise ValueError(f"min_games must be at least 1, not {min_games}")

    players: dict[str, dict[str, Any]] = {}
    battles = 0
    boss_wins = 0
    for record in records:
        if not isinstance(record, Mapping):
            continue
        opponent = record.get("opponent")
        outcome = record.get("outcome")
        if not isinstance(opponent, str) or outcome not in ("won", "lost"):
            continue
        ident = challenger_id(opponent)
        if not ident:
            continue
        battles += 1
        row = players.get(ident)
        if row is None:
            row = players[ident] = {"name": opponent, "wins": 0, "games": 0}
        row["games"] += 1
        if outcome == "lost":
            row["wins"] += 1
        else:
            boss_wins += 1

    everyone = [Standing(name=row["name"], wins=row["wins"], games=row["games"]) for row in players.values()]
    ranked = [standing for standing in everyone if standing.games >= min_games]
    provisional = [standing for standing in everyone if standing.games < min_games]

    def order(standing: Standing) -> tuple:
        rate = Fraction(standing.wins, standing.games)
        return (-rate, -standing.games, standing.name.casefold())

    ranked.sort(key=order)
    provisional.sort(key=lambda standing: (-standing.games, standing.name.casefold()))
    agents = tuple(standing for standing in ranked if is_agent(standing.name))
    people = tuple(standing for standing in ranked if not is_agent(standing.name))
    return Leaderboard(
        agents=agents, people=people, battles=battles, boss_wins=boss_wins, provisional=tuple(provisional))


def standings_from_text(text: str, min_games: int = MIN_GAMES) -> Leaderboard:
    """``standings`` over a JSONL document, including one with junk lines."""
    return standings(parse_results(text), min_games=min_games)
