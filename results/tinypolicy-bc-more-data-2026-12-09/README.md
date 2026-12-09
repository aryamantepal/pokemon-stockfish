# Tiny policy: plain behaviour cloning on 24,000 battles, Mewtwo teacher and Mewtwo plus Arceus (part of #171)

The 2.1M-parameter policy retrained on last night's teacher data, then each model played 500 battles against Mewtwo on the paired seeds of the earlier runs (seed base 173000), next to the current best plain BC checkpoint. Main at `3390e66` plus this branch, 2026-12-09.

## Result

More data did not move the win rate. Held-out agreement with Mewtwo rose by about a point, and the three models are level against Mewtwo.

| challenger vs Mewtwo (500 battles, seed 173000) | wins | 95% Wilson | minus current best (paired) | McNemar p |
|---|---|---|---|---|
| Current best (`tinypolicy-full-bc`, 15,000 battles), played again today | 151 (30.2%) | 26.3% to 34.4% | | |
| A: Mewtwo teacher only, 22,652 battles | 149 (29.8%) | 26.0% to 34.0% | -0.4 (-5.4 to +4.6) | 0.94 |
| B: Mewtwo and Arceus as teachers, 24,000 battles | 155 (31.0%) | 27.1% to 35.2% | +0.8 (-4.3 to +5.9) | 0.82 |

B minus A: +1.2 points (-4.1 to +6.5), p = 0.71. No model clearly beats the old best, so none was played against Alakazam.

The current best won 171 of 500 (34.2%) on these same seeds on 2026-12-08 and 151 today, with the same checkpoint. Paired, today's run is 4.0 points lower (-8.9 to +0.9, p = 0.125). The runs differ in worker count (1 then, 4 now) and in Mewtwo's and the policy's sampling, so battles on one seed do not replay identically. That 4-point gap is the noise floor of a 500-battle run on one seed set: the earlier README's 34.2% was probably a good draw, and every difference above is inside it. The offline-RL README's gaps of 5 to 7 points below 34.2% are partly this noise too, though `filter` (-7.4, p = 0.006) is well outside it.

Every arm ran one at a time on 4 workers with a load average of 5 to 6 (`load-*.txt`). Mewtwo fell back to the fast sim in no battle of any run, and the policy had no timeouts or fallbacks (1.8 ms a decision as the runner measures it).

## Held-out agreement

Whole battles are held out by a hash (10%), so the held-out set grows with the data. Dropout 0.3, weight decay 0.3, 10 epochs, lr 3e-4, batch 256, seed 0: the recipe of the current best.

| model | training decisions | held-out decisions | held-out top-1 on its own held-out set |
|---|---|---|---|
| Current best | 806,178 | 92,086 | 65.4% |
| A | 996,437 | 113,402 (Mewtwo) | 65.9% |
| B | 1,134,689 | 129,991 (113,402 Mewtwo and 16,589 Arceus) | 65.1% |

