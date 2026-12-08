# Mewtwo with a Nash root: slightly worse, not shipped (#175)

Mewtwo (`SearchBot`) scores each action as half its worst reply and half its average reply. `SearchBotNash` (`agents/v1_search_nash/agent.py`) fills the same matrix of mean outcomes, solves it for the opponent's Nash strategy with the solver from #188 (`agents/arceus/nash.py`), and scores each action by its expected outcome against that strategy. Ties inside our own Nash support go to the action our strategy weights most. Budget, Tera cost and forced switches are unchanged.

It did not help. Mewtwo stays as it is, and `SearchBotNash` is kept only as a loadable file for later experiments.

## Result

1,000 battles per arm against Mewtwo (`v1-search`), `--engine local`, seed 175500, so both arms played the same teams and rolls; 2 workers per arm, both arms run at the same time, `LANGFUSE_HOST=` empty.

| Arm | Wins | Mean decision | Slowest decision | Timeouts | Battles with a Tera | Tera on turns 1–2 |
|---|---|---|---|---|---|---|
| Nash root | 505/1000 (50.5%) | 229 ms | 358 ms | 0 | 898 | 132 |
| Mewtwo (control, the mirror) | 541/1000 (54.1%) | 230 ms | 324 ms | 0 | 989 | 214 |

Nash minus control: −3.6 points (95% −7.7 to +0.5), 204 battles won only by Nash and 240 only by the control, McNemar p = 0.097.

- The difference is not significant, but it points the wrong way, so the Nash root does not ship.
- The Nash arm terastallizes less and later. Its action values are the expected outcome against the opponent's equilibrium mix, which flattens the gaps the Tera cost is compared against. Some of the loss may come from this and not from the root itself.
- The control is Mewtwo against itself and wins 54.1%, not 50%: the challenger seat seems to have a small edge in the local runner. Both arms sit in that seat, so the paired comparison is unaffected.
- Mewtwo's lookahead fell back to the fast sim on 2 decisions in the Nash arm and 14 in the control.
- Load average was about 2 at the start and 17 at the end (other work on the machine). Both arms ran together, so they saw the same load.

## With #188

Together with the Arceus result in [`results/arceus-nash-2026-12-07/`](../arceus-nash-2026-12-07/README.md) (no gain at depth 2, p = 0.66), solving the root as a simultaneous-move game has not helped either search bot. Double Oracle (item 4 of #175) extends the same idea and was not tried.

## Reproduce

```sh
LANGFUSE_HOST= python -m arena.run --challenger agents/v1_search_nash/agent.py --benchmark v1-search --engine local --workers 2 --matches 1000 --seed 175500 --results-jsonl results/mewtwo-nash-2026-12-08/nash.jsonl
LANGFUSE_HOST= python -m arena.run --challenger v1-search --benchmark v1-search --engine local --workers 2 --matches 1000 --seed 175500 --results-jsonl results/mewtwo-nash-2026-12-08/control.jsonl
PYTHONPATH=$PWD python -m arena.paired results/mewtwo-nash-2026-12-08/nash.jsonl results/mewtwo-nash-2026-12-08/control.jsonl
```
