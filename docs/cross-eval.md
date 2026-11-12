# Internal cross-evaluation

Start the pinned local Showdown server with `scripts/setup_showdown.sh`, then
`cd .showdown && node pokemon-showdown start --no-security`.
From the repository root run:

```sh
python -m arena.cross_eval --out results/my-cross-eval
```

This runs the four CPU references in both challenge directions: 25 games per
directed pair for fitting, followed by five held-out games per directed pair.
The later block never changes the fitted ratings. The output directory must be
new, preventing accidental overwrites. No paid APIs or human ladder are used.

`report.md` includes format, decision deadline, source SHAs, game counts,
win-rate matrices with Wilson 95% intervals, and loss accounting.
`battles.jsonl` records outcomes, per-side deadline misses and forfeits, battle IDs
and local replay paths. `ratings.csv` records cumulative full-history fits after
each training block. `metadata.json` records run settings. Watchdog stalls abort
the run with partial artifacts rather than treating uncompleted games as draws.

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
