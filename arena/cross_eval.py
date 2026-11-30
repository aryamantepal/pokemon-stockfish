"""Local CPU reference-pool cross-evaluation: python -m arena.cross_eval."""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from contextlib import ExitStack
import socket
import itertools
import json
import math
from pathlib import Path
import random
import subprocess

import numpy as np

from arena.round_robin import DEFAULT_AGENTS
from arena.runner import load_agent_from_path, run_showdown_tournament
from arena.replay import write_replay


def fit_ratings(names, games):
    """Full-history Bradley–Terry MAP, unit Gaussian prior on log strengths.

    The prior keeps undefeated agents finite; ratings are centered at 1000.
    Draws contribute half a win. These are internal, Elo-scaled strengths.
    """
    index = {name: i for i, name in enumerate(names)}
    x = np.zeros(len(names))
    def objective(values):
        result = float(values @ values) / 2
        for game in games:
            delta = values[index[game['a']]] - values[index[game['b']]]
            result += float(np.logaddexp(0, delta)) - game['score'] * delta
        return result

    for _ in range(100):
        gradient = -x.copy()
        information = np.eye(len(names))
        for game in games:
            i, j = index[game['a']], index[game['b']]
            p = 1 / (1 + math.exp(float(np.clip(x[j] - x[i], -700, 700))))
            gradient[i] += game['score'] - p
            gradient[j] -= game['score'] - p
            v = p * (1 - p)
            information[i, i] += v
            information[j, j] += v
            information[i, j] -= v
            information[j, i] -= v
        step = np.linalg.solve(information, gradient)
        if np.max(np.abs(step)) < 1e-6:
            break
        scale = 1.0
        current = objective(x)
        while objective(x + scale * step) > current + 1e-12 * (1 + abs(current)):  # an increase below float noise is no increase
            scale /= 2
            if scale < 1e-10:
                raise RuntimeError('Bradley–Terry line search failed')
        x += scale * step
    else:
        raise RuntimeError('Bradley–Terry fit did not converge')
    return dict(zip(names, 1000 + (x - x.mean()) * 400 / math.log(10)))


def wilson(wins, count):
    if not count:
        return 'n/a'
    p, z = wins / count, 1.96
    center = (p + z*z/(2*count)) / (1 + z*z/count)
    radius = z * math.sqrt(p*(1-p)/count + z*z/(4*count*count)) / (1+z*z/count)
    return f'{100*p:.1f}% [{100*max(0, center-radius):.1f}, {100*min(1, center+radius):.1f}] (n={count})'


def report(names, games, metadata, ratings=None):
    if ratings is None:
        ratings = fit_ratings(names, [g for g in games if g['split'] == 'fit'])
    grouped = defaultdict(list)
    for game in games:
        grouped[(game['split'], frozenset((game['a'], game['b'])))].append(game)
    lines = ['# internal-cross-eval', '', 'Internal pool ratings, not official Showdown ladder Elo or human percentiles.',
             'Bradley–Terry full-history MAP; unit Gaussian prior; mean 1000. Draws count as half wins in the fit.',
             'Win rates below count only wins; brackets are 95% Wilson intervals.', '',
             '```json', json.dumps(metadata, indent=2), '```', '', '| Agent | Internal rating |', '|---|---|']
    lines += [f'| {n} | {ratings[n]:.1f} |' for n in names]
    for split in ('fit', 'held-out'):
        lines += ['', f'## {split} win-rate matrix', '', '| Row vs column | ' + ' | '.join(names) + ' |', '|---|' + '---|'*len(names)]
        for a in names:
            cells = []
            for b in names:
                selected = grouped[(split, frozenset((a, b)))]
                wins = sum(g['score'] == (1 if g['a'] == a else 0) for g in selected)
                cells.append('—' if a == b else wilson(wins, len(selected)))
            lines.append('| ' + a + ' | ' + ' | '.join(cells) + ' |')
    lines += ['', '## Held-out calibration', '', '| Pair | Frozen predicted score | Observed score | Games |', '|---|---|---|---|']
    for a, b in itertools.combinations(names, 2):
        held = grouped[('held-out', frozenset((a, b)))]
        if held:
            expected = 1 / (1 + 10 ** ((ratings[b] - ratings[a]) / 400))
            actual = sum(g['score'] if g['a'] == a else 1 - g['score'] for g in held) / len(held)
            lines.append(f'| {a} vs {b} | {expected:.3f} | {actual:.3f} | {len(held)} |')
    lines += ['', '## Loss accounting (all games)', '', '| Agent | Decision misses | Forfeit losses | Other play losses |', '|---|---|---|---|']
    for n in names:
        involved = [(g, 0 if g['a'] == n else 1) for g in games if n in (g['a'], g['b'])]
        losses = [(g, side) for g, side in involved if g['score'] == side]
        forfeits = sum(g['clocks'][side]['forfeited'] for g, side in losses)
        lines.append(f"| {n} | {sum(g['clocks'][side]['timeouts'] for g, side in involved)} | {forfeits} | {len(losses)-forfeits} |")
    lines += ['', 'Held-out games are a later reserved block and never enter the fit. No timeout losses are removed.',
              'Wall-clock watchdog stalls stop the run and are recorded separately; they are not fabricated wins.',
              'See battles.jsonl and replays/ for battle IDs and protocol evidence; ratings.csv contains cumulative fit snapshots.']
    return '\n'.join(lines) + '\n'


