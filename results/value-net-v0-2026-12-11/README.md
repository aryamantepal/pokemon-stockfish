# Value net v0: predicting the winner from a position, against Arceus's leaf score (#198)

A small MLP trained on Modal to predict P(win) from one position, scored against the heuristic Arceus uses at its search leaves (`SearchBot.evaluate_state`), on 965 held-out battles (54,714 positions). Branch `value-net-198`, stacked on the Modal setup (#199), 2026-12-11.

## Verdict

In battle the value net does not help. As Arceus's leaf score it won 86 of 200 battles against Mewtwo, against 100 of 200 for Arceus on the same seeds: −7 points (95% −15.6 to +1.6), McNemar p = 0.14 ([step 3](#step-3-battles-against-mewtwo)). Offline it beats Arceus's leaf score clearly. Held-out log-loss is 0.495 against 0.632, a paired difference of −0.137 (95% bootstrap over battles, −0.167 to −0.101). Brier is 0.162 against 0.222, and accuracy 75.3% against 63.1%. The intervals don't overlap, so this meets #198's success condition. Almost all of that gap comes from one thing the leaf score leaves out: opponent Pokémon not seen yet. The leaf score minus 2 per unseen opponent Pokémon reaches 0.488 log-loss and 76.1% accuracy. The net does not beat that corrected score: +0.007 log-loss (−0.001 to +0.016), −0.8 points of accuracy (−1.5 to −0.2). In Arceus's search the opponent has only the Pokémon it has revealed, so within one decision the correction shifts every heuristic-scored leaf by the same amount. It can only change a choice where those leaves are averaged with, or compared against, simulated battle ends, which are scored as a large win or loss. So the net's offline edge is weak evidence that it would pick better moves. It would pick different ones: swapped in as Arceus's leaf score, it changes the move in 44% of 2,000 held-out decisions, against 29% for the same search run from another seed, while the corrected score changes none ([decision-change audit](#decision-change-audit)). In battle they are not better (step 3). The data is pre-fix (below), and the maintainer will check the net on fresh post-fix battles once the Arceus rerun is done.

## Step 3: battles against Mewtwo

Arceus with the net as its leaf score (`agents/arceus_value/`; everything else as in Arceus) and plain Arceus as the control, each against Mewtwo on the same 200 seeds (`--engine local --seed 198300`: battle *i* of each run has the same teams and starts from the same simulator seed). The decision clock was 10 s, as for the hosted Arceus. The battles ran on a checkout of main at 104bf8f, for Mewtwo's timing fix and the per-seat fallback counts (#196, not in this branch's base), plus this branch's value net files. The two runs went side by side, one worker each, on a 10-core Mac, 2026-12-11 08:29 to 09:17 UTC. No Modal spend.

| | wins | win rate | 95% Wilson interval |
|---|---|---|---|
| Arceus with the value net | 86 of 200 | 43.0% | 36.3% to 49.9% |
| Arceus | 100 of 200 | 50.0% | 43.1% to 56.9% |

Paired by seed, the difference is −7.0 points (95% −15.6 to +1.6). The net's Arceus won 32 seeds that plain Arceus lost and lost 46 that plain Arceus won: McNemar's exact p = 0.14. There were no draws. Plain Arceus's 50% fits its earlier 53% to 54% against Mewtwo.

Fallbacks, counted apart:

- Arceus, in either run: none. Neither run had a missed deadline, a random move, an exception or an unplayed battle.
- Mewtwo against the net's Arceus: 46 decisions on the fast sim in 19 battles (38 `too_slow`, 8 `no_known_opponent`). Against plain Arceus: 12 in 5 battles (10 `too_slow`, 2 `no_known_opponent`). The two agents of a battle decide at the same time, on threads of one Python process (`arena/local.py`). The net's Arceus spends more of each decision in Python, because it encodes every leaf: 394 ms a decision on average against 335 ms, and 2.39 s at the longest against 1.47 s. That most likely slowed Mewtwo's timed rounds. A fallback weakens Mewtwo, so these favour the net's run, and it still won less. In the 19 battles where Mewtwo fell back against the net's Arceus, the net's Arceus won 5; plain Arceus won 10 of the same seeds.
- Leaving out every seed with a fallback, a timeout or an exception in either run leaves 176 pairs: 78 wins against 87, −5.1 points (−14.2 to +4.0), 29 against 38 discordant, McNemar p = 0.33.

