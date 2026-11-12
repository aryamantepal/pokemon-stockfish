"""Win-rate leaderboard over the JSONL files arena.serve already writes."""

import json
import subprocess
from pathlib import Path

import pytest

from arena.bots import boss_username, instance_usernames
from arena.leaderboard import (
    MIN_GAMES,
    is_agent,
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


def results(opponent, *, wins=0, losses=0, ties=0):
    """Games from the served bot's point of view. ``wins`` are the challenger's."""
    rows = (
        [{"opponent": opponent, "outcome": "lost"}] * wins
        + [{"opponent": opponent, "outcome": "won"}] * losses
        + [{"opponent": opponent, "outcome": "tied"}] * ties
    )
    return rows


def names(entries):
    return [entry.name for entry in entries]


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
    assert "'AGENTS VS ' + label" in html
    assert "'PEOPLE VS ' + label" in html
    assert "rankResults(boardRecords(records, selected, league), MIN_GAMES)" in html
    assert "['wins', 'num'], ['games', 'num'], ['win%', 'num']" in html
    assert "THAT BEAT" not in html
    assert "W-L" not in html
    assert "p.wins > 0" not in html


def test_below_the_minimum_is_left_off_even_with_wins():
    board = standings(results("LuckyBot", wins=MIN_GAMES - 1))
    assert board.agents == ()
    assert board.people == ()
    assert board.battles == MIN_GAMES - 1
    assert board.boss_wins == 0


def test_zero_wins_still_ranks_once_the_minimum_is_met():
    board = standings(results("Red", losses=MIN_GAMES))
    assert [(s.name, s.wins, s.games, s.win_rate) for s in board.people] == [("Red", 0, MIN_GAMES, 0.0)]
    assert board.agents == ()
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
    assert [(s.name, s.wins, s.games) for s in board.agents] == [
        ("GammaBot", 19, 20), ("BetaBot", 20, 40), ("AlphaBot", 10, 20)]
    assert names(board.people) == ["Ada", "Zed"]
    assert board.agents[0].win_rate == pytest.approx(0.95)
    assert board.agents[1].win_rate == board.agents[2].win_rate == 0.5


def test_agents_and_people_are_separate_boards():
    rows = results("AshBot", wins=MIN_GAMES) + results("Cynthia", wins=MIN_GAMES)
    board = standings(rows)
    assert names(board.agents) == ["AshBot"]
    assert names(board.people) == ["Cynthia"]
    assert is_agent("RookAgent") and is_agent("a bot")
    assert not is_agent("Botany") and not is_agent("Agency") and not is_agent("Red")
    # The Arena bots no longer end in "bot". They, and their numbered copies, still
    # rank as agents. AshBot2 does not: the suffix has to be the end of the name.
    assert is_agent("Magikarp") and is_agent("Magikarp2") and is_agent("Mewtwo")
    assert is_agent("Rampardos") and is_agent("Alakazam2") and is_agent("Mew Two")
    assert not is_agent("AshBot2") and not is_agent("Mew") and not is_agent("Pikachu")


def test_spellings_of_one_name_share_a_row():
    rows = results("Cool-Bot", wins=12, losses=4) + results("coolbot", wins=3, losses=1)
    board = standings(rows)
    assert [(s.name, s.wins, s.games) for s in board.agents] == [("Cool-Bot", 15, 20)]
    assert board.people == ()


def test_ties_and_junk_lines_do_not_count(tmp_path):
    played = results("Ann", wins=10, losses=10, ties=15)
    text = "\n".join(json.dumps(row) for row in played)
    text += "\n\nnot json\n[]\nnull\n{\"outcome\": \"won\"}\n{\"opponent\": \"?\", \"outcome\": \"won\"}\n"
    text += "{\"opponent\": {\"x\": 1}, \"outcome\": \"lost\"}\n{\"opponent\": \"Ann\", \"outcome\": \"lost\""
    board = standings_from_text(text)
    assert [(s.name, s.wins, s.games) for s in board.people] == [("Ann", 10, 20)]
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
    assert list(board.agents) == list(standings(wins + losses + [tie]).agents)
    standing = board.agents[0]
    assert (standing.name, standing.wins, standing.games) == ("AshBot", 12, 20)
    clock = {"timeouts", "random_moves", "max_decision_ms", "forfeited"}
    assert set(wins[0]) == {"time", "bot", "opponent", "outcome", "turns", "battle", *clock}
    older = [{k: v for k, v in row.items() if k not in clock} for row in wins + losses + [tie]]
    path.write_text("".join(json.dumps(row) + "\n" for row in older), encoding="utf-8")
    assert list(standings(load_results(path)).agents) == list(board.agents)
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
    assert alone.agents == ()
    assert alone.battles == MIN_GAMES // 2

    records = load_copy_results(copies)
    board = standings(records)
    assert [(s.name, s.wins, s.games) for s in board.agents] == [("AshBot", MIN_GAMES, MIN_GAMES)]
    assert board.battles == MIN_GAMES
    assert board.boss_wins == 0

    # A copy that has not played (the fetch 404s) does not drop the games that did.
    assert standings(load_copy_results([*copies, tmp_path / f"{boss}3.jsonl"])) == board

    # The page joins the same texts, then rankResults. That is the parity check for copies.
    joined = "\n".join(path.read_text(encoding="utf-8") for path in copies)
    report = _browser_report([{"text": joined, "minGames": MIN_GAMES, "rates": [{"wins": MIN_GAMES, "games": MIN_GAMES}]}])[0]
    assert [(row["name"], row["wins"], row["games"]) for row in report["board"]["agents"]] == [
        ("AshBot", MIN_GAMES, MIN_GAMES)]
    assert report["board"]["people"] == []
    assert (report["board"]["battles"], report["board"]["bossWins"]) == (board.battles, board.boss_wins)
    assert standings_from_text(joined) == board


def _page_boards(files: dict[str, str], bots: list[dict]) -> dict:
    """The page's own loading step over file texts: tagResults for each bot and league, then boardRecords + rankResults."""
    script = _page_ranking_source() + """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const records = [];
input.bots.forEach(function (bot) {
  LEAGUES.forEach(function (l) {
    const texts = bot.copies[l.key].map(function (name) { return input.files[name] || ''; });
    tagResults(texts, bot.name, l.key).forEach(function (r) { records.push(r); });
  });
});
const out = {};
input.bots.forEach(function (bot) {
  LEAGUES.forEach(function (l) {
    out[bot.name + '/' + l.key] = rankResults(boardRecords(records, bot.name, l.key), input.minGames);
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

    def rows(board):
        return {
            "agents": [(s.name, s.wins, s.games) for s in board.agents],
            "people": [(s.name, s.wins, s.games) for s in board.people],
            "provisional": [(s.name, s.wins, s.games) for s in board.provisional],
            "battles": board.battles,
            "boss_wins": board.boss_wins,
        }

    normal_board = standings(load_copy_results(normal))
    long_board = standings(load_copy_results(long_copies))
    assert rows(normal_board)["agents"] == [("SlowBot", 10, 20)] and rows(normal_board)["people"] == [("Red", 20, 20)]
    assert rows(long_board) == {
        "agents": [("SlowBot", 15, 20)], "people": [], "provisional": [("Ada", 3, 3)], "battles": 23, "boss_wins": 5}

    files = {path.stem: path.read_text(encoding="utf-8") for path in tmp_path.iterdir()}
    bots = [
        {"name": "Mewtwo", "copies": {"normal": ["Mewtwo", "Mewtwo2"], "long": ["MewtwoLong"]}},
        {"name": "Alakazam", "copies": {"normal": ["Alakazam"], "long": ["AlakazamLong"]}},
    ]
    page = _page_boards(files, bots)

    def page_rows(board):
        return {
            "agents": [(r["name"], r["wins"], r["games"]) for r in board["agents"]],
            "people": [(r["name"], r["wins"], r["games"]) for r in board["people"]],
            "provisional": [(r["name"], r["wins"], r["games"]) for r in board["provisional"]],
            "battles": board["battles"],
            "boss_wins": board["bossWins"],
        }

    assert page_rows(page["Mewtwo/normal"]) == rows(normal_board)
    assert page_rows(page["Mewtwo/long"]) == rows(long_board)
    assert page["Alakazam/long"]["battles"] == 0
    assert page_rows(page["Alakazam/normal"])["agents"] == [("SlowBot", 20, 20)]


def test_front_page_has_a_switch_between_the_boards_and_marks_long_timer_battles():
    html = SITE.read_text(encoding="utf-8")
    assert 'id="leagues"' in html and "league = l.key; renderBoard();" in html
    assert "r.league === LONG_TIMER ? ' (long timer)'" in html
    assert "'AGENTS VS ' + label" in html


def test_empty_file_has_no_rate():
    board = standings_from_text("")
    assert (board.agents, board.people, board.provisional, board.battles, board.boss_win_rate) == ((), (), (), 0, None)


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
    assert names(board.agents) == ["RankedBot"] and board.people == ()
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
    assert [(s.name, s.wins, s.games) for s in board.people] == [("Red", 2, 3)]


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


def test_front_page_classes_hosted_bots_as_agents():
    """Magikarp does not end in bot, and the page must still file it with the agents."""
    rows = (
        results("Magikarp", wins=MIN_GAMES)
        + results("Magikarp2", wins=MIN_GAMES)
        + results("Mewtwo", wins=10, losses=10)
        + results("AshBot", wins=MIN_GAMES)
        + results("Red", wins=MIN_GAMES)
        + results("AshBot2", wins=MIN_GAMES)
    )
    text = "\n".join(json.dumps(row) for row in rows)
    report = _browser_report([{"text": text, "minGames": MIN_GAMES, "rates": [{"wins": 1, "games": 1}]}])[0]
    board = standings_from_text(text)
    js = report["board"]
    assert [(s.name, s.wins, s.games) for s in board.agents] == [
        (row["name"], row["wins"], row["games"]) for row in js["agents"]]
    assert [(s.name, s.wins, s.games) for s in board.people] == [
        (row["name"], row["wins"], row["games"]) for row in js["people"]]
    assert js["provisional"] == []
    assert [s.name for s in board.agents] == ["AshBot", "Magikarp", "Magikarp2", "Mewtwo"]
    assert [s.name for s in board.people] == ["AshBot2", "Red"]
    assert report["rates"] == ["100%"]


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
        assert [(s.name, s.wins, s.games) for s in board.agents] == [
            (row["name"], row["wins"], row["games"]) for row in js["agents"]]
        assert [(s.name, s.wins, s.games) for s in board.people] == [
            (row["name"], row["wins"], row["games"]) for row in js["people"]]
        assert [(s.name, s.wins, s.games) for s in board.provisional] == [
            (row["name"], row["wins"], row["games"]) for row in js["provisional"]]
        assert (js["battles"], js["bossWins"]) == (board.battles, board.boss_wins)
    assert reports[0]["rates"] == ["0%", "50%", "57.5%", "33.3%", "100%"]


def test_games_an_agent_played_on_its_fallback_are_not_counted():
    rows = results("Ash", wins=MIN_GAMES - 1) + [{"opponent": "Ash", "outcome": "lost", "fallback": True}] * 5
    board = standings(rows)
    assert board.people == () and [(s.name, s.games) for s in board.provisional] == [("Ash", MIN_GAMES - 1)]
    assert board.battles == MIN_GAMES - 1
    board = standings(rows + results("Ash", wins=1))
    assert [(s.name, s.wins, s.games) for s in board.people] == [("Ash", MIN_GAMES, MIN_GAMES)]
    only = standings([{"opponent": "Bo", "outcome": "won", "fallback": True}])
    assert (only.battles, only.provisional) == (0, ())
    assert standings([{"opponent": "Bo", "outcome": "won", "fallback": False}]).battles == 1
