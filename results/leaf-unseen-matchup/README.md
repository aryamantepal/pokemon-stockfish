# Leaf value: our team's matchup against unseen opponent Pokémon (#140)

Verdict: **fails the bar.** `ArceusUnseen` won 265 of 500 against Mewtwo and plain Arceus won 253 of 500 on the same seeds: +2.4 points, 95% interval -2.9 to +7.7, McNemar p = 0.42. The bar, set before the run, was at least +3 points with p < 0.05.

## Idea

#202 and #209 found that most of the value net's offline edge came from counting the opponent's unseen Pokémon. In the search that count shifts every leaf of a decision by the same amount, because the search only plays the opponent's revealed Pokémon, so it cannot change the move. This agent adds a term that differs between leaves.

Before each decision it draws 40 Pokémon the opponent might still be hiding, from Showdown's Gen 9 Random Battle table (`agents/arceus_unseen/species_table.json`, built by `scripts/build_unseen_table.js`), leaving out every species the opponent has shown. Each candidate attacks with the three strongest attacks of one random role of its species, at that species' random-battle level and stats. For each of our Pokémon and each candidate it works out, at full health, how many hits each needs to KO the other (`damage_calc`) and who is faster. At a leaf each of our Pokémon is re-scored with the HP and paralysis it has there, each candidate is credited with our best answer among the Pokémon still standing (-1 to 1), and the term is

    unseen * mean over candidates of (best answer)

where `unseen` is how many opponent Pokémon have not been shown. A leaf that faints or cripples our answer to the likely threats scores lower. The leaf score is Arceus's plus `0.3 * term`. The setup costs about 4.5 ms a decision and each leaf about 50 µs. Search, settings and clock are Arceus's (`ArceusUnseen` overrides only `_search`; no shared code changed).

How it differs from the earlier attempts: #202 and #209 learned a leaf value, #211 learned which moves get the deeper search, #213 and #214 improved the opponent's sets. This one keeps SearchBot's evaluation and adds one hand-built term about the unseen part of the opponent's team.

## Choosing the coefficient (offline, not seed 216600)

`scripts/fit_unseen_coefficient.py` reads our own logged Arceus decisions against Mewtwo (`data/decisions/arceus-mewtwo`, seed 190000, not committed; 800 battles, 26,277 positions). It regresses the battle outcome on SearchBot's evaluation of the position, the unseen count, and `unseen * mean best answer`, and reports the term's weight in evaluation points (its logistic coefficient over the evaluation's).

- The term adds nothing at the root. Held-out log loss with the term was 0.5558, against 0.5518 for evaluation plus the unseen count alone (`offline-fit.txt`). The all-battles coefficient was 0.000. The two halves gave -0.39 and +0.46, and the bootstrap over battles gave 2.5% -0.31, median -0.01, 97.5% +0.28.
- Four other forms of the term (worst answer, downside only, share of candidates answered, worst quartile) were no better, on the 20,124 positions with an unseen Pokémon (`offline-variants.txt`, `offline_variants.py`). Each had higher held-out loss than evaluation plus the count.

The offline data therefore predicts no gain. A weight of 0 would be Arceus, so I used 0.3, about the top of the bootstrap interval, so the battle run tests the idea with some effect rather than none. That is a choice, not something the fit supports. A root-position regression is also a weak test of a term meant to change the choice between leaves of one search.

## Battles

`arena.run --engine local --seed 216600 --timeout 10 --workers 2 --matches 500` against `v1-search`. Treatment is `agents/arceus_unseen/agent.py` at the commit in `commit.txt` (a later commit only added type annotations, flagged by `tests/formal/test_mypy_baseline.py`). Control is plain Arceus (`--challenger v2-pokechamp`), run once by the coordinator at commit 9fbabf2 (`control-commit.txt`), the same base as this branch.

| | ArceusUnseen | Arceus (control) |
|---|---|---|
| Wins | 265 / 500 (53.0%) | 253 / 500 (50.6%) |
| Wilson 95% | 48.6% to 57.3% | 46.2% to 55.0% |
| Arceus-side fallbacks | 0 | 0 |
| Arceus-side timeouts, random moves, exceptions | 0, 0, 0 | 0, 0, 0 |
| Mewtwo fallbacks (decisions, in battles) | 281 in 90 (264 `too_slow`, 17 `no_known_opponent`) | 341 in 121 (319 `too_slow`, 22 `no_known_opponent`) |
| Decision latency, mean / max | 778 ms / 3,844 ms | 750 ms / 4,367 ms |
| Mean battle length | 28.4 turns | 28.3 turns |
| Load average (1 min), mean / min / max over the arm | 48.9 / 16.3 / 95.7 | 49.9 / 3.9 / 96.2 |

Paired by battle number (`summary.json`, `paired.out`):

| | Battles | Treatment minus control | 95% interval | Treatment won, control lost | Reverse | McNemar p |
|---|---|---|---|---|---|---|
| All | 500 | +2.4 points | -2.9 to +7.7 | 99 | 87 | 0.42 |
| Seeds where neither arm's Mewtwo fell back | 314 | +7.0 points (173 vs 151 of 314) | +0.1 to +13.9 | 72 | 50 | 0.057 |

Both arms ran with the machine at about five times its core count in load, from the other experiments and the control running at once. Mewtwo fell back to the fast sim in 18% of battles of the treatment arm and 24% of the control, so a fifth of the seeds played against a weaker Mewtwo, and not the same ones in both arms. The 314-battle row drops every seed where either arm's Mewtwo fell back (no battle had a timeout, an exception or an Arceus-side fallback, so dropping those too changes nothing). It was not the pre-set analysis and it passes neither the +3 nor the p < 0.05 test. It is a subset chosen after seeing the load, and I would not read it as evidence for the idea. The run does not rule out a gain of about 2 to 3 points, nor a loss of the same size.

## Verdict

Fail on the pre-set bar: +2.4 points, p = 0.42. Together with the offline fit (the term has no predictive value beyond evaluation plus the unseen count), the evidence is that this leaf term does not help. It does no harm to the clock (+28 ms mean latency under heavy load).

## Files

- `agents/arceus_unseen/agent.py`, `species_table.json`: the agent and its table.
- `scripts/build_unseen_table.js`, `scripts/fit_unseen_coefficient.py`: table builder and coefficient fit.
- `tests/test_arceus_unseen.py`: loads with Arceus's settings, a zero coefficient leaves the leaf score as Arceus's, the term fades with no unseen Pokémon and ignores revealed species, it falls when we lose Pokémon and depends on which we keep, and a failing engine falls back to the fast sim.
- `treatment.jsonl`, `control.jsonl`, `treatment.out`, `load-samples.txt`, `control-load-samples.txt`, `summary.json`, `paired.out`, `summarize.py` (adapted from `results/oracle-sets/summarize.py` on branch `oracle-set-test`), `run.sh`, `smoke.jsonl` (10-battle smoke run on seed 216601).