Load average (1-minute, sampled every 15 s, 192 samples) had a mean of 11.1 on 10 cores, ranging from 4.8 to 24.4. While both runs were going (until 09:10) the mean was 12.0 (7.7 to 24.4); in the net's run's last 7 minutes alone it was 5.7. Nothing else of mine ran, but the Mac was not idle: macOS's Bluetooth daemon (`BTLEServer`) held one full core throughout, and a local LLM server (`ollama`), Chrome and a vitest watcher in another project took between a third of a core and a core at times.

`step3/` holds both runs' per-battle records, `loadavg.txt`, `summary.json` (from `summarize.py`) and `run.sh`, the commands as played.

## Decision-change audit

2,000 of Arceus's own decisions, drawn at random (seed 198) from the 14,379 where it searches in the 465 held-out battles (it searches whenever it has at least two legal actions; 311 decisions had one). They come from 459 battles: 399 decisions against Alakazam and 1,601 against Mewtwo. Each was searched four times at Arceus's fixed setting on Showdown's simulator, with the simulator's random stream started from the same seed for that decision each time. Two searches therefore play identical sims wherever they play the same pairs, and differ only where the leaf scores send them to different pairs. The same search with the same seed always returns the same move.

| Leaf score | Move differs from the current leaf score's | 95% Wilson interval |
|---|---|---|
| Leaf score − 2 per unseen opponent | 0 of 2,000 (0.0%) | 0.0% to 0.2% |
| Value net | 874 of 2,000 (43.7%) | 41.5% to 45.9% |
| Current leaf score from another seed | 585 of 2,000 (29.3%) | 27.3% to 31.3% |

- The −2 correction never changed a move. Within one decision it shifts every leaf by the same amount, and no simulated battle end (scored ±1000) sat close enough to a margin for that shift to matter.
- The net changes the move in 44% of decisions. Part of any change rate is Arceus's own sampling: the search run from another seed changes 29% of moves, and the rerun differs from the move Arceus played in the logged battle about as often (591 of 2,000, 29.6%). The net's changes are not only that noise. Among the 1,415 decisions where the reseeded search kept the move, the net changed 577 (40.8%, 38.2% to 43.4%).
- The net changes more moves early in the battle: 52% on turns 1 to 5 (36% from another seed), 47% on turns 6 to 15 (28%), 37% on turns 16 to 30 (28%) and 40% from turn 31 on (27%). Against each opponent the rate is about the same: 43% against Alakazam, 44% against Mewtwo.
- The net switches more. 616 of its 2,000 choices are switches (30.8%, 28.8% to 32.9%), against 544 for the current score (27.2%) and 558 from another seed. It terastallizes as often (69, 69 and 59).

The Wilson intervals treat the decisions as independent. They come from 459 battles, about four from each, so the intervals are somewhat too narrow.

The net scores a leaf by its P(win) for the position as the agent would log it: the opponent moves the simulator drew from a sampled set are removed (the encoder already hides sampled items, abilities and Tera types). P(win) goes into the leaf score's units through the training battles' fit, `(logit p + 0.926) / 0.195`, so a simulated battle end weighs the same in every variant (±1000). The checkpoint is the Modal job's: on the CPU it reproduces the job's saved held-out predictions to within 5e-7.

### Agreement on the leaves

During each current-score search the net also scored every leaf the search scored: every simulated position after one turn and after two, a median of 840 per decision. The Spearman rank correlation between the net and the leaf score over those leaves:

| | decisions | median | 25th to 75th percentile | below 0 |
|---|---|---|---|---|
| All leaves of a decision | 1,994 | 0.81 | 0.70 to 0.88 | 0.05% |
| First-turn leaves only | 1,901 | 0.80 | 0.66 to 0.88 | 1.7% |

Removing a decision's mean does not change a correlation within that decision. Pooled over all decisions, with each decision's mean removed from each score, the correlation is 0.758 (0.748 over first-turn leaves). It is lower where the net changed the move: a median of 0.77 per decision, against 0.83 where it kept it. A decision without a correlation (6 decisions, 99 for first-turn leaves) had fewer than three leaves or one score constant across them.

So the two scores mostly agree on which leaves are better. At a correlation near 0.8 they still disagree on enough close calls for the search, which takes the worst reply to each action and then the best action, to land on a different action in 44% of decisions.

## Held-out results

| | log-loss | Brier | accuracy at 0.5 |
|---|---|---|---|
| Value net | 0.4949 (0.4574 to 0.5395) | 0.1622 (0.1513 to 0.1736) | 75.3% (73.5 to 77.1) |
| Arceus's leaf score | 0.6322 (0.6219 to 0.6429) | 0.2216 (0.2171 to 0.2260) | 63.1% (62.0 to 64.2) |
| Leaf score − 2 per unseen opponent | 0.4876 (0.4502 to 0.5309) | 0.1592 (0.1478 to 0.1706) | 76.1% (74.3 to 78.0) |
| Base rate (training) | 0.6921 (0.6919 to 0.6922) | 0.2495 (0.2494 to 0.2495) | 52.3% (52.2 to 52.4) |