B's number is lower only because its held-out set holds Arceus's decisions, which are harder to copy. On the same 113,402 held-out Mewtwo decisions (A's set; the 21,316 from the new battles are new to all three models):

| model | all 113,402 | old battles (92,086) | new battles (21,316) | Arceus held-out decisions (16,589) |
|---|---|---|---|---|
| Current best | 65.1% | 65.4% | 63.8% | 51.6% |
| A | 65.9% | 66.1% | 64.9% | 51.8% |
| B | 66.9% | 67.0% | 66.1% | 53.4% |

So B copies Mewtwo about 1 point better than A, and A about 0.8 better than the old best. That did not show up in win rate. Random legal choice scores 17.8%. Per-epoch numbers are in `train-A.out` and `train-B.out`.

## Data

Both sides were logged on the local runner with 3 workers. All of it is under `data/decisions/` (git ignores it).

| run | battles | winner | Mewtwo decisions used | Arceus decisions used | own Tera type |
|---|---|---|---|---|---|
| `mewtwo-self`, `mewtwo-self2`, `mewtwo-alakazam` (the old set) | 15,000 | | 898,264 | | unknown |
| `arceus-mewtwo` | 4,000 | Arceus 2,071 | 117,773 | 128,390 | unknown (ran before #191) |
| `mewtwo-alakazam2` | 3,000 | Mewtwo 2,474 | 74,488 | | known |
| `mewtwo-rampardos` | 1,000 | Mewtwo 977 | 19,314 | | known |
| `arceus-alakazam` | 1,000 | Arceus 772 | | 26,451 | known |

**Own-Tera split.** Our own Tera type was `<unknown>` in the encoder until #191. 1,016,037 of A's 1,109,839 decisions (92%) come from before it, and 93,802 (8%) from after it. A and B therefore still mostly learn without it, and the 8% with known types are mixed in with no flag. Arceus's decisions have it in 26,451 of 154,841 lines (17%). Mewtwo's own decisions do not depend on it, but a policy that sees the type at play time and was trained mostly without it could differ from one trained with it. The three post-#191 sets are too small here to separate.

**Fallbacks.** In 348 of the 4,000 `arceus-mewtwo` battles Mewtwo fell back to the fast sim (7,670 decisions). All Mewtwo decisions from those 348 battles (10,761 lines) are dropped, so the Mewtwo rows above come from clean battles only. Arceus had no fallbacks and keeps its rows from those battles. The other three runs had none. For this, `python -m agents.tinypolicy.train` got `--drop-fallbacks DATA=RESULTS`, which reads `challenger_fallbacks` and `benchmark_fallbacks` from the run's `--results-jsonl` and drops that side's decisions in each battle that fell back (test: `test_drop_fallbacks_leaves_out_one_side_of_a_battle`). Agent names in the logs: `SearchBot-v1` (Mewtwo), `Arceus`, `HeuristicBot-v0` (Alakazam, not used).

## What it says

- Adding 7,652 battles with Mewtwo decisions (24% more Mewtwo decisions) and then Arceus as a second teacher gave +1 to +2 points of agreement and no measurable change in win rate against Mewtwo. The jump from 3,000 to 15,000 battles (6 times the decisions) was worth 15 points; the next 24% is worth nothing we can see at 500 battles. Behaviour cloning looks saturated near 65 to 67% agreement and 30 to 34% against Mewtwo with this model and recipe.
- A 500-battle run on one seed set has a noise floor of about 4 points (the same checkpoint scored 34.2% and 30.2%). A difference of 1 point could not be seen with fewer than several thousand paired battles, and the data effect, if any, is under that.
- Arceus as a teacher did not hurt Mewtwo cloning and the model copies Arceus about as well as the old best does (53% against 52%), so Arceus's different play style is not what is limiting the policy.
- What this does not settle: whether the unknown own Tera type matters (only 8% of the data has it), and whether a larger model uses more data better. Both are cheap to test next.

## Reproducing

```bash
export LANGFUSE_HOST=
# encode the new runs once (Mewtwo's fallback battles dropped) and join them to the old cache mewtwo-v3.npz
PYTHONPATH=. python results/tinypolicy-bc-more-data-2026-12-09/build-caches.py   # writes new-0612.npz, more-A.npz, more-B.npz
python -m agents.tinypolicy.train --data data/decisions/mewtwo-self --cache data/decisions/more-A.npz \
    --out checkpoints/tinypolicy-more-A --epochs 10 --dropout 0.3 --weight-decay 0.3 --device mps --threads 2
# B: the same with more-B.npz and --out checkpoints/tinypolicy-more-B
sh results/tinypolicy-bc-more-data-2026-12-09/run-evals.sh   # three 500-battle runs on 4 workers
R=results/tinypolicy-bc-more-data-2026-12-09
python -m arena.paired $R/A-vs-mewtwo.jsonl $R/best-vs-mewtwo.jsonl
```

Files here: `build-caches.py`, `*-vs-mewtwo.jsonl` and `.out` (battles), `paired.txt`, `train-A.out`, `train-B.out`, `load-*.txt`, `run-evals.sh`. Checkpoints and data stay out of git.
