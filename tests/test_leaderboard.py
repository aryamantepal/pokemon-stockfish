"""Win-rate leaderboard over the JSONL files arena.serve already writes."""

import json
import subprocess
from pathlib import Path

import pytest

from arena.bots import boss_username, instance_usernames
from arena.leaderboard import (
    MIN_GAMES,
    TABLES,
    UNVERIFIED,
    load_copy_results,
    load_results,
    standings,
    standings_from_text,
)
from arena.serve import result_record

ROOT = Path(__file__).parents[1]
SITE = ROOT / "deploy" / "site" / "index.html"
RANK_BEGIN = "// leaderboard-ranking: begin"
RANK_END = "// leaderboard-ranking: end"


def results(opponent, *, wins=0, losses=0, ties=0, league=None):
    """Games from the served bot's point of view. ``wins`` are the challenger's.
    ``league`` is what the server stamps on the lines of a registered challenger."""
    extra = {"league": league} if league else {}
    rows = (
        [{"opponent": opponent, "outcome": "lost", **extra}] * wins
        + [{"opponent": opponent, "outcome": "won", **extra}] * losses
        + [{"opponent": opponent, "outcome": "tied", **extra}] * ties
    )
    return rows


def names(entries):
    return [entry.name for entry in entries]


def table(board, key=UNVERIFIED):
    return [(s.name, s.wins, s.games) for s in board.ranked[key]]


def test_threshold_is_one_config_value():
    assert MIN_GAMES == 20
    html = SITE.read_text(encoding="utf-8")
    assert f"var MIN_GAMES = {MIN_GAMES};" in html
    phrase = f"{MIN_GAMES} games"
    for relative in ("deploy/site/index.html", "deploy/site/prompt.md", "deploy/README.md"):
        assert phrase in (ROOT / relative).read_text(encoding="utf-8")