| value net minus | log-loss | Brier | accuracy |
|---|---|---|---|
| Arceus's leaf score | -0.1373 (-0.1671 to -0.1005) | -0.0594 (-0.0673 to -0.0514) | +12.2 pp (+10.9 to +13.5) |
| Leaf score − 2 per unseen opponent | +0.0073 (-0.0007 to +0.0164) | +0.0030 (-0.0001 to +0.0063) | -0.8 pp (-1.5 to -0.2) |

Each interval is the 2.5th to 97.5th percentile of 2,000 bootstrap resamples of held-out battles (whole battles, never positions). The differences are paired: each resample scores both models on the same battles. The leaf scores become probabilities through `sigmoid(a * score + b)`, fitted on the training battles only (Arceus's leaf score: a = 0.195, b = −0.926; corrected: a = 0.671, b = 0.013). The corrected score is not something Arceus uses. It is here because it separates "the net learned something" from "the net counts unseen Pokémon". The base rate is the training set's win share, 47.7% (the losing side logs more positions).

On the first five turns Arceus's leaf score is worse than the base rate (0.751 against 0.692). Its median over the kept positions is +4.4, though they are won 47.7% of the time, because it counts only revealed opponent Pokémon.

## Log-loss by turn

| turn | positions | battles | value net | Arceus's leaf score | net − leaf score | net − corrected |
|---|---|---|---|---|---|---|
| 1-5 | 11,127 | 965 | 0.6130 (0.5944 to 0.6311) | 0.7514 (0.7477 to 0.7550) | -0.1384 (-0.1555 to -0.1211) | +0.0036 (-0.0036 to +0.0106) |
| 6-15 | 22,102 | 965 | 0.4573 (0.4277 to 0.4868) | 0.6009 (0.5917 to 0.6099) | -0.1437 (-0.1666 to -0.1205) | +0.0059 (-0.0019 to +0.0136) |
| 16-30 | 16,522 | 810 | 0.4509 (0.4074 to 0.4991) | 0.5971 (0.5834 to 0.6118) | -0.1462 (-0.1791 to -0.1093) | +0.0120 (-0.0011 to +0.0257) |
| 31+ | 4,963 | 200 | 0.5443 (0.3210 to 0.8578) | 0.6213 (0.5629 to 0.6897) | -0.0770 (-0.2495 to +0.1682) | +0.0069 (-0.0370 to +0.0510) |

## Log-loss by opponent (of the side whose position it is)

| opponent | positions | battles | value net | Arceus's leaf score | net − leaf score | net − corrected |
|---|---|---|---|---|---|---|
| Alakazam | 12,772 | 500 | 0.4729 (0.4070 to 0.5711) | 0.5844 (0.5696 to 0.6007) | -0.1115 (-0.1685 to -0.0249) | +0.0144 (+0.0015 to +0.0269) |
| Arceus | 14,956 | 465 | 0.5925 (0.5324 to 0.6718) | 0.6632 (0.6396 to 0.6919) | -0.0706 (-0.1184 to -0.0127) | +0.0087 (-0.0083 to +0.0252) |
| Mewtwo | 25,034 | 865 | 0.4677 (0.4380 to 0.4975) | 0.6532 (0.6402 to 0.6661) | -0.1854 (-0.2094 to -0.1612) | +0.0036 (-0.0078 to +0.0157) |
| Rampardos | 1,952 | 100 | 0.2391 (0.1811 to 0.3175) | 0.4393 (0.4173 to 0.4634) | -0.2003 (-0.2455 to -0.1394) | -0.0010 (-0.0184 to +0.0213) |

## Calibration (held-out positions by predicted P(win))

| bin | value net: positions, mean prediction, win rate | Arceus's leaf score | corrected leaf score |
|---|---|---|---|
| 0.0-0.1 | 8,765, 0.043, 0.053 | 125, 0.092, 0.528 | 7,929, 0.043, 0.055 |
| 0.1-0.2 | 5,765, 0.149, 0.167 | 3,245, 0.166, 0.061 | 5,523, 0.148, 0.143 |
| 0.2-0.3 | 5,419, 0.249, 0.290 | 7,727, 0.253, 0.196 | 5,085, 0.249, 0.246 |
| 0.3-0.4 | 4,714, 0.350, 0.383 | 8,776, 0.351, 0.415 | 4,667, 0.349, 0.345 |
| 0.4-0.5 | 5,023, 0.451, 0.494 | 9,250, 0.450, 0.533 | 5,665, 0.450, 0.453 |
| 0.5-0.6 | 5,123, 0.549, 0.547 | 9,334, 0.551, 0.593 | 6,117, 0.550, 0.545 |
| 0.6-0.7 | 4,168, 0.648, 0.626 | 10,016, 0.650, 0.613 | 4,484, 0.649, 0.660 |
| 0.7-0.8 | 3,689, 0.750, 0.718 | 6,240, 0.733, 0.651 | 4,197, 0.751, 0.753 |
| 0.8-0.9 | 4,228, 0.852, 0.822 | 1, 0.804, 1.000 | 4,624, 0.851, 0.853 |
| 0.9-1.0 | 7,820, 0.959, 0.927 | 0 | 6,423, 0.956, 0.939 |

The net is well calibrated, slightly overconfident at the ends. Arceus's leaf score is not: its fitted probabilities stay between 0.1 and 0.8, and its lowest bin wins 53% of the time.

## Data (step 0)

There are no decision logs from after the Mewtwo timing fix (#196, committed 2026-12-10 18:57). The newest run id under `data/decisions/` is `20261208T221112`. So the maintainer chose the pre-fix logs, tagged clean, without the mirror matches, whose fallback counts were not kept per seat. The full audit is in [`audit.md`](audit.md) and [`audit.json`](audit.json).

| | battles | positions |
|---|---|---|
| Logged, 7 runs, all before the fix | 24,000 | 1,435,433 |
| Win or loss (no draws) | 24,000 | |
| Tagged clean (zero fast-sim fallbacks in both seats) | 23,503 | |
| Tagged fallback (Mewtwo fell back at least once) | 497 | |
| Tagged unknown (no fallback fields) | 0 | |
| **Kept: clean and not Mewtwo v Mewtwo** | **9,651** | **541,852** |
| Training (of those, 869 battles for validation) | 8,686 | 487,138 |
| Held out | 965 | 54,714 |

Kept battles by matchup (train / held out): Arceus v Alakazam 900 / 100, Arceus v Mewtwo 3,287 / 365, Mewtwo v Alakazam 3,599 / 400, Mewtwo v Rampardos 900 / 100. Both sides of each battle are logged, so each battle gives positions from both seats, with opposite labels.

The split holds out 10% of each matchup's kept battles, the ones with the lowest `blake2b("198/<run>/<battle_id>")`, and is frozen in [`split.json`](split.json). Validation is 10% of each matchup's training battles, drawn the same way with seed 1198.

Two limits of the tags. These runs counted only the fallbacks that log "using the fast sim" (the lookahead was too slow or failed). A dead engine, or no opponent Pokémon the sim could play, fell back silently, so a battle tagged clean can still hold a few of those decisions. The ratchet #196 fixed also made Mewtwo play more of a battle on the fast sim after a slow round. Battles where that happened are tagged fallback and left out, but Mewtwo's play in the clean battles is still pre-fix Mewtwo.

## Model and sweep

The input is the tiny policy's encoder (`agents/tinypolicy/encoder.py`, 1,282 numbers a position). The net embeds the token ids (species, item, ability, types, moves), lays them next to the numeric features and runs an MLP. Training is BCE against the deciding side's result, AdamW, batch 1,024, with validation log-loss checked every 100 steps (about a quarter of an epoch). It keeps the best check and stops after 8 checks without a better one. All six configs ran in one job, and the one with the best validation log-loss was scored once on the held-out battles.

A first job (one config, 128×128 with embeddings, lr 1e-3, two epochs) showed the net learning battles rather than positions. Validation log-loss was 0.680 after one epoch and 0.860 after two, while training loss fell from 0.45 to 0.26: each side's ~28 positions in a battle share one label, and the teams identify the battle. So the sweep tries ways to stop that instead of bigger nets: lower learning rate, dropout and weight decay, replacing ids with `<unknown>` during training (`iddrop`), and leaving the ids out (`numeric`). That job's checkpoint and held-out report are on the volume (`/checkpoints/value-net-v0/20261211T060328Z`). Its held-out numbers were not read and play no part here.


| config | parameters | best validation log-loss | at step (epoch) | steps run |
|---|---|---|---|---|
| `h128x2` | 554,001 | 0.5177 | 200 (0.47) | 1,000 |
| `h128x2-lr3e-4-d0.3-wd0.1` | 554,001 | 0.4994 | 300 (0.7) | 1,100 |
| `h256x2-iddrop0.5-d0.3` | 1,105,553 | 0.5001 | 400 (0.93) | 1,200 |
| `h256x2-iddrop0.9-d0.3` | 1,105,553 | 0.4790 | 1,800 (4.21) | 2,600 |
| `numeric-h256x2-d0.3` | 349,441 | 0.4548 | 800 (1.87) | 1,600 |
| `numeric-h64x2-d0.3` (chosen) | 75,073 | 0.4517 | 2,000 (4.67) | 2,800 |

Every net that saw the ids did worse than both nets that didn't. The chosen net has 75,073 parameters (two hidden layers of 64, dropout 0.3, weight decay 0.1, lr 3e-4) and reads only numeric features: HP, status, boosts, stats, move power and type effectiveness, hazards, Pokémon left and seen. [`report.json`](report.json) has every validation check.

## Modal spend

From `modal billing report --for today -r h --show-resources`, by app. Rates from `modal billing rates` on 2026-12-11: L4 $0.74 an hour, T4 $0.54, CPU $0.0473 a core an hour, memory $0.008 a GiB an hour. Both jobs asked for a T4 or an L4 and got an L4.

| Job | App | Projected before the run | Actual |
|---|---|---|---|
| First job (1 config, 2 epochs; wall 14.5 s in the function) | `ap-F6ISo7dYNJjNSb0dADb00d` | about $0.037 on an L4 for 150 s; at most $0.899 (the 3,600 s timeout) | **$0.0068**: L4 $0.0056, CPU $0.0007, memory $0.0005 |
| Sweep and held-out evaluation (6 configs; wall 53.6 s) | `ap-trtLS5e7ByacpM5qHjYhn4` | about $0.075 on an L4 for 300 s; at most $0.899 | **$0.0160**: L4 $0.0132, CPU $0.0017, memory $0.0011 |
| **Total** | | | **$0.0228** of the $14 cap |

The dataset on the volume (57 MB) costs about half a cent a month at $0.09 a GiB. The smoke runs from #199 ($0.0117) are not counted here. Each job ran under `timeout=3600`, `retries=0`, with no `min_containers` and no schedule; the entrypoint refuses to start a job whose timeout cost would take the spend past $14.

## Files

- `audit.md`, `audit.json`: the step 0 audit. `split.json`: the frozen held-out battles.
- `decision-audit.json`: the decision-change audit's summary (`agents/tinypolicy/value_audit.py`). Four decisions first failed on a bug in the audit (an empty batch for the net when every sim of a round ended the battle) and were rerun after the fix, so its `wall_seconds` (36) covers only that rerun; the full run took 815 s.
- `report.json`: the sweep (every validation check), the chosen config, and the held-out evaluation. It was rescored on a Mac from the job's saved predictions (`--rescore`) to add the comparison with the corrected leaf score. Every number both reports hold came out the same, to within 2e-15.
- On the `stockfish-data` volume, `/checkpoints/value-net-v0/20261211T060558Z/`: `value_net.pt` (304 KB), `heldout_predictions.npz` and the job's own `report.json`. The dataset is at `/value-net-v0/dataset.npz`.

## Reproduce

```bash
# Step 0, on the CPU (about 2.5 minutes with 3 workers): audit, split and encoded dataset
python -m agents.tinypolicy.value_data --decisions data/decisions \
    --out results/value-net-v0-2026-12-11 --dataset data/value-net-v0/dataset.npz --workers 3
modal volume put stockfish-data data/value-net-v0/dataset.npz /value-net-v0/dataset.npz
# Steps 1 and 2 on Modal; --spent is what #198's jobs have cost so far
modal run infra/modal_app.py::train --expected-s 300 --spent <dollars so far>
# Score saved predictions again, on the CPU
modal volume get stockfish-data /checkpoints/value-net-v0/20261211T060558Z .
python -m agents.tinypolicy.value_net --dataset data/value-net-v0/dataset.npz --out 20261211T060558Z --rescore
```

The split is read back from `split.json` when it exists, so a rebuild keeps the same held-out battles.

The decision-change audit, on the CPU (about 14 minutes on a 10-core Mac, 4 processes with 2 simulator processes each, with no other heavy run going):

```bash
SHOWDOWN_DIR=$PWD/.showdown python -m agents.tinypolicy.value_audit --decisions data/decisions \
    --checkpoint 20261211T060558Z/value_net.pt --work /tmp/value-audit --n 2000 --workers 4 \
    --out results/value-net-v0-2026-12-11/decision-audit.json
```
