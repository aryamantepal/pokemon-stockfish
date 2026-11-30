"""Rank challengers by win rate against one served bot.

``arena.serve --results`` appends one JSON object per finished battle, from the
bot's point of view (``outcome`` ``"won"`` / ``"lost"`` / ``"tied"``). The Arena
front page has a board for each hosted bot. It fetches every copy of that bot
(``/results/Mewtwo.jsonl``, ``/results/Mewtwo2.jsonl``, ...), joins them and applies
the same rules as ``standings``. Nothing is rewritten. Blank lines, broken JSON and
rows this module does not understand are skipped, so a file already on disk still
loads.

A game is a finished battle with a winner. Ties have no winner, so they count toward neither
the win rate nor the minimum. Neither does a battle that an LLM agent played on its fallback
bot (``"fallback": true``, ``arena.llm``). The challenger won when the bot's ``outcome`` is
``"lost"``.

Challengers are split by ``league``, the league a result line carries when the challenger had an
account (``arena.accounts``): ``human``, ``cpu`` or ``llm``, as declared at registration. A line
without one, or with anything else, is ``unverified``: anyone can play under a free name, so those
names are ranked apart and labelled. A name that registers midway has two rows, its earlier games
under ``unverified`` and the later ones under its league. Within a table the order is win rate,
then games played, then name.

Challengers below the cutoff are not ranked, but they are not hidden.
``provisional`` lists them, most games first, then by name, so a newcomer shows
up from their first game and sees how many more they need.

``beat`` is everyone with at least one win over the bot, ranked or not: the board of who beat it,
in the order of their first win.

``MIN_GAMES`` is the only cutoff. The front page copies it (``var MIN_GAMES``
in ``deploy/site/index.html``) and the tests keep the two equal.

Copies of one bot (``Mewtwo.jsonl``, ``Mewtwo2.jsonl``, ...) are one board.
``load_copy_results`` joins those files the way the front page does, and then
``standings`` ranks the combined lines.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

from arena.accounts import LEAGUES
from arena.bots import to_id

# Finished games (a win or a loss) before a challenger is ranked.
MIN_GAMES = 20


UNVERIFIED = "unverified"
# The tables of a board, in the order the front page shows them
TABLES = (*LEAGUES, UNVERIFIED)


@dataclass(frozen=True)
class Standing:
    name: str
    wins: int
    games: int
    league: str = UNVERIFIED
    first_win: str = ""  # time of the first win, as written in the result line

    @property
    def win_rate(self) -> float:
        return self.wins / self.games


@dataclass(frozen=True)
class Leaderboard:
    ranked: Mapping[str, tuple[Standing, ...]]  # TABLES -> challengers with MIN_GAMES, best first
    battles: int
    boss_wins: int
    provisional: tuple[Standing, ...] = ()
    beat: tuple[Standing, ...] = ()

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
    parts: list[str] = []
    for path in paths:
        file = Path(path)
        parts.append(file.read_text(encoding="utf-8") if file.is_file() else "")
    return parse_results("\n".join(parts))


def standings(records: Iterable[Mapping[str, Any]], min_games: int = MIN_GAMES) -> Leaderboard:
    """Rank challengers in ``records``, which are one bot's result lines.

    Pass several files' records, concatenated, to merge them onto one board.
    ``min_games`` below 1 is rejected: a rate needs a finished game, and the
    cutoff is ``MIN_GAMES``.
    """
    if min_games < 1:
        raise ValueError(f"min_games must be at least 1, not {min_games}")

    players: dict[tuple[str, str], dict[str, Any]] = {}
    battles = 0
    boss_wins = 0
    for record in records:
        if not isinstance(record, Mapping):
            continue
        opponent = record.get("opponent")
        outcome = record.get("outcome")
        if not isinstance(opponent, str) or outcome not in ("won", "lost") or record.get("fallback"):
            continue
        ident = to_id(opponent)
        if not ident:
            continue
        league = record.get("league")
        if league not in LEAGUES:
            league = UNVERIFIED
        battles += 1
        row = players.get((ident, league))
        if row is None:
            row = players[(ident, league)] = {"name": opponent, "league": league, "wins": 0, "games": 0, "first_win": ""}
        row["games"] += 1
        if outcome == "lost":
            row["wins"] += 1
            when = record.get("time")
            when = when if isinstance(when, str) else ""
            if not row["first_win"] or (when and when < row["first_win"]):
                row["first_win"] = when
        else:
            boss_wins += 1

    everyone = [
        Standing(name=row["name"], wins=row["wins"], games=row["games"], league=row["league"], first_win=row["first_win"])
        for row in players.values()
    ]
    ranked = [standing for standing in everyone if standing.games >= min_games]
    provisional = [standing for standing in everyone if standing.games < min_games]

    def order(standing: Standing) -> tuple[Any, ...]:
        rate = Fraction(standing.wins, standing.games)
        return (-rate, -standing.games, standing.name.casefold())

    def first_win_order(standing: Standing) -> tuple[Any, ...]:
        # A win with no readable time goes last
        return (standing.first_win == "", standing.first_win, standing.name.casefold())

    ranked.sort(key=order)
    provisional.sort(key=lambda standing: (-standing.games, standing.name.casefold()))
    beat = sorted((standing for standing in everyone if standing.wins), key=first_win_order)
    return Leaderboard(
        ranked={table: tuple(s for s in ranked if s.league == table) for table in TABLES},
        battles=battles,
        boss_wins=boss_wins,
        provisional=tuple(provisional),
        beat=tuple(beat),
    )


def standings_from_text(text: str, min_games: int = MIN_GAMES) -> Leaderboard:
    """``standings`` over a JSONL document, including one with junk lines."""
    return standings(parse_results(text), min_games=min_games)