def test_page_script_parses(tmp_path):
    html = SITE.read_text(encoding="utf-8")
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    path = tmp_path / "page.js"
    path.write_text(script, encoding="utf-8")
    proc = subprocess.run(["node", "--check", str(path)], capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr.decode()


def test_page_ranks_with_wins_games_and_win_rate():
    html = SITE.read_text(encoding="utf-8")
    assert "t.label + ' VS ' + label" in html
    assert "rankResults(boardRecords(records, selected, clock), MIN_GAMES)" in html
    assert "['wins', 'num'], ['games', 'num'], ['win%', 'num']" in html
    assert "THAT BEAT" not in html
    assert "W-L" not in html
    # Ranked tables take everyone with the minimum, wins or not. Only the beat list asks for a win.
    assert "var ranked = all.filter(function (p) { return p.games >= minGames; });" in html


def test_below_the_minimum_is_left_off_even_with_wins():
    board = standings(results("LuckyBot", wins=MIN_GAMES - 1))
    assert all(rows == () for rows in board.ranked.values())
    assert board.battles == MIN_GAMES - 1
    assert board.boss_wins == 0


def test_zero_wins_still_ranks_once_the_minimum_is_met():
    board = standings(results("Red", losses=MIN_GAMES))
    assert [(s.name, s.wins, s.games, s.win_rate) for s in board.ranked[UNVERIFIED]] == [("Red", 0, MIN_GAMES, 0.0)]
    assert board.boss_wins == MIN_GAMES
    assert board.boss_win_rate == 1.0


def test_ranks_by_win_rate_then_games_then_name():
    rows = (
        results("GammaBot", wins=19, losses=1)          # 95%, 20 games
        + results("AlphaBot", wins=10, losses=10)       # 50%, 20 games
        + results("BetaBot", wins=20, losses=20)        # 50%, 40 games, ahead of AlphaBot
        + results("Zed", wins=8, losses=12)             # 40%
        + results("Ada", wins=8, losses=12)             # 40%, same games, ahead of Zed
        + results("ShortBot", wins=19)                  # 100%, but only 19 games
    )
    board = standings(rows)
    assert table(board) == [
        ("GammaBot", 19, 20), ("BetaBot", 20, 40), ("AlphaBot", 10, 20), ("Ada", 8, 20), ("Zed", 8, 20)]
    ranked = board.ranked[UNVERIFIED]
    assert ranked[0].win_rate == pytest.approx(0.95)
    assert ranked[1].win_rate == ranked[2].win_rate == 0.5


def test_challengers_are_split_by_the_league_they_registered_in():
    rows = (
        results("Cynthia", wins=MIN_GAMES, league="human")
        + results("AshBot", wins=MIN_GAMES, league="cpu")
        + results("RookAgent", wins=MIN_GAMES, league="llm")
        + results("Walker", wins=MIN_GAMES)                         # no account
        + results("Odd", wins=MIN_GAMES, league="admin")            # not a league: unverified
    )
    board = standings(rows)
    assert table(board, "human") == [("Cynthia", MIN_GAMES, MIN_GAMES)]
    assert table(board, "cpu") == [("AshBot", MIN_GAMES, MIN_GAMES)]
    assert table(board, "llm") == [("RookAgent", MIN_GAMES, MIN_GAMES)]
    assert names(board.ranked[UNVERIFIED]) == ["Odd", "Walker"]
    assert list(board.ranked) == list(TABLES)
    # A name that ends in "bot" gets no agent status from its spelling any more: only the account says so
    assert table(standings(results("AshBot", wins=MIN_GAMES)), "cpu") == []


def test_a_name_that_registers_midway_has_a_row_in_each_league():
    rows = results("Ada", wins=5, losses=5) + results("ada", wins=MIN_GAMES, league="human")
    board = standings(rows)
    assert table(board, "human") == [("ada", MIN_GAMES, MIN_GAMES)]
    assert board.ranked[UNVERIFIED] == ()
    assert [(s.name, s.league, s.games) for s in board.provisional] == [("Ada", UNVERIFIED, 10)]
    assert board.battles == 30


def test_beat_lists_everyone_with_a_win_in_the_order_of_their_first_win():
    def game(opponent, outcome, when, league=None):
        row = {"opponent": opponent, "outcome": outcome, "time": when}
        return {**row, "league": league} if league else row

    rows = [
        game("Late", "lost", "2026-11-03T10:00:00+00:00", "human"),
        game("Early", "won", "2026-11-01T10:00:00+00:00", "cpu"),
        game("Early", "lost", "2026-11-02T10:00:00+00:00", "cpu"),
        game("Early", "lost", "2026-11-01T12:00:00+00:00", "cpu"),    # the first win, written out of order
        game("Nobody", "won", "2026-11-01T10:00:00+00:00"),            # never won
        game("Walker", "lost", "2026-11-02T09:00:00+00:00"),           # unverified, still listed
        {"opponent": "NoTime", "outcome": "lost"},
        {"opponent": "Cheat", "outcome": "lost", "fallback": True},    # a fallback game is not a game
    ]
    board = standings(rows)
    assert [(s.name, s.league, s.wins, s.games) for s in board.beat] == [
        ("Early", "cpu", 2, 3), ("Walker", UNVERIFIED, 1, 1), ("Late", "human", 1, 1), ("NoTime", UNVERIFIED, 1, 1)]
    assert board.beat[0].first_win == "2026-11-01T12:00:00+00:00"
    assert standings([]).beat == ()


def test_spellings_of_one_name_share_a_row():
    rows = results("Cool-Bot", wins=12, losses=4) + results("coolbot", wins=3, losses=1)
    board = standings(rows)
    assert table(board) == [("Cool-Bot", 15, 20)]


def test_ties_and_junk_lines_do_not_count(tmp_path):
    played = results("Ann", wins=10, losses=10, ties=15)
    text = "\n".join(json.dumps(row) for row in played)
    text += "\n\nnot json\n[]\nnull\n{\"outcome\": \"won\"}\n{\"opponent\": \"?\", \"outcome\": \"won\"}\n"
    text += "{\"opponent\": {\"x\": 1}, \"outcome\": \"lost\"}\n{\"opponent\": \"Ann\", \"outcome\": \"lost\""
    board = standings_from_text(text)
    assert table(board) == [("Ann", 10, 20)]
    assert board.battles == 20
    assert board.boss_wins == 10
    assert board.boss_win_rate == 0.5

    path = tmp_path / "Mewtwo.jsonl"
    path.write_text(text, encoding="utf-8")
    assert standings(load_results(path)) == board


def test_existing_serve_records_still_load(tmp_path):
    """The on-disk shape is result_record: time, bot, opponent, outcome, turns, battle, and the
    clock fields. Lines written before the clock fields were added load too."""
    from types import SimpleNamespace

    def battle(won, lost, opponent):
        return SimpleNamespace(won=won, lost=lost, opponent_username=opponent, turn=14, battle_tag="battle-1")

    wins = [result_record(battle(False, True, "AshBot"), "Mewtwo") for _ in range(12)]
    losses = [result_record(battle(True, False, "AshBot"), "Mewtwo") for _ in range(8)]
    tie = result_record(battle(None, None, None), "Mewtwo")
    assert tie["outcome"] == "tied" and tie["opponent"] == "?"
    path = tmp_path / "Mewtwo.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in wins + losses + [tie]), encoding="utf-8")

    board = standings(load_results(path))
    assert board == standings(wins + losses + [tie])
    standing = board.ranked[UNVERIFIED][0]
    assert (standing.name, standing.wins, standing.games) == ("AshBot", 12, 20)
    clock = {"timeouts", "random_moves", "max_decision_ms", "forfeited"}
    assert set(wins[0]) == {"time", "bot", "opponent", "outcome", "turns", "battle", *clock}
    older = [{k: v for k, v in row.items() if k not in clock} for row in wins + losses + [tie]]
    path.write_text("".join(json.dumps(row) + "\n" for row in older), encoding="utf-8")
    assert standings(load_results(path)) == board
    assert board.battles == 20  # the tie in the file is not a game


def test_games_split_across_copies_count_toward_the_minimum(tmp_path):
    """Ten games in Mewtwo.jsonl and ten in Mewtwo2.jsonl are one row of 20."""
    boss = boss_username()
    copies = [tmp_path / f"{name}.jsonl" for name in instance_usernames(boss, 2)]
    for path in copies:
        path.write_text(
            "".join(
                json.dumps({"bot": path.stem, "opponent": "AshBot", "outcome": "lost"}) + "\n"
                for _ in range(MIN_GAMES // 2)
            ),
            encoding="utf-8",
        )
    alone = standings(load_results(copies[0]))
    assert alone.ranked[UNVERIFIED] == ()
    assert alone.battles == MIN_GAMES // 2

    records = load_copy_results(copies)
    board = standings(records)
    assert table(board) == [("AshBot", MIN_GAMES, MIN_GAMES)]
    assert board.battles == MIN_GAMES
    assert board.boss_wins == 0

    # A copy that has not played (the fetch 404s) does not drop the games that did.
    assert standings(load_copy_results([*copies, tmp_path / f"{boss}3.jsonl"])) == board

    # The page joins the same texts, then rankResults. That is the parity check for copies.
    joined = "\n".join(path.read_text(encoding="utf-8") for path in copies)
    report = _browser_report([{"text": joined, "minGames": MIN_GAMES, "rates": [{"wins": MIN_GAMES, "games": MIN_GAMES}]}])[0]
    assert [(row["name"], row["wins"], row["games"]) for row in report["board"]["ranked"][UNVERIFIED]] == [
        ("AshBot", MIN_GAMES, MIN_GAMES)]
    assert (report["board"]["battles"], report["board"]["bossWins"]) == (board.battles, board.boss_wins)
    assert standings_from_text(joined) == board


def _page_boards(files: dict[str, str], bots: list[dict]) -> dict:
    """The page's own loading step over file texts: tagResults for each bot and league, then boardRecords + rankResults."""
    script = _page_ranking_source() + """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const records = [];
input.bots.forEach(function (bot) {
  CLOCKS.forEach(function (c) {
    const texts = bot.copies[c.key].map(function (name) { return input.files[name] || ''; });
    tagResults(texts, bot.name, c.key).forEach(function (r) { records.push(r); });
  });
});
const out = {};
input.bots.forEach(function (bot) {
  CLOCKS.forEach(function (c) {
    out[bot.name + '/' + c.key] = rankResults(boardRecords(records, bot.name, c.key), input.minGames);
  });
});
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "-e", script], input=json.dumps({"files": files, "bots": bots, "minGames": MIN_GAMES}).encode(),
        capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return json.loads(proc.stdout)


def test_long_timer_games_are_ranked_apart_from_normal_games(tmp_path):
    """MewtwoLong.jsonl is the long board and Mewtwo*.jsonl the normal one, and neither leaks into the other."""
    def write(name, rows):
        path = tmp_path / f"{name}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    normal = [
        write("Mewtwo", results("SlowBot", wins=5, losses=5)),
        write("Mewtwo2", results("SlowBot", wins=5, losses=5) + results("Red", wins=MIN_GAMES)),
    ]
    long_copies = [write("MewtwoLong", results("SlowBot", wins=15, losses=5) + results("Ada", wins=3))]
    write("Alakazam", results("SlowBot", wins=MIN_GAMES))
    write("MewtwoOU", results("OuBot", wins=7, losses=13))

    def rows(board):
        return {
            "ranked": {key: [(s.name, s.wins, s.games) for s in board.ranked[key]] for key in TABLES},
            "provisional": [(s.name, s.wins, s.games) for s in board.provisional],
            "battles": board.battles,
            "boss_wins": board.boss_wins,
        }

    normal_board = standings(load_copy_results(normal))
    long_board = standings(load_copy_results(long_copies))
    assert rows(normal_board)["ranked"][UNVERIFIED] == [("Red", 20, 20), ("SlowBot", 10, 20)]
    assert rows(long_board) == {
        "ranked": {"human": [], "cpu": [], "llm": [], UNVERIFIED: [("SlowBot", 15, 20)]},
        "provisional": [("Ada", 3, 3)], "battles": 23, "boss_wins": 5}

    files = {path.stem: path.read_text(encoding="utf-8") for path in tmp_path.iterdir()}
    bots = [
        {"name": "Mewtwo", "copies": {"normal": ["Mewtwo", "Mewtwo2"], "long": ["MewtwoLong"], "ou": ["MewtwoOU"]}},
        {"name": "Alakazam", "copies": {"normal": ["Alakazam"], "long": ["AlakazamLong"], "ou": []}},
    ]
    page = _page_boards(files, bots)

    def page_rows(board):
        return {
            "ranked": {key: [(r["name"], r["wins"], r["games"]) for r in board["ranked"][key]] for key in TABLES},
            "provisional": [(r["name"], r["wins"], r["games"]) for r in board["provisional"]],
            "battles": board["battles"],
            "boss_wins": board["bossWins"],
        }

    assert page_rows(page["Mewtwo/normal"]) == rows(normal_board)
    assert page_rows(page["Mewtwo/long"]) == rows(long_board)
    assert page["Alakazam/long"]["battles"] == 0
    assert page["Mewtwo/ou"]["battles"] == 20 and page_rows(page["Mewtwo/ou"])["ranked"][UNVERIFIED] == [("OuBot", 7, 20)]
    assert page["Alakazam/ou"]["battles"] == 0
    assert [s.name for s in standings(load_copy_results(normal)).ranked[UNVERIFIED]] == ["Red", "SlowBot"]  # no OuBot
    assert page_rows(page["Alakazam/normal"])["ranked"][UNVERIFIED] == [("SlowBot", 20, 20)]


def test_front_page_has_a_switch_between_the_boards_and_marks_long_timer_battles():
    html = SITE.read_text(encoding="utf-8")
    assert 'id="clocks"' in html and "clock = c.key; renderBoard();" in html
    assert "clockOf(r.clock).tag ? ' (' + clockOf(r.clock).tag + ')'" in html
    assert "t.label + ' VS ' + label" in html


def test_empty_file_has_no_rate():
    board = standings_from_text("")
    assert (board.provisional, board.beat, board.battles, board.boss_win_rate) == ((), (), 0, None)
    assert all(rows == () for rows in board.ranked.values())


def test_challengers_below_the_cutoff_are_listed_as_provisional():
    rows = (
        results("RankedBot", wins=MIN_GAMES)
        + results("Few", wins=1, losses=2)                      # 3 games
        + results("Most", wins=5, losses=14)                    # 19 games, one short
        + results("Ada", wins=2, losses=1)                      # 3 games, ahead of Few by name
        + results("zed", losses=1)                              # first game, no wins
        + results("OnlyTies", ties=30)                          # no finished game, not listed
        + results("few", wins=1)                                # same name as Few: one row, 4 games
    )
    board = standings(rows)
    assert names(board.ranked[UNVERIFIED]) == ["RankedBot"]
    assert [(s.name, s.wins, s.games) for s in board.provisional] == [
        ("Most", 5, 19), ("Few", 2, 4), ("Ada", 2, 3), ("zed", 0, 1)]
    assert MIN_GAMES - board.provisional[0].games == 1
    assert standings(results("Few", wins=2, losses=2), min_games=4).provisional == ()
    assert board.battles == MIN_GAMES + 3 + 19 + 3 + 1 + 1


def test_min_games_below_one_is_rejected():
    with pytest.raises(ValueError):
        standings([], min_games=0)


def test_smaller_cutoff_can_be_passed_in():
    board = standings(results("Red", wins=2, losses=1) + results("OneWin", wins=1), min_games=2)
    assert table(board) == [("Red", 2, 3)]


def _page_ranking_source() -> str:
    html = SITE.read_text(encoding="utf-8")
    start = html.find(RANK_BEGIN)
    end = html.find(RANK_END)
    assert start != -1 and end > start, "front page is missing the ranking block"
    return html[start:end]


def _browser_report(cases: list[dict]) -> list[dict]:
    script = _page_ranking_source() + """
const fs = require('fs');
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = cases.map(function (c) {
  return {
    board: rankResults(parseResults(c.text), c.minGames),
    rates: c.rates.map(function (r) { return formatWinRate(r.wins, r.games); })
  };
});
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "-e", script], input=json.dumps(cases).encode(), capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr.decode()
    return json.loads(proc.stdout)


def test_front_page_splits_by_league_like_the_python_ranking():
    """Registered names land in their league's table and everything else in unverified, as in standings()."""
    rows = (
        results("Ada", wins=MIN_GAMES, league="human")
        + results("AshBot", wins=MIN_GAMES, league="cpu")
        + results("AshBot2", wins=10, losses=10, league="llm")
        + results("Magikarp", wins=MIN_GAMES)
        + results("Red", wins=MIN_GAMES)
        + results("Hax", wins=MIN_GAMES, league="constructor")
        + results("ada", wins=3)
    )
    text = "\n".join(json.dumps(row) for row in rows)
    report = _browser_report([{"text": text, "minGames": MIN_GAMES, "rates": [{"wins": 1, "games": 1}]}])[0]
    board = standings_from_text(text)
    js = report["board"]
    for key in TABLES:
        assert [(s.name, s.wins, s.games) for s in board.ranked[key]] == [
            (row["name"], row["wins"], row["games"]) for row in js["ranked"][key]], key
    assert names(board.ranked["cpu"]) == ["AshBot"] and names(board.ranked["llm"]) == ["AshBot2"]
    assert names(board.ranked[UNVERIFIED]) == ["Hax", "Magikarp", "Red"]
    assert [(s.name, s.league, s.games) for s in board.provisional] == [("ada", UNVERIFIED, 3)]
    assert [(row["name"], row["league"], row["games"]) for row in js["provisional"]] == [("ada", UNVERIFIED, 3)]


def test_front_page_beat_list_matches_the_python_one():
    rows = [
        {"opponent": "Late", "outcome": "lost", "time": "2026-11-03T10:00:00+00:00", "league": "human"},
        {"opponent": "Early", "outcome": "lost", "time": "2026-11-02T10:00:00+00:00", "league": "cpu"},
        {"opponent": "Early", "outcome": "lost", "time": "2026-11-01T12:00:00+00:00", "league": "cpu"},
        {"opponent": "Early", "outcome": "won", "time": "2026-10-01T12:00:00+00:00", "league": "cpu"},
        {"opponent": "Walker", "outcome": "lost", "time": "2026-11-02T09:00:00+00:00"},
        {"opponent": "walker", "outcome": "lost", "time": "2026-11-01T09:00:00+00:00"},
        {"opponent": "NoTime", "outcome": "lost"},
        {"opponent": "Never", "outcome": "won", "time": "2026-11-01T09:00:00+00:00"},
        {"opponent": "Cheat", "outcome": "lost", "fallback": True},
    ]
    text = "\n".join(json.dumps(row) for row in rows)
    js = _browser_report([{"text": text, "minGames": MIN_GAMES, "rates": []}])[0]["board"]
    board = standings_from_text(text)
    assert [(s.name, s.league, s.wins, s.games, s.first_win) for s in board.beat] == [
        (row["name"], row["league"], row["wins"], row["games"], row["firstWin"]) for row in js["beat"]]
    assert names(board.beat) == ["Walker", "Early", "Late", "NoTime"]


def test_front_page_matches_the_python_ranking():
    """The board players see is the script in index.html; it must follow standings()."""
    samples = [
        results("GammaBot", wins=19, losses=1) + results("BetaBot", wins=20, losses=20)
        + results("AlphaBot", wins=10, losses=10) + results("coolbot", wins=1)
        + results("Zed", wins=8, losses=12) + results("Ada", wins=8, losses=12)
        + results("ShortBot", wins=19) + results("Ann", wins=10, losses=10, ties=4),
        results("Red", losses=3) + results("ace", wins=1),
        results("Kid", wins=2, losses=2) + results("Mia", wins=1, losses=3) + results("zed", wins=1, losses=3)
        + results("Few", wins=1) + results("Magikarp", losses=2) + results("OnlyTies", ties=5),
        [],
        results("Ann", wins=3, losses=3) + [{"opponent": "Ann", "outcome": "lost", "fallback": True}] * 4
        + [{"opponent": "OnlyFallbackBot", "outcome": "lost", "fallback": True}] * 3
        + [{"opponent": "Cy", "outcome": "won", "fallback": False}] * 2,
    ]
    # Truncated last line: a reader can catch the file mid-append. It must not count.
    junk = (
        "\nnot json\n[]\nnull\n{\"outcome\": \"won\"}\n{\"opponent\": \"?\", \"outcome\": \"lost\"}\n"
        "{\"opponent\": {\"x\": 1}, \"outcome\": \"lost\"}\n{\"opponent\": \"Ann\", \"outcome\": \"lost\""
    )
    cases = []
    for i, rows in enumerate(samples):
        text = "\n".join(json.dumps(row) for row in rows) + junk
        cases.append({"text": text, "minGames": MIN_GAMES if i == 0 else 4 if i == 2 else 2, "rates": [
            {"wins": 0, "games": 20}, {"wins": 10, "games": 20}, {"wins": 23, "games": 40},
            {"wins": 1, "games": 3}, {"wins": 1, "games": 1},
        ]})
    reports = _browser_report(cases)
    for case, report in zip(cases, reports):
        board = standings_from_text(case["text"], min_games=case["minGames"])
        js = report["board"]
        for key in TABLES:
            assert [(s.name, s.wins, s.games) for s in board.ranked[key]] == [
                (row["name"], row["wins"], row["games"]) for row in js["ranked"][key]]
        assert [(s.name, s.wins, s.games) for s in board.provisional] == [
            (row["name"], row["wins"], row["games"]) for row in js["provisional"]]
        assert (js["battles"], js["bossWins"]) == (board.battles, board.boss_wins)
    assert reports[0]["rates"] == ["0%", "50%", "57.5%", "33.3%", "100%"]


def test_games_an_agent_played_on_its_fallback_are_not_counted():
    rows = results("Ash", wins=MIN_GAMES - 1) + [{"opponent": "Ash", "outcome": "lost", "fallback": True}] * 5
    board = standings(rows)
    assert table(board) == [] and [(s.name, s.games) for s in board.provisional] == [("Ash", MIN_GAMES - 1)]
    assert board.battles == MIN_GAMES - 1
    board = standings(rows + results("Ash", wins=1))
    assert table(board) == [("Ash", MIN_GAMES, MIN_GAMES)]
    only = standings([{"opponent": "Bo", "outcome": "won", "fallback": True}])
    assert (only.battles, only.provisional) == (0, ())
    assert standings([{"opponent": "Bo", "outcome": "won", "fallback": False}]).battles == 1
