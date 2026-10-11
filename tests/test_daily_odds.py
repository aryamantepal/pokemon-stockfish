from arena.daily_odds import (
    calculate_daily_odds,
    generate_share_card,
    get_difficulty_label,
)


def test_difficulty_labels():
    assert get_difficulty_label(85.0) == "Easy"
    assert get_difficulty_label(60.0) == "Moderate"
    assert get_difficulty_label(35.0) == "Challenging"
    assert get_difficulty_label(15.0) == "Hard"
    assert get_difficulty_label(5.0) == "Brutal"


def test_calculate_daily_odds_execution():
    report = calculate_daily_odds("2026-10-11", matches=6)
    assert report.date_str == "2026-10-11"
    assert report.matches == 6
    assert 0 <= report.wins <= 6
    assert 0.0 <= report.win_rate <= 100.0
    assert report.difficulty in ("Easy", "Moderate", "Challenging", "Hard", "Brutal")
    assert report.avg_turns > 0


def test_generate_share_card_format():
    card = generate_share_card(
        day_number=42,
        won=True,
        turns=18,
        casualties=2,
        difficulty="Hard",
        odds_pct=14.0,
    )
    assert "Daily Red #42 — Hard (14% odds)" in card
    assert "🏆 Victory in 18 turns | 2 casualties" in card
    assert "🟩 🟩 🟩 🟩 🟥 🟥" in card
    assert "https://pokemon-stockfish.app" in card