def git_value(directory, *args):
    return subprocess.check_output(['git', '-C', str(directory), *args], text=True).strip()


def main(argv=None):
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--matches', type=int, default=25, help='Fit games per directed pair')
    parser.add_argument('--held-out', type=int, default=5, help='Later games per directed pair')
    parser.add_argument('--seed', type=int, default=100)
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--showdown-dir', type=Path, default=root / '.showdown')
    args = parser.parse_args(argv)
    if args.matches < 1 or args.held_out < 1:
        parser.error('game counts must be positive')
    names = DEFAULT_AGENTS
    metadata = dict(agents=names, git_sha=git_value(root, 'rev-parse', 'HEAD'),
                    dirty=bool(git_value(root, 'status', '--porcelain', '--untracked-files=no')),
                    showdown_sha=git_value(args.showdown_dir, 'rev-parse', 'HEAD'),
                    showdown_dirty=bool(git_value(args.showdown_dir, 'status', '--porcelain', '--untracked-files=no')),
                    format='gen9randombattle', decision_seconds=0.5, watchdog_seconds=600,
                    model=None, temperature=None, token_cap=0, spend_cap_usd=0,
                    search_engine='automatic Showdown lookahead with fast-sim fallback',
                    seed=args.seed, seed_scope='pair ordering only; Showdown teams/rolls and agent RNG are not seeded',
                    fit_per_directed_pair=args.matches, held_out_per_directed_pair=args.held_out,
                    stalled_battles=0)
    with socket.create_connection(('localhost', args.port), timeout=5):
        pass
    with ExitStack() as cleanup:
        agents = {}
        for name in names:
            agent = agents[name] = load_agent_from_path(name)
            close = getattr(agent, 'close', None)
            if close is not None:
                cleanup.callback(close)
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / 'metadata.json').write_text(json.dumps(metadata, indent=2))
        games = []
        ratings = None
        schedule = list(itertools.permutations(names, 2))
        random.Random(args.seed).shuffle(schedule)
        with (args.out / 'battles.jsonl').open('w') as output, (args.out / 'ratings.csv').open('w') as history:
            writer = csv.writer(history)
            writer.writerow(['fit_games', 'agent', 'internal-cross-eval'])
            for split, count in [('fit', args.matches), ('held-out', args.held_out)]:
                for a, b in schedule:
                    print(f'{split}: {a} vs {b} ({count} games)', flush=True)

                    def save(game):
                        protocol = game.pop('protocol')
                        game.update(a=a, b=b, split=split)
                        replay = write_replay(args.out / 'replays', game['battle_id'], protocol, a, b, battle_format=metadata['format'])
                        game['replay'] = str(replay.relative_to(args.out))
                        games.append(game)
                        output.write(json.dumps(game) + '\n')
                        output.flush()
                    stats = run_showdown_tournament(agents[a], agents[b],
                                                    matches=count, server_port=args.port, on_battle=save,
                                                    battle_format=metadata['format'],
                                                    timeout_seconds=metadata['decision_seconds'],
                                                    battle_timeout_seconds=metadata['watchdog_seconds'])
                    metadata['stalled_battles'] += stats.stalled_battles
                    training = [g for g in games if g['split'] == 'fit']
                    if split == 'fit':
                        ratings = fit_ratings(names, training)
                        writer.writerows((len(training), n, r) for n, r in ratings.items())
                        history.flush()
                    (args.out / 'report.md').write_text(report(names, games, metadata, ratings))
                    (args.out / 'metadata.json').write_text(json.dumps(metadata, indent=2))
                    if stats.stalled_battles or stats.total_matches != count:
                        raise RuntimeError('Incomplete series; partial artifacts saved, run is not complete')


if __name__ == '__main__':
    main()
