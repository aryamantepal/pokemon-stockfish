# Metamon (Minikazam) in gen9ou (2026-12-16, $0)

Follows [`results/metamon-2026-12-08`](../metamon-2026-12-08/README.md), where Minikazam played `gen9randombattle` told it was `gen9ou`. Here it plays the format it was trained on, with a team it brings and a team preview. Part of [#177](https://github.com/aryamantepal/pokemon-stockfish/issues/177) and the Metamon item of [#46](https://github.com/aryamantepal/pokemon-stockfish/issues/46).

## Results

| Metamon checkpoint | Opponent | Battles | Metamon wins | Win rate (Wilson 95%) |
|---|---|---|---|---|
| Minikazam | Mewtwo (`v1-search`) | 102 | 57 | 55.9% (46.2 to 65.1%) |
| Minikazam | Alakazam (`v0-heuristic`) | 100 | 83 | 83.0% (74.5 to 89.1%) |

For comparison, Random Battle from the 2026-12-08 run, same checkpoint: 28.5% (22.7 to 35.1%) against Mewtwo and 57.5% (50.6 to 64.1%) against Alakazam. Both gen9ou rates sit above those intervals. Against Mewtwo the 55.9% interval includes 50%, so this run does not show Minikazam ahead of it.

`summarize.py` recomputes the table from the served bots' result files (`serve-*.jsonl`). A Metamon win is a bot `lost`. There were no ties, no timeouts, no random moves and no forfeits on the bots' side. The slowest decision was 417 ms for Mewtwo and 13 ms for Alakazam, under the 500 ms clock.

By the team the bot played, Minikazam won:

| Bot's team | vs Mewtwo | vs Alakazam |
|---|---|---|
| balance | 20 of 30 | 23 of 30 |
| offense | 17 of 34 | 28 of 35 |
| stall | 20 of 38 | 32 of 35 |

Each cell is 30 to 38 battles, so the differences between teams are inside the noise.

## Setup

- **Server:** Showdown at the pinned commit (`3a766f2c`), a local `--no-security` server on port 8011, no hosting. `LANGFUSE_HOST=` empty.
- **Format:** `gen9ou`, Showdown's own. Nothing was added to `deploy/showdown-custom-formats.ts`. Its normal clock, Metamon not under a decision clock, the bots on 500 ms.
- **Teams:** `arena/teams/gen9ou/{balance,offense,stall}.txt`, written for this run (see Licences). The served bot (`python -m arena.serve --format gen9ou`, no `--team`) plays one at random each battle, and the result line names it. Minikazam plays one at random from the same three (`agents/metamon/play.py --team-dir`). The two sides can draw the same team.
- **Commands:** `python -m arena.serve --agent v1-search --username MewtwoOU --server localhost:8011` (and `MewtwoOU2`, a second copy, so two Mewtwo battles could run at once; their files are joined) and `--agent v0-heuristic --username AlakazamOU`. Then `~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --format gen9ou --team-dir arena/teams/gen9ou --opponent <name> --battles 100 --port 8011 --username <name>`.
- **Load:** at most 2 battles at a time, next to other sessions' jobs on a 10-core Apple Mac. The Mewtwo run was slow (about 2 minutes a battle at first, faster later) because of that load.
- **Checkpoint:** Minikazam, 4.8M parameters, weights from `jakegrigsby/metamon` (Apache-2.0 on the model card), sampling temperature 1.0.
- **Stopping:** the Mewtwo lanes were started for 100 and 60 battles and stopped when the bots' files held 100 in total. Two battles in flight finished, so the count is 102. The Metamon-side JSON exists only for the Alakazam lane; the table counts come from the bots' files.

## What is not clean

- **Mewtwo's lookahead fell back to the fast sim on 163 decisions** (the "too slow" warning in the serve logs, 102 + 61 lines) out of about 6,000 turns, about 2.7%, from the machine load. Mewtwo is slightly weaker than it would be on a quiet machine. The serve result lines do not record fallbacks, so this comes from the logs, and a line may not be one decision each.
- **Metamon's lead is not chosen by a team-preview model.** Minikazam uses the `pokeagent` backend, which ignores `TeamPreviewModel`, so its lead is whatever the default is. Neither bot controls its lead in a clean way: poke-env picks Mewtwo's and Alakazam's order.
- **Hidden sets.** Mewtwo estimates the opponent's unrevealed moves from Showdown's Random Battle sets (`docs/showdown-baselines.md`), which do not match these OU teams. Metamon predicts from a team it saw in training. I did not test either as the cause of the drop from Random Battle (inferred, not measured).
- **Invalid actions.** Metamon's own count was 99.7% valid actions in the Alakazam run (about 0.3% invalid), against all valid in the earlier Random Battle runs. I did not look at what happens to an invalid action.
- **Poke-env warnings** `Message thinks p2: <mon> is active, but it's not.` appear in the bot logs. They are about the opponent's lead after team preview. Results were unaffected as far as the records show.
- **Not run:** Abra or a larger checkpoint, Arceus, a control of Mewtwo against Alakazam on these teams, more than one team pool.

## Licences

- **Teams.** The three team files are ours: sets in the style of common competitive Gen 9 OU teams, written for this repo and run through Showdown's validator (`tests/test_team_pool.py`). They are not copied from Metamon's `metamon-teams` dataset, nor from any other source. That dataset (`jakegrigsby/metamon-teams`, Hugging Face) states no licence on its dataset card, so it stays out until the maintainer clears it.
- **Metamon code** is MIT, the **checkpoints** Apache-2.0 (as in the 2026-12-08 run). Nothing of theirs is committed.
- **Published Metamon replay data is CC BY-NC 4.0.** Any retraining should use our own battle logs (`arena.run --engine local --log-decisions`, `arena.serve --results` files and replays) unless that licence is cleared. No training was started here.

## Decisions for the maintainer

1. **Hosting Metamon.** Not done and not part of this change. A hosted Metamon needs the Metamon venv on whatever machine runs it, a warm-up call before its first battle (the first decision takes 1 to 2 s), and a way to run a websocket challenger as a served bot, since `arena.serve` takes `BaseAgent`s. It could run as a remote agent like PokeChamp (`arena.remote`), whose server-written results file names do not yet include a gen9ou file (`deploy/arena-remote.js` sends other formats to `Name-other.jsonl`).
2. **The gen9ou copies of our own bots** (`MagikarpOU`, ..., `ArceusOU`) exist in code and are off (`ARENA_OU_INSTANCES=0`). Turning them on costs RAM on the 2 GB box (about a long-timer copy each, unmeasured) and needs the names added to the front page and `prompt.md`.
3. **Team licence and pool.** The pool is three teams, which gives a few matchups only. A larger pool, or Metamon's own team set if its licence allows, would test more.
