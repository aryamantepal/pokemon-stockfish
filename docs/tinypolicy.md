# The tiny policy (#171): pipeline and how to run it

The tiny policy is a small network that picks each move in one forward pass, with no search and no LLM. This page covers phase 1 of [#171](https://github.com/aryamantepal/pokemon-stockfish/issues/171): the decision log, the state encoder, the action space, the model, the behaviour-cloning script and the agent. No model has been trained and no dataset recorded yet. The commands for those steps (phases 2 and 3) are at the end, with how long they should take.

## Decision log

`python -m arena.run --engine local --log-decisions DIR` records every decision of the side chosen with `--log-sides` (`challenger`, the default, `benchmark` or `both`). It is off by default, and when it is off the runner never imports `arena/decision_log.py` and builds nothing per decision. It works only with `--engine local`.

Each worker process writes its own shard, `DIR/<run>-<pid>.jsonl.gz`, one JSON line per decision. A battle's lines are written together when the battle ends, so each line carries the outcome, and a battle the runner drops (stalled or failed) writes nothing. Each line holds the `BattleState` the agent saw (enough to rebuild it exactly, with `state_from_dict`), the legal actions, the action the agent chose, whether that action was played (`own` is false when a missed deadline or an illegal action made the runner play a random move instead), the run id, battle id, battle index, the run's `--seed` and the battle's Showdown seeds, the side, both agent names, the turn, the outcome for that side and the battle's length. The full list of fields is in the module docstring. `(run, battle_id)` names a battle, and both sides of a battle share it.

Mewtwo-against-Alakazam positions take about 210 bytes a decision once gzipped (the test fixture's 174 decisions take 37 KB), so 200,000 decisions come to roughly 40 MB. Logging a decision costs about 0.1 ms, next to Mewtwo's 230 ms.

## State encoder

`agents/tinypolicy/encoder.py` turns a `BattleState` into one float32 vector of 1,282 numbers. The vector is the inputs of 17 entity tokens laid end to end:

- token 0 is the field: turn, whether we can Terastallize, forced switch, Trick Room, weather, terrain, each side's hazards (Stealth Rock, Spikes and Toxic Spikes layers, Sticky Web) and screens (Reflect, Light Screen, Aurora Veil, Tailwind, Safeguard, Mist, each with how long it has been up), how many Pokémon each side has left and has shown, whether each side has Terastallized, and the 13-slot legal mask;
- tokens 1 to 6 are our Pokémon, active first and then the bench in switch-slot order;
- tokens 7 to 12 are the opponent's, active first, then the rest of its revealed team in the order seen, then one placeholder for each Pokémon it has not shown yet;
- tokens 13 to 16 are the four move slots of our active Pokémon.

Each Pokémon has six token ids (species, item, ability, Tera type and its two types) and 30 numbers: HP, fainted or not, status and its counter, the seven boosts, level, the six stats (estimated from base stats for the opponent, as `BattleState.from_poke_env` does), Terastallized, turns out, Protect streak, and flags for present, active, unseen placeholder and our side. Each known move (all four of ours, the opponent's revealed ones) has its move id and type id and 13 numbers: base power, accuracy, category, PP left, priority, STAB, type effectiveness against the other side's active Pokémon, immunity and whether it is legal now. The module docstring and `SEGMENTS` give the exact layout.

The token tables are in `agents/tinypolicy/vocab.json`, built by `node scripts/build_tinypolicy_vocab.js` from `pkmn_engine/data/dex_gen9.json` and Showdown's Gen 9 dex. `dex_gen9.json` alone holds only the trainer lineups (38 species and 123 moves, no items), so without the full dex most Random Battle Pokémon would have no token. The tables hold 922 species, 690 moves, 249 items, 310 abilities and 19 types. Each starts with `<none>` (an empty slot) and `<unknown>` (hidden, or not in the table), and the item table also has `<noitem>` for a Pokémon known to hold nothing. A checkpoint stores the tables it was trained with, so regenerating the file never shifts the ids under a saved model.

One gap comes from poke-env, not from the encoder. Showdown's requests carry each of our Pokémon's Tera type, but poke-env 0.16.1 does not read it, so our own Tera type is `<unknown>` in every `BattleState` until that Pokémon Terastallizes. The policy has to learn when to Terastallize without knowing the type it would become.

## Action space

`agents/tinypolicy/actions.py` gives every position 13 slots: the active Pokémon's four moves, the same four with Terastallization, and switches to the five bench Pokémon. Move slots follow the order of `active_pokemon.moves`. A legal move that is not one of them, such as Struggle or `recharge` after Hyper Beam, takes the first slot whose move is not legal. Switch slots follow `state.team` with the active Pokémon left out; `team` keeps the order of the battle's first request for the whole battle, so the bench order is deterministic. `slots(state)` returns the action behind each slot and the legal mask, and every legal action in the recorded positions maps to a slot and back.

## Model

`agents/tinypolicy/model.py` is a transformer over the 17 tokens. A Pokémon token is its embeddings and numbers projected to the model width, plus the sum of its known moves (each move is its embeddings and numbers projected). Four pre-norm layers follow. The policy scores each move slot from its move token and each switch slot from the bench token it stands for, and sets illegal slots to -1e9 from the mask in the input. The value head reads the field token and gives the logit of the probability of winning, meant to serve later as Arceus's leaf value (#140, part 1).

The default size (width 192, 4 layers, 4 heads, feed-forward 768, embeddings 64) has 2,107,140 parameters, 8.4 MB in float32 (an 8.5 MB checkpoint). `python -m agents.tinypolicy.train` takes `--d-model`, `--layers`, `--heads`, `--d-ff` and `--d-embed` for other sizes.

## Training

`python -m agents.tinypolicy.train` reads decision shards or directories, keeps the lines where the agent's own choice was played and the battle has an outcome (`--agents` keeps only the named teachers, `--drop-fallbacks DATA=RESULTS` drops a side's decisions in battles where it fell back to a cheaper engine, read from the run's `--results-jsonl`), and encodes them (reading and encoding take about 0.4 ms a decision). It assigns whole battles to the held-out set, never single decisions, by a hash of the battle's key (`--val-frac`, 10% by default). The loss is cross-entropy on the masked policy plus `--value-weight` (0.5) times binary cross-entropy of the value head against the outcome (1 for a win, 0 for a loss, 0.5 for a draw). Each epoch prints top-1 agreement with the teacher on the held-out battles, over all decisions and over those with at least two legal slots, next to what a uniform random legal choice would score, and the value head's accuracy. It writes `last.pt` every epoch and `best.pt` whenever held-out agreement improves, each with the model config, token tables and encoder layout, plus `metrics.jsonl`. `--cache FILE.npz` saves the encoded examples (float16) for the next run. `--device auto` uses Apple's MPS when it is there and the CPU otherwise. The default model trains at about 6,500 examples a second on MPS and 2,900 on the CPU of an M5 MacBook.

## Agent

`agents/tinypolicy/agent.py` (`TinyPolicy`) loads the checkpoint named by `TINYPOLICY_CHECKPOINT` (default `checkpoints/tinypolicy/best.pt`) and plays the legal slot with the highest logit. With no checkpoint, or one built for another encoder, it logs a warning and plays random legal actions. It runs the network on one CPU thread, so local-runner workers do not compete for cores. The default model takes 0.6 ms a decision on its own (99th percentile 0.8 ms, encoding included) and 1.0 ms as the runner measures it, well inside the CPU League's 500 ms.

## Tests

`tests/test_tinypolicy.py` covers the log's write and read-back (a shard cut short keeps what precedes the cut), the state round trip, the encoder's shape and determinism and its explicit unknown tokens, the legal-mask round trip on recorded positions, checkpoints, the battle-level split, an overfit check (50 decisions memorised), the training CLI, and the agent's legal play with and without a checkpoint. Two tests play a live local battle and skip without Showdown. The fixture `tests/fixtures/tinypolicy_decisions.jsonl.gz` is three Mewtwo-against-Alakazam battles with both sides logged (174 decisions, the command is in the test file). `tests/test_paired.py` covers `arena/paired.py`.

## Phase 2: record teacher battles

Mewtwo (`SearchBot-v1` in the log) is the teacher; Alakazam's decisions come along for the teacher ablation. Mewtwo falls back to the fast sim when the machine is crowded (see `results/fast-runner-2026-11-26/`), so keep its runs at 2 to 4 workers and read the fallback counts in the results file.

```bash
export LANGFUSE_HOST=
# Mewtwo self-play, both sides: about 66 Mewtwo decisions a battle, about 130,000 in all
python -m arena.run --challenger v1-search --benchmark v1-search --matches 2000 --engine local --workers 2 \
    --seed 171000 --log-decisions data/decisions/mewtwo-self --log-sides both \
    --results-jsonl data/decisions/mewtwo-self.results.jsonl
# Mewtwo against Alakazam, both sides: about 28 decisions a battle from each
python -m arena.run --challenger v1-search --benchmark v0-heuristic --matches 1000 --engine local --workers 4 \
    --seed 172000 --log-decisions data/decisions/mewtwo-alakazam --log-sides both \
    --results-jsonl data/decisions/mewtwo-alakazam.results.jsonl
```

Two self-play battles on one worker took 20 s with a load average near 11 (31.5 turns, 228 ms a Mewtwo decision, no fallbacks), about 400 battles an hour. Two workers should give about 750 an hour, so the self-play run takes about 2.5 to 3 hours. Mewtwo against Alakazam ran at about 2,500 battles an hour on 4 workers on a quieter machine (`results/fast-runner-2026-11-26/`), so its 1,000 battles take 25 to 40 minutes. Both runs together write about 40 MB under `data/`, which git ignores.

## Phase 3: train, then evaluate against Mewtwo with paired seeds

```bash
# Behaviour cloning on Mewtwo's decisions (encode once, then the cache is reused)
python -m agents.tinypolicy.train --data data/decisions/mewtwo-self data/decisions/mewtwo-alakazam \
    --agents SearchBot-v1 --cache data/decisions/mewtwo.npz --out checkpoints/tinypolicy --epochs 20 --device mps

# The policy and two controls against Mewtwo, on the same seeds (battle i gets the same teams in every run)
export TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy/best.pt
python -m arena.run --challenger agents/tinypolicy/agent.py --benchmark v1-search --matches 500 --engine local \
    --workers 4 --seed 173000 --results-jsonl results/tinypolicy-bc/tiny-vs-mewtwo.jsonl
python -m arena.run --challenger v0-heuristic --benchmark v1-search --matches 500 --engine local \
    --workers 4 --seed 173000 --results-jsonl results/tinypolicy-bc/alakazam-vs-mewtwo.jsonl
python -m arena.run --challenger v1-search --benchmark v1-search --matches 500 --engine local \
    --workers 2 --seed 173000 --results-jsonl results/tinypolicy-bc/mewtwo-vs-mewtwo.jsonl
python -m arena.paired results/tinypolicy-bc/tiny-vs-mewtwo.jsonl results/tinypolicy-bc/alakazam-vs-mewtwo.jsonl
python -m arena.paired results/tinypolicy-bc/tiny-vs-mewtwo.jsonl results/tinypolicy-bc/mewtwo-vs-mewtwo.jsonl
```

About 160,000 Mewtwo decisions encode in about a minute. On MPS an epoch over about 145,000 training decisions takes about 25 s, so 20 epochs take about 10 minutes (about 20 minutes on the CPU). Each 500-battle run against Mewtwo takes 12 to 15 minutes on 4 workers, since Mewtwo's 230 ms decisions set the pace and the policy's 1 ms ones add nothing. The Mewtwo mirror takes about 40 minutes on 2 workers. `arena.paired` pairs battles by id and reports each run's win rate with a Wilson interval, the paired difference with its 95% interval and McNemar's exact p-value. Behaviour cloning should land at or below its teacher, so the mirror control (about 50%) is the ceiling to compare against. Beating the teacher is the RL phase's job.

## Offline RL options (#176)

`python -m agents.tinypolicy.train --offline-rl awbc|return|filter` weights each decision's policy cross-entropy by its battle's outcome: `awbc` by `exp((G - V)/beta)` with `V` from a value network cross-fitted over two folds of the training battles (the value head of the policy network memorises its training battles), `return` by `exp(G/beta)`, `filter` keeps only the decisions of battles the teacher won. `--gamma` discounts the return per turn left, `--beta`, `--max-weight`, `--value-folds`, `--value-epochs` and `--value-cache` tune it, and `--threads` limits torch's CPU threads. The example cache now keeps each decision's turn and the battle's length. On 15,000 Mewtwo battles none of the three beat plain BC against Mewtwo (28.8%, 29.4% and 26.8% against 34.2% over 500 paired battles; plain BC scored 30.2% when played again, so only `filter` is clearly worse): see `results/tinypolicy-offline-rl-2026-12-08/`.

## PPO self-play (#178)

`python -m agents.tinypolicy.ppo` fine-tunes a checkpoint with PPO on the local runner: the policy samples its own actions against a population (Mewtwo, Alakazam, Rampardos, the start checkpoint and frozen snapshots), a KL penalty keeps it near the start policy, and the outcome is the only reward. `--bench N` measures battles a minute with no update. The design, throughput and the first short run (no gain over the BC start against Mewtwo) are in [`results/tinypolicy-ppo-2026-12-08/`](../results/tinypolicy-ppo-2026-12-08/README.md). A 300-iteration run from the best BC checkpoint also gained nothing (145 of 500 against Mewtwo, against 151 for its start, p = 0.7): [`results/tinypolicy-ppo-long-2026-12-09/`](../results/tinypolicy-ppo-long-2026-12-09/README.md). The update runs in eval mode, so dropout in the start checkpoint does not change the log-probs.

## More teacher data (#171)

Plain BC on 22,652 Mewtwo battles, and on those plus 5,000 Arceus ones, reached 65.9% and 65.1% held-out agreement and 29.8% and 31.0% against Mewtwo over 500 paired battles, level with the 15,000-battle model (30.2% when played again, 34.2% the first time): see `results/tinypolicy-bc-more-data-2026-12-09/`.
