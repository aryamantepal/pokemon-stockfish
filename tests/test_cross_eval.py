import pytest
from arena.cross_eval import fit_ratings, wilson


def test_full_history_order_and_separation():
    games = [dict(a='a', b='b', score=1)] * 25
    ratings = fit_ratings(['a', 'b'], games)
    assert ratings['a'] > ratings['b']
    assert sum(ratings.values()) == pytest.approx(2000)
    assert ratings == fit_ratings(['a', 'b'], list(reversed(games)))
    reversed_games = [dict(a='b', b='a', score=0)] * 25
    assert ratings == fit_ratings(['a', 'b'], reversed_games)


def test_draws_and_wilson():
    assert fit_ratings(['a', 'b'], [dict(a='a', b='b', score=.5)]) == {'a': 1000, 'b': 1000}
    assert wilson(0, 0) == 'n/a'
    assert '100.0%' in wilson(25, 25)


def test_held_out_does_not_change_fit_and_losses_are_separate():
    from arena.cross_eval import report
    clock = dict(timeouts=0, forfeited=False)
    training = dict(a='a', b='b', score=1, split='fit', clocks=[clock, clock])
    held = dict(a='a', b='b', score=0, split='held-out',
                clocks=[dict(timeouts=3, forfeited=True), clock])
    before = report(['a', 'b'], [training], {})
    after = report(['a', 'b'], [training, held], {})
    rating_row = next(line for line in before.splitlines() if line.startswith('| a |'))
    assert rating_row in after
    assert '| a | 3 | 1 | 0 |' in after
    assert '| b | 0 | 0 | 1 |' in after
    assert 'Frozen predicted score' in after
