# Internal cross-evaluation

Start the pinned local Showdown server with `scripts/setup_showdown.sh`, then
`cd .showdown && node pokemon-showdown start --no-security`.
From the repository root run:

```sh
python -m arena.cross_eval --out results/my-cross-eval
```

This runs the four CPU references in both challenge directions: 25 games per
directed pair for fitting, followed by five held-out games per directed pair.
Pass `--agents` (names or paths, as in `arena.round_robin`) to rate a custom
pool under the same harness:

```sh
python -m arena.cross_eval \
  --agents random max-power v0-heuristic v1-search agents/arceus_cpu/agent.py agents/tinypolicy/agent.py \
  --out results/my-cross-eval
```

The later block never changes the fitted ratings. The output directory must be
new, preventing accidental overwrites. No paid APIs or human ladder are used.

### Fairness rule

Every agent in the cross-evaluation pool runs under the same CPU League decision
deadline: **0.5 s** (`arena.bots.DEFAULT_TIMEOUT`). Agents whose hosted clock is
longer (`Arceus` / `v2-pokechamp` at 10 s in `arena.bots.DECISION_TIMEOUTS`) do
not qualify and are rejected by `arena.cross_eval`; use
`agents/arceus_cpu/agent.py` (anytime depth-2 search inside 500 ms) instead.
`metadata.json` and `report.md` record each agent's deadline, decision count,
deadline misses and miss rate, forfeit losses, and fast-sim lookahead fallbacks,
and flag any agent whose miss rate exceeds 2%.

`report.md` includes format, per-agent deadlines, source SHAs, game counts,
win-rate matrices with Wilson 95% intervals, and loss accounting (including
decision counts, miss rates, and lookahead fallbacks).
`battles.jsonl` records outcomes, per-side deadline misses, forfeits, and
fast-sim fallbacks (`challenger_fallbacks`, `benchmark_fallbacks` and their
`*_fallback_reasons`, read from each seat's own agent instance), battle IDs and local replay paths. `ratings.csv` records
cumulative full-history fits after each training block. `metadata.json` records
run settings and aggregate per-agent decision/timeout/fallback counts
(`agent_fallback_reasons` splits them by reason). `--no-fallback` stops the run
at the first fast-sim fallback. Watchdog
stalls abort the run with partial artifacts rather than treating uncompleted
games as draws.

The fit is Bradley–Terry MAP with independent unit Gaussian priors on natural-log
strengths, centered at 1000 and scaled by 400/log(10). The prior prevents infinite
ratings for undefeated agents. These are **internal-cross-eval** ratings, not
Showdown ladder Elo, PokéChamp WHR results, or human percentiles. Draws count as
half wins in the fit; win-rate intervals count actual wins only. Intervals assume
independent games and do not establish rating stability; repeat larger runs to
assess stability. Timeout losses remain in the fit.

The seed controls pair ordering only. Showdown challenge teams and battle rolls,
agent randomness and wall-clock timing are not deterministically seeded. Saved
protocols and pinned source versions support auditing, not bit-identical reruns.
The watchdog is a harness limit, separate from the per-decision deadline; no
Showdown ladder timer is claimed. This command intentionally supports only the
CPU reference pool; LLM controls and OU/team experiments remain future work.

## First report

[The 360-game report](../results/cross-eval-100/report.md) includes 300 fitting
and 60 held-out battles on the pinned Showdown commit. All games completed;
no decision misses, forfeits or watchdog stalls were recorded. The run log
records one automatic fast-simulator lookahead fallback; Showdown refereed every
battle. The held-out sample is small (10 games per unordered pair), so its
intervals are wide and this first run does not establish rating stability.

Artifacts: [battle results](../results/cross-eval-100/battles.jsonl),
[rating history](../results/cross-eval-100/ratings.csv),
[metadata](../results/cross-eval-100/metadata.json), and
[run log](../results/cross-eval-100/run.log). Each battle result points to its
saved replay under `replays/`.

## Six-agent report (ArceusCPU and TinyPolicy)

[The 600-game report](../results/cross-eval-2026-12-08/report.md) adds
`agents/arceus_cpu/agent.py` (CPU-clock Arceus) and `agents/tinypolicy/agent.py`
(searchless BC policy) to the four CPU references under the shared 0.5 s clock,
on the same pinned Showdown commit:

```sh
python3 -m arena.cross_eval \
  --agents random max-power v0-heuristic v1-search agents/arceus_cpu/agent.py agents/tinypolicy/agent.py \
  --matches 15 --held-out 5 \
  --out results/cross-eval-2026-12-08
```

With six agents (30 directed pairs vs 12 for four agents), `--matches 15 --held-out 5`
runs 450 fitting games (30 per unordered pair) and 150 held-out games (10 per
unordered pair) to stay within the single-host CPU budget while keeping the same
held-out block size as the first report; wider Wilson 95% intervals on each pair
reflect `n = 30` instead of `n = 50`.

Because `/checkpoints/` is gitignored, `TinyPolicy` used a freshly trained local
BC checkpoint (`checkpoints/tinypolicy/best.pt`, trained on 450 newly recorded
Mewtwo battles / 22,295 `SearchBot-v1` decisions via `agents.tinypolicy.train`,
reaching 49.1% held-out top-1 agreement vs 18.0% random at epoch 3 — smaller
than the 3,000-battle / 150k-decision run in
[`results/tinypolicy-bc-2026-12-06/`](../results/tinypolicy-bc-2026-12-06/README.md)).

Fitted internal ratings (mean 1000): `v1-search` **1361.9**,
`agents/arceus_cpu/agent.py` **1270.5**, `v0-heuristic` **1135.4**,
`agents/tinypolicy/agent.py` **995.3**, `max-power` **802.7**, `random` **434.2**.
Every agent stayed below the 2% deadline-miss threshold: `ArceusCPU` had 94 misses
in 5,059 decisions (1.86%, 2 forfeit losses in held-out, 0 fast-sim fallbacks),
`v1-search` had 5 misses in 4,761 decisions (0.11%, 910 fast-sim fallbacks), and
the other four agents had 0 misses and 0 fallbacks. All 600 battles completed
with 0 watchdog stalls.

The 10 s hosted boss `Arceus` (`v2-pokechamp`, measured at 50.8% vs Mewtwo after the
#196 timing fix, an interval that includes 50%; see the
[README Arceus status row](../README.md#status)) remains outside this 500 ms
pool under the fairness rule above.

Artifacts: [battle results](../results/cross-eval-2026-12-08/battles.jsonl),
[rating history](../results/cross-eval-2026-12-08/ratings.csv),
[metadata](../results/cross-eval-2026-12-08/metadata.json), and
[run log](../results/cross-eval-2026-12-08/run.log), with all 600 replays under
`replays/`.
