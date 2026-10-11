from arena.elo import EloRatingTracker, calculate_elo_update, calculate_expected_score


def test_expected_score_equal_ratings():
    # Two 1500 rated players should each have 50% expected win rate
    assert calculate_expected_score(1500.0, 1500.0) == 0.5


def test_expected_score_advantage():
    # 1700 vs 1500 should favor higher rated player
    exp = calculate_expected_score(1700.0, 1500.0)
    assert exp > 0.75


def test_elo_update_win():
    r_a, r_b = calculate_elo_update(1500.0, 1500.0, score_a=1.0, k_factor=32.0)
    assert r_a == 1516.0
    assert r_b == 1484.0


def test_elo_update_draw():
    r_a, r_b = calculate_elo_update(1500.0, 1500.0, score_a=0.5, k_factor=32.0)
    assert r_a == 1500.0
    assert r_b == 1500.0


def test_elo_tracker_leaderboard():
    tracker = EloRatingTracker(default_rating=1500.0)
    tracker.record_match("HeuristicBot", "RandomBot", score_a=1.0)
    tracker.record_match("HeuristicBot", "MaxPowerBot", score_a=1.0)
    tracker.record_match("MaxPowerBot", "RandomBot", score_a=1.0)

    leaderboard = tracker.get_leaderboard()
    assert len(leaderboard) == 3
    # Top player must be HeuristicBot with 2 wins
    assert leaderboard[0][0] == "HeuristicBot"
    assert leaderboard[0][1] > 1500.0
    # Bottom player must be RandomBot with 0 wins
    assert leaderboard[-1][0] == "RandomBot"
    assert leaderboard[-1][1] < 1500.0
