# Metamon as an Arena opponent (2026-12-08, $0)

Part of [#177](https://github.com/aryamantepal/pokemon-stockfish/issues/177).

## Answers

**Licence.** The Metamon code is MIT (UT Robot Perception and Learning Lab, 2025; commit `0a00a759`). Its dependencies `amago` and the `poke-env` fork are MIT. The weights on Hugging Face (`jakegrigsby/metamon`) are tagged Apache-2.0 on the model card. We copy none of their code: `agents/metamon/play.py` imports Metamon from its own checkout and the weights download at setup, so nothing of theirs is committed.

**Formats.** Metamon supports `gen1ou` to `gen4ou` (plus uu, nu, ubers for gens 1 to 4) and `gen9ou` (`SUPPORTED_BATTLE_FORMATS` in `metamon/config.py`). No checkpoint was trained on `gen9randombattle`. Its input assumes a fixed team the agent chose and a team preview. Metamon has a hook, `FORMAT_ALIASES`, for playing another ruleset "as" one it knows. Mapping `gen9randombattle` to `gen9ou` runs without errors: all 700 battles below had every action valid, no illegal choices and no forfeits. The agent is out of distribution (random sets, no preview, no team of its own choosing), and still beats Alakazam more often than not.

**Size and speed.**

| Checkpoint | Params | Weights file | Fits 150 MB | Decision time on CPU |
|---|---|---|---|---|
| Minikazam (GRU) | 4.8M | 19 MB | yes | forward pass 4.7 ms mean, 8 ms p99; whole decision about 34 ms (observation build, forward pass, server) |
| Abra (Transformer) | 57.6M | 230 MB | no (115 MB if cast to half precision, not tried) | forward pass 268 ms mean, 385 ms p99, under 2 other jobs |
| Kadabra, Alakazam, Kakuna | 57M to 142M | 230 to 572 MB | no | not run |

Both ran on one torch thread (the CPU League allows 2 vCPU). The first decision of a run is slow (1.3 s to 2.4 s for Minikazam, 3.4 s for Abra) from warm-up. A hosted copy would need a warm-up call before its first battle, or it loses that decision to the 500 ms clock. Abra's transformer asks for `flash-attn`, which needs CUDA. `play.py --cpu-attention` swaps in the same sliding window (32) with torch's flex attention. I did not check that this matches flash-attn's output.

**Interface.** Metamon is not a `BaseAgent`. It builds its observation from the raw Showdown protocol with its own replay parser (`MetamonBackendBattle`), so it cannot be wrapped from a `BattleState`, and the repo's `PokeEnvAgentAdapter` does not reach it. The thinnest bridge is what a public Arena entry does: run Metamon on its own machine, log in and challenge a hosted bot over the websocket. That is `agents/metamon/play.py`, run with Metamon's own venv (`agents/metamon/setup.sh` builds it: Python 3.11, its own torch, amago and poke-env fork). It cannot go in the repo's `.venv`, because Metamon pins a poke-env fork. Two things in `play.py` work around Metamon: `wrappers.py` at this commit uses `PokeAgentPlayer` without importing it (breaks the `pokeagent` backend that Minikazam and Abra use), and Random Battle needs an empty team.

## Prediction (written before the runs, from the model cards and the smoke tests)

Minikazam beats Alakazam less than half the time and loses clearly to Mewtwo. Abra does better than Minikazam. I had no basis for a number.

## Setup

- **Command:** `~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --model <M> --opponent <Bot> --battles <N> --username <name>` (add `--cpu-attention` for Abra). Showdown at the pinned commit on `localhost:8000`, the opponents served with `python -m arena.serve --agent v1-search --username Mewtwo` and likewise `v0-heuristic` as Alakazam, `random` as Magikarp, `max-power` as Rampardos. `LANGFUSE_HOST=` empty.
- **Clocks:** the served bots played on their normal 500 ms decision clock. Metamon was not under a clock; Showdown's battle timer was on.
- **Format:** `gen9randombattle`, Metamon told it is `gen9ou`. Default sampling temperature 1.0 (Metamon's default; no argmax).
- **Counted from the bot's side:** `battles.jsonl` has one line per battle from the served bot's results files. A Metamon win is a bot `lost`.
- **Load:** the overnight recording had exited. Two lanes ran at once, one battle each, next to other sessions' jobs. The served bots recorded 0 timeouts and 0 random moves in all 700 battles.
- **Machine:** Apple M5, macOS. Run 2026-12-08 03:36 to 04:50 EST.
- **Not run:** Arceus (the issue names it, the brief for this run asked for Mewtwo and Alakazam), Abra at 200 battles, any checkpoint above Abra.

## Results

| Metamon checkpoint | Opponent | Battles | Metamon wins | Win rate (Wilson 95%) |
|---|---|---|---|---|
| Minikazam | Mewtwo (`v1-search`) | 200 | 57 | 28.5% (22.7 to 35.1%) |
| Minikazam | Alakazam (`v0-heuristic`) | 200 | 115 | 57.5% (50.6 to 64.1%) |
| Minikazam | Rampardos (`max-power`) | 50 | 45 | 90.0% (78.6 to 95.7%) |
| Minikazam | Magikarp (`random`) | 50 | 48 | 96.0% (86.5 to 98.9%) |
| Abra | Mewtwo | 100 | 34 | 34.0% (25.5 to 43.7%) |
| Abra | Alakazam | 100 | 73 | 73.0% (63.6 to 80.7%) |

Reference win rates against the pool from `docs/showdown-baselines.md`: Magikarp 5%, Rampardos 35%, Alakazam 69%, Mewtwo 91%. Metamon's rows are against a single opponent each, so they are not that column.

Two runs (Minikazam vs Alakazam, Magikarp and Rampardos) first failed because the username was over Showdown's 18 characters. They were rerun with shorter names and the failed attempts played no battles. The Abra vs Alakazam run played all 100 battles, then crashed in Metamon's progress bar (`RecursionError` while printing); its results come from the served bot's file.

## What it means

- Minikazam, at 19 MB and 34 ms a decision, fits the CPU League limits. It is about Alakazam's level in Random Battle (57.5% against Alakazam, 28.5% against Mewtwo), far above the random and max-power bots. Mewtwo wins 71.5% against it. It is a usable mid-tier opponent, not a top-tier one.
- Abra beats Minikazam's numbers against both bots (73% vs 57.5% against Alakazam; the Mewtwo difference, 34% vs 28.5%, is inside the noise at these sizes). It does not fit the size rule, and its 268 ms mean forward pass leaves little room under 500 ms on a busier machine.
- Neither came near Mewtwo. The 91% reference for Mewtwo and the OU numbers in Metamon's README are different games: Metamon plays `gen9ou` with a team it picked and a preview.
- Hosting on the Arena is the maintainer's call. A hosted copy would need the Metamon venv on the box, a warm-up call, and a way to run a websocket challenger as a served bot, since `arena.serve` takes `BaseAgent`s.

## To make it a top-tier opponent

Fine-tune on our own decision logs (`metamon.rl.finetune` starts from a public checkpoint; the logs in `data/decisions/` are Showdown battles in the format it would need), or move the CPU League to `gen9ou` with team files, where Metamon is in distribution (Abra 50% GXE and Kadabra3 64% on the human ladder per Metamon's README, with a team preview model for leads).
