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


def test_lopsided_history_stays_finite():
    import math
    games = [dict(a='a', b='b', score=1)] * 5000
    games += [dict(a='b', b='c', score=1)] * 5000
    ratings = fit_ratings(['a', 'b', 'c'], games)
    assert all(math.isfinite(r) for r in ratings.values())
    assert ratings['a'] > ratings['b'] > ratings['c']


def test_command_reuses_agents_and_records_actual_settings(tmp_path, monkeypatch):
    import json
    from contextlib import nullcontext
    from types import SimpleNamespace
    from arena import cross_eval as module
    loaded, closed, played = [], [], []
    def load(name):
        agent = SimpleNamespace(name=name, close=lambda: closed.append(name))
        loaded.append(agent)
        return agent
    def run(a, b, **kwargs):
        assert a in loaded and b in loaded
        played.append(kwargs)
        kwargs['on_battle'](dict(battle_id=f'battle-{len(played)}', score=1,
                                clocks=[dict(timeouts=0, forfeited=False)] * 2,
                                protocol=[]))
        return SimpleNamespace(stalled_battles=0, total_matches=1)
    monkeypatch.setattr(module, 'DEFAULT_AGENTS', ['a', 'b'])
    monkeypatch.setattr(module, 'load_agent_from_path', load)
    monkeypatch.setattr(module, 'run_showdown_tournament', run)
    monkeypatch.setattr(module, 'git_value', lambda path, *args: '' if args[0] == 'status' else 'sha')
    monkeypatch.setattr(module.socket, 'create_connection', lambda *a, **k: nullcontext())
    output = tmp_path / 'run'
    module.main(['--out', str(output), '--matches', '1', '--held-out', '1'])
    assert len(loaded) == 2 and sorted(closed) == ['a', 'b']
    assert len(played) == 4
    meta = json.loads((output / 'metadata.json').read_text())
    assert all(p['battle_format'] == meta['format'] and
               p['timeout_seconds'] == meta['decision_seconds'] and
               p['battle_timeout_seconds'] == meta['watchdog_seconds'] for p in played)
    assert 'gen9randombattle' in (output / 'replays/battle-1.html').read_text()
