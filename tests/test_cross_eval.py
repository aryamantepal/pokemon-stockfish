import pytest
from arena.cross_eval import fit_ratings, wilson

NO_FALLBACKS = dict(challenger_fallbacks=0, benchmark_fallbacks=0, challenger_fallback_reasons={}, benchmark_fallback_reasons={})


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
    training = dict(a='a', b='b', score=1, split='fit', clocks=[clock, clock], **NO_FALLBACKS)
    held = dict(a='a', b='b', score=0, split='held-out',
                clocks=[dict(timeouts=3, forfeited=True), clock], **NO_FALLBACKS)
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
                                protocol=[], **NO_FALLBACKS))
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
    assert meta['agent_deadlines'] == {'a': 0.5, 'b': 0.5}
    assert 'gen9randombattle' in (output / 'replays/battle-1.html').read_text()


def test_default_agents_and_cli_parsing(tmp_path):
    from arena.cross_eval import build_parser, resolve_agents
    from arena.round_robin import DEFAULT_AGENTS

    parser = build_parser()
    args = parser.parse_args(['--out', str(tmp_path / 'default')])
    assert args.agents is None
    assert resolve_agents(args.agents) == ['random', 'max-power', 'v0-heuristic', 'v1-search']
    assert resolve_agents(args.agents) == list(DEFAULT_AGENTS)

    custom = ['random', 'max-power', 'v0-heuristic', 'v1-search',
              'agents/arceus_cpu/agent.py', 'agents/tinypolicy/agent.py']
    parsed = parser.parse_args(['--out', str(tmp_path / 'six'), '--agents', *custom])
    assert resolve_agents(parsed.agents) == custom

    with pytest.raises(ValueError, match='at least two'):
        resolve_agents(['random'])
    with pytest.raises(ValueError, match='duplicate'):
        resolve_agents(['random', 'random'])


def test_fairness_rule_rejects_ten_second_arceus_and_allows_arceus_cpu(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from arena import cross_eval as module

    arceus = SimpleNamespace(name='Arceus')
    arceus_cpu = SimpleNamespace(name='ArceusCPU')
    tiny = SimpleNamespace(name='TinyPolicy')

    with pytest.raises(ValueError, match='does not qualify'):
        module.check_cpu_league_eligibility('v2-pokechamp', arceus)
    with pytest.raises(ValueError, match='does not qualify'):
        module.check_cpu_league_eligibility('agents/arceus/agent.py', arceus)
    module.check_cpu_league_eligibility('agents/arceus_cpu/agent.py', arceus_cpu)
    module.check_cpu_league_eligibility('agents/tinypolicy/agent.py', tiny)

    closed = []
    def load(spec):
        name = 'Arceus' if spec == 'v2-pokechamp' else spec
        return SimpleNamespace(name=name, close=lambda: closed.append(spec))

    monkeypatch.setattr(module, 'load_agent_from_path', load)
    monkeypatch.setattr(module, 'git_value', lambda path, *args: '' if args[0] == 'status' else 'sha')
    monkeypatch.setattr(module.socket, 'create_connection', lambda *a, **k: nullcontext())
    with pytest.raises(ValueError, match='does not qualify'):
        module.main(['--out', str(tmp_path / 'bad'), '--agents', 'random', 'v2-pokechamp'])
    assert sorted(closed) == ['random', 'v2-pokechamp']


def test_custom_agents_fallbacks_and_miss_rate_accounting(tmp_path, monkeypatch):
    import json
    from contextlib import nullcontext
    from types import SimpleNamespace
    from arena import cross_eval as module

    def load(spec):
        return SimpleNamespace(name=f'Bot-{spec}', close=lambda: None)

    def run(a, b, **kwargs):
        # x falls back once in every game it plays as the challenger, y never does
        fb = dict(NO_FALLBACKS)
        if a.name == 'Bot-x':
            fb.update(challenger_fallbacks=1, challenger_fallback_reasons={'too_slow': 1})
        kwargs['on_battle'](dict(
            battle_id=f'battle-{a.name}-{b.name}',
            score=1,
            clocks=[
                dict(timeouts=2, forfeited=False, decisions=50),
                dict(timeouts=0, forfeited=False, decisions=50),
            ],
            protocol=[],
            **fb,
        ))
        return SimpleNamespace(stalled_battles=0, total_matches=1)

    monkeypatch.setattr(module, 'load_agent_from_path', load)
    monkeypatch.setattr(module, 'run_showdown_tournament', run)
    monkeypatch.setattr(module, 'git_value', lambda path, *args: '' if args[0] == 'status' else 'sha')
    monkeypatch.setattr(module.socket, 'create_connection', lambda *a, **k: nullcontext())

    output = tmp_path / 'six'
    module.main(['--out', str(output), '--agents', 'x', 'y', '--matches', '1', '--held-out', '1'])
    meta = json.loads((output / 'metadata.json').read_text())
    assert meta['agents'] == ['x', 'y']
    assert meta['agent_deadlines'] == {'x': 0.5, 'y': 0.5}
    assert meta['agent_fallbacks'] == {'x': 2, 'y': 0}
    assert meta['agent_fallback_reasons'] == {'x': {'too_slow': 2}, 'y': {}}
    assert meta['agent_timeouts'] == {'x': 4, 'y': 4}
    assert meta['agent_decisions'] == {'x': 200, 'y': 200}

    text = (output / 'report.md').read_text()
    assert '| x | 4 | 0 | 2 | 0.5 s | 200 | 2.00% | 2 |' in text
    assert 'Warning: deadline misses exceeded 2%' not in text

    # When an agent exceeds 2% deadline misses, loss accounting calls it out explicitly
    high_miss_report = module.report(
        ['x', 'y'],
        [dict(a='x', b='y', score=0, split='fit', **NO_FALLBACKS,
              clocks=[dict(timeouts=3, forfeited=False, decisions=100),
                      dict(timeouts=0, forfeited=False, decisions=100)])],
        dict(decision_seconds=0.5, agent_deadlines={'x': 0.5, 'y': 0.5}),
    )
    assert 'Warning: deadline misses exceeded 2% of decisions for: x (3/100, 3.00%).' in high_miss_report
