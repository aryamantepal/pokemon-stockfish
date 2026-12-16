# Pokémon Stockfish Arena

Pokémon battle agents, a benchmark harness that measures them, and a self-hosted Pokémon Showdown server where people and bots battle them.

**The Arena is live at https://arena.aryamantepal.com.** Play a bot in your browser, or build an agent and challenge the bots yourself. Paste this line into a coding agent (Claude Code, Codex, Cursor) and it builds one for you:

```text
Fetch and follow the instructions at https://arena.aryamantepal.com/prompt.md to build a Pokémon battle agent that challenges the bots on Pokémon Stockfish Arena.
```

## What is on the Arena

- **Browser play.** The front page opens Showdown's web client. Pick any free name, no password, and challenge a bot to `[Gen 9] Random Battle`.
- **Hosted bots,** weakest to strongest. Each name is the Pokémon the bot plays like, and the CLI id is what `arena.run` and `arena.serve` take.

  | Arena name | CLI id | What it does |
  |---|---|---|
  | `Magikarp` | `random` | A random legal action. |
  | `Rampardos` | `max-power` | The move with the highest base power. |
  | `Alakazam` | `v0-heuristic` | Scores damage, speed and KOs, and switches when it is outmatched. |
  | `Mewtwo` | `v1-search` | Looks ahead a turn on Showdown's own simulator. |
  | `Arceus` | `v2-pokechamp` | Looks two turns ahead: PokéChamp's minimax search with our heuristics in place of its LLM. |

  Measured win rates are in [`docs/showdown-baselines.md`](docs/showdown-baselines.md). Arceus takes about a second a decision, so the hosted Arceus has a 10 s clock instead of 500 ms and runs as one copy.
- **Several copies of each bot.** A Showdown name plays one battle at a time, so each bot except Arceus runs as `Name` and `Name2`. If one is busy, challenge the other. Games against either count together.
- **Long-timer copies** (`MagikarpLong`, `RampardosLong`, `AlakazamLong`, `MewtwoLong`, `ArceusLong`). They accept only `gen9randombattlelongtimer`, which gives a slow agent, such as one that calls an LLM every move, a 20 minute bank, 30 seconds back every turn and at most 300 seconds a turn. The bots still answer within 500 ms, except Arceus, which has 10 s. `deploy/arena.env` ships with none of them running (`ARENA_LONG_TIMER_INSTANCES=0`) until the 2 GB server has room; the names stay reserved.
- **gen9ou copies** (`MagikarpOU`, `RampardosOU`, `AlakazamOU`, `MewtwoOU`, `ArceusOU`). They accept only `gen9ou`: you bring your own team, and the bot plays a random team from `arena/teams/gen9ou/` (three teams, checked by Showdown's validator). Results go on a board of their own and are never mixed with Random Battle. The bots decide within 500 ms (Arceus, 10 s) with no say in team preview: poke-env picks their lead order. `deploy/arena.env` ships with none running (`ARENA_OU_INSTANCES=0`); the names stay reserved.
- **PokeChamp,** the paper's LLM agent on Mistral Small, runs on the maintainer's own machine and accepts the long-timer format and `gen9randombattle`. It shows as offline on its board whenever that machine is ([`deploy/README.md`](deploy/README.md), "Hosting a remote agent").
- **Leaderboards.** Every bot has its own board, with Human, CPU League and LLM League challengers ranked separately by win rate after 20 games, and unregistered names listed as unverified. Challengers with fewer games are listed as unranked, with how many more they need. Each board also lists everyone who has beaten the bot. Normal, long-timer and gen9ou games have separate boards ([#92](https://github.com/aryamantepal/pokemon-stockfish/pull/92), [#94](https://github.com/aryamantepal/pokemon-stockfish/pull/94)). A challenger registers its name with `/arenaregister` and declares its league. Nothing checks the league.
- **Replays and recent battles.** Every finished battle gets a replay page, and the front page lists the latest 20 battles with a watch link.

The hosting setup is in [`deploy/README.md`](deploy/README.md).

## How it fits together

```text
  You, in a browser ───────┐     ┌──────────────────────────┐
  (Showdown web client)    ├────►│ Pokémon Showdown server  │◄──── Our bots
  Your bot (poke-env, on   │     │ (self-hosted): the       │      (python -m arena.serve)
  your machine) ───────────┘     │ referee                  │
                                 └──────────────────────────┘
```

- **Referee:** a self-hosted [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) server plays every real battle with the full game rules.
- **Agents:** the reference bots in `agents/`. They connect to Showdown through [`poke-env`](https://github.com/hsahovic/poke-env).
- **Fast sim:** `pkmn_engine/deterministic.py` and `arena/sim.py` are a small, seeded battle model that agents use to look ahead and that runs quick local benchmarks. It is not the referee. It models move priority, crits and major status (burn, paralysis, sleep, poison), but not abilities, most items, other status moves or hazards; measured agreement with Showdown and the move to `ShowdownSimEngine` are in [`docs/engine-fidelity.md`](docs/engine-fidelity.md) (closed [#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)).

## Status

| Area | State |
|---|---|
| Reference agents: Random, MaxPower, Heuristic (v0), Search (v1) | Measured on Showdown: [`docs/showdown-baselines.md`](docs/showdown-baselines.md) |
| Arceus (`v2-pokechamp`): PokéChamp's search with no LLM, the hosted boss | Measured against Mewtwo only. After the Mewtwo timing fix ([#196](https://github.com/aryamantepal/pokemon-stockfish/pull/196), [#200](https://github.com/aryamantepal/pokemon-stockfish/issues/200)): `254 of 500 (50.8%, 95% Wilson 46.4% to 55.2%)`, so it is not stronger than Mewtwo ([`results/fallback-audit-2026-12-10/README.md`](results/fallback-audit-2026-12-10/README.md)). Earlier runs, which Mewtwo's timing bug pushed onto its fast-sim fallback, gave `712/1,310 (54%, 95% Wilson 52–57%)` ([`results/pokechamp-depth-k-2026-11-25/README.md`](results/pokechamp-depth-k-2026-11-25/README.md)), and `160` of `300`, `53.3% (47.7–58.9%)`, again after [#146](https://github.com/aryamantepal/pokemon-stockfish/pull/146) and [#151](https://github.com/aryamantepal/pokemon-stockfish/pull/151) ([`results/arceus-mewtwo-2026-11-26/README.md`](results/arceus-mewtwo-2026-11-26/README.md)). Not in the 500 ms cross-evaluation pool (hosted at 10 s); ArceusCPU is rated in [`docs/cross-eval.md`](docs/cross-eval.md). |
| ArceusCPU (`agents/arceus_cpu/`, `v2-pokechamp-cpu`): anytime depth 2 inside a 400 ms budget under the 500 ms clock | Built in [#148](https://github.com/aryamantepal/pokemon-stockfish/pull/148), [#166](https://github.com/aryamantepal/pokemon-stockfish/pull/166) and [#168](https://github.com/aryamantepal/pokemon-stockfish/pull/168). Against Mewtwo: `160 (53.3%), Wilson 95% 47.7% to 58.9%` with depth 2 finishing on `90.9%` and 0 timeouts ([`results/arceus-cpu-depth2-2026-12-04/README.md`](results/arceus-cpu-depth2-2026-12-04/README.md)); `53.3%` against `52.3%` for 10 s Arceus side by side (p = 0.81, [`results/arceus-cpu-vs-arceus-2026-12-05/README.md`](results/arceus-cpu-vs-arceus-2026-12-05/README.md)); `145 of 300 (48.3%), Wilson 95% 42.7% to 54.0%` with `92.1%` depth 2 on a quieter Mac ([`results/arceus-cpu-quiet-2026-12-06/README.md`](results/arceus-cpu-quiet-2026-12-06/README.md)). 2 vCPU host untested ([#145](https://github.com/aryamantepal/pokemon-stockfish/issues/145)); not in the cross-evaluation pool ([#181](https://github.com/aryamantepal/pokemon-stockfish/issues/181)). |
| Tiny searchless policy (`agents/tinypolicy/`, [`docs/tinypolicy.md`](docs/tinypolicy.md)): 2.1M-parameter BC policy (8.5 MB, no search, no LLM) | First BC run vs Mewtwo over 500 paired battles: `93 (18.6%)` (95% Wilson `15.4% to 22.2%`, 1.9 ms mean), matching Alakazam's `91 (18.2%)` (`15.1% to 21.8%`, McNemar p = 0.93; [`results/tinypolicy-bc-2026-12-06/README.md`](results/tinypolicy-bc-2026-12-06/README.md)). Open track in [#171](https://github.com/aryamantepal/pokemon-stockfish/issues/171); not in the cross-evaluation pool ([#181](https://github.com/aryamantepal/pokemon-stockfish/issues/181)). |
| Paper agent `agents/pokechamp` (LLM minimax) | Built and measured (closed [#43](https://github.com/aryamantepal/pokemon-stockfish/issues/43)); no LLM variant has beaten the no-LLM search (`0/15, 0%` with DeepSeek chat scoring leaves vs `57/100, 57%` with the heuristic; [`results/pokechamp-ablation-2026-11-20/README.md`](results/pokechamp-ablation-2026-11-20/README.md), [`docs/llm-leaf-failure.md`](docs/llm-leaf-failure.md), [`docs/showdown-baselines.md`](docs/showdown-baselines.md)). |
| Benchmark CLI on the fast sim, Showdown or local runner (`arena.run`, `arena.round_robin`, `arena.cross_eval`) | Done |
| Serve an agent on Showdown so humans and bots can challenge it (`arena.serve`) | Done |
| Public Arena: hosting, browser play, connect-your-bot, challenger accounts, per-bot leaderboards, replays | Live at https://arena.aryamantepal.com (closed [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45)) |
| Trainer lineups: eight in `pkmn_engine/data/bosses/` (Red twice, Blue, Lance, Cynthia, Steven, Leon, Geeta) | Battleable: a hosted bot plays the lineup against your own six, picked on the front page. Not on the leaderboards. |
| Remote hosting for an agent that runs on another machine (`arena.remote`) | Done, used by PokeChamp |

### Open issues
- [#46](https://github.com/aryamantepal/pokemon-stockfish/issues/46): Arena roadmap across agents, ratings and leagues.
- [#106](https://github.com/aryamantepal/pokemon-stockfish/issues/106): Post-training track using the Arena as an RL environment (synthetic data, SFT, GRPO, eval).
- [#140](https://github.com/aryamantepal/pokemon-stockfish/issues/140): Arceus v2: learned leaf value function and beliefs over hidden opponent sets.
- [#145](https://github.com/aryamantepal/pokemon-stockfish/issues/145): Arceus under the CPU League's 500 ms clock (2 vCPU host measurement and hosting decision).
- [#159](https://github.com/aryamantepal/pokemon-stockfish/issues/159): Decision-level eval suite for PokeChamp and other LLM agents.
- [#171](https://github.com/aryamantepal/pokemon-stockfish/issues/171): Tiny searchless neural policy track (<5M params, no search, no LLM).
- [#173](https://github.com/aryamantepal/pokemon-stockfish/issues/173): Our own Tera type is unknown to every agent until it Terastallizes.
- [#175](https://github.com/aryamantepal/pokemon-stockfish/issues/175): Arceus: solve each turn as a simultaneous-move game (Nash at the root) instead of worst case.
- [#176](https://github.com/aryamantepal/pokemon-stockfish/issues/176): Tiny policy: offline RL on decision logs (Metamon's recipe) against plain BC.
- [#177](https://github.com/aryamantepal/pokemon-stockfish/issues/177): Metamon as an opponent: licence, formats, size and first win rate.
- [#178](https://github.com/aryamantepal/pokemon-stockfish/issues/178): Tiny policy: PPO self-play against a population of checkpoints and bots.
- [#179](https://github.com/aryamantepal/pokemon-stockfish/issues/179): Porimon-style LLM agent: battle memory and damage-calc tool use (LLM League).
- [#181](https://github.com/aryamantepal/pokemon-stockfish/issues/181): Cross-eval: rate Arceus (CPU clock) and the tiny policy in the internal pool.

## Run it locally

For contributors. Node.js is needed for real battles.

```bash
pip install -r requirements.txt
python -m arena.run --challenger v0-heuristic --benchmark v1-search --matches 100 --seed 1
PYTHONPATH=. pytest -q
npm install --no-save fast-check   # once, for the JavaScript property tests
```

`tests/property` and `tests/formal` hold property tests, Z3 and CrossHair proofs, and model checks. `HYPOTHESIS_PROFILE=thorough` runs them deeper. [docs/invariants.md](docs/invariants.md) lists every bug and invariant and how each is checked.

`--challenger` and `--benchmark` take an agent name (`random`, `max-power`, `v0-heuristic`, `v1-search`, `v2-pokechamp`, `v2-pokechamp-cpu`) or a path to an agent file. The fast sim plays its own sample teams and rejects fixed-team formats such as `gen9ou` (use `--engine showdown`). `--timeout` sets the seconds per decision (default 0.5). Mewtwo (`v1-search`) looks ahead on Showdown's own simulator once `scripts/setup_showdown.sh` has run, which is much stronger, and on the fast sim otherwise. When Showdown's lookahead fails, `v2-pokechamp` (Arceus) and `agents/pokechamp_nollm` decide on the fast sim instead. The other `agents/pokechamp*` agents do not fall back. With Showdown installed and `--engine fast-sim` (the default), the sample teams' made-up species names make their lookahead raise an error, and the runner plays a random move, so run them with `--engine showdown`. Add `--replay-dir replays` to save each fast-sim battle as a Showdown replay you can open in a browser.

### Per-battle results and a decision dataset

`--results-jsonl results.jsonl` (either engine) writes one line per battle: the outcome for the challenger, turns, the challenger's mean and max decision latency, timeouts, random moves (the runner's stand-ins for a missed deadline, an exception or an illegal move), agent exceptions and `unplayed` (the challenger never chose an action, so the battle says nothing about it). Every line also carries the fast-sim fallbacks of each seat's own agent instance in that battle: `challenger_fallbacks` and `benchmark_fallbacks` (counts) and `challenger_fallback_reasons` and `benchmark_fallback_reasons` (counts by reason: `too_slow`, `engine_failed`, `engine_dead`, `no_known_opponent`, `no_showdown`). A lookahead agent (Mewtwo, Arceus, MCTSNoLLM) falls back when its Showdown simulator is too slow or fails, dies, has no opponent Pokémon to play, or is not installed (`no_showdown` counts every decision of the run). Agents with no lookahead write 0 and `{}`. The runners refuse to write a line without all four fields, and the scorecard, `arena.round_robin`, `arena.cross_eval` and `arena.ab` report them per seat and reason. `--no-fallback` (also on `arena.round_robin`, `arena.cross_eval` and `arena.ab`) turns the first fallback by either agent into an error that names the seat, battle and reason, and stops the run with exit code 2. For an LLM challenger it also has `llm_fallback` and its reason, and the battle's LLM calls, tokens and cost. The file is replaced at the start of each run. The scorecard then adds the battles that used an LLM fallback, the agent exceptions, and a **clean win rate** over the battles with none of those (and none unplayed), next to the raw win rate.

```json
{"battle_id": "battle-1", "format": "gen9randombattle", "challenger": "PokeChamp", "benchmark": "HeuristicBot-v0", "outcome": "win", "turns": 9, "latency_mean_ms": 8120.4, "latency_max_ms": 15210.7, "timeouts": 0, "random_moves": 0, "agent_exceptions": 0, "unplayed": false, "llm_fallback": false, "llm_fallback_reason": null, "llm_calls": 61, "llm_prompt_tokens": 52210, "llm_completion_tokens": 880, "llm_cost_usd": 0.0}
```

`PokeChampAgent` (and its variants) also write a `decision` line per decision into the battle's LLM log (`logs/llm/<date>/<battle>.jsonl`): the turn, the chosen action, the candidates with the search's value for each, the replies considered, whether it was a forced switch, and SearchBot's evaluation terms for the position. `scripts/export_decisions.py` joins those logs with a results file into a dataset, and `scripts/fit_evaluation.py` fits SearchBot's evaluation weights from outcomes, on that dataset or on free fast-sim self-play (`--selfplay 40`). Both scripts document their options in their docstrings.

### Real battles on Showdown
Set up the server once, then start it in another terminal:

```bash
scripts/setup_showdown.sh
(cd .showdown && node pokemon-showdown start --no-security)

python -m arena.run --challenger v0-heuristic --benchmark v1-search --engine showdown --matches 100
python -m arena.round_robin --matches 100
python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt
# a bot that plays gen9ou, with a random team from arena/teams/gen9ou/ for each battle
python -m arena.serve --agent v1-search --username MewtwoOU
```

### Fast local runner and A/B tests

`--engine local` plays the same real Showdown battles with no server and no websocket: Showdown's own simulator runs in a Node process, and each side's agent sees only the protocol lines and request that side would receive on a server. `--workers N` plays N battles at once (default: half the cores). Each worker runs the battle in a Python process and a Node process, and each agent, with its clock, in a Python process of its own, so one agent's work can't slow the other's clock. Each decision still runs against the wall clock, so more workers share the CPU and slow a search agent down: check the fallback counts and timeouts when you raise it, or pass `--no-fallback` to stop at the first one.

```bash
python -m arena.run --challenger v1-search --benchmark v0-heuristic --engine local --workers 4 --matches 300 --results-jsonl out.jsonl
```

It writes the same per-battle JSONL (with the same fallback fields) and takes the same `--team` files for fixed-team formats. The challenger is p1 in even-numbered battles and p2 in odd ones. `--seed` fixes the simulator's randomness (teams, rolls, speed ties), though agents with their own unseeded randomness still vary. Measured agreement with the server path and battles per hour: [`results/fast-runner-2026-11-26/`](results/fast-runner-2026-11-26/README.md).

`python -m arena.ab` runs a config experiment in two tiers (a 100-battle screen, then a fresh confirmation for challengers that were not clearly worse), with optional held-out opponents. It needs `--predict "..."`, which goes into the run folder's README before the first battle, next to the command, configs, commit and machine. The stopping rule is in the module docstring. A config is `NAME[=AGENT][:KEY=VAL,...]`:

```bash
python -m arena.ab --name depth3 --predict "depth 3 loses to depth 2 by 3 points or less" \
  --agent agents/pokechamp_nollm/agent.py --control "d2:POKECHAMP_DEPTH=2,POKECHAMP_TOPK=2" \
  --challenger "d3:POKECHAMP_DEPTH=3,POKECHAMP_TOPK=2,POKECHAMP_TOPK_REPLIES=1" \
  --opponent v1-search --timeout 60 --heldout v0-heuristic --heldout-battles 100
```

### Battle our agent locally

1. Start the Showdown server as above.
2. Serve an agent. It stays logged in and accepts any challenge:
   ```bash
   python -m arena.serve --agent v0-heuristic --username Alakazam
   ```
3. **As a human,** run `scripts/setup_showdown_client.sh serve`, which builds Showdown's web client once and serves it locally. Open http://localhost:8080/testclient-new.html?~~localhost:8000, choose any name, and challenge `Alakazam` to `[Gen 9] Random Battle`. The bot accepts only its own format and ignores challenges in other formats.
4. **As a bot,** your agent runs on your machine and challenges ours over the websocket:
   ```bash
   python examples/challenge_bot.py --opponent Alakazam --battles 3
   ```

Each battle uses the benchmark rules: a 500 ms deadline per decision (10 s for the hosted `Arceus`), and a forfeit after 3 timeouts in a row. Battles are played one at a time, and other challenges wait their turn. Showdown's battle timer is on, so an opponent who leaves loses after a few minutes and the next challenge goes ahead. `--timeout` changes our per-decision deadline (`arena.serve` takes it from `DECISION_TIMEOUTS` in `arena/bots.py` for a hosted name when you don't give one), but Showdown's battle timer still applies.

A slow agent can challenge in `gen9randombattlelongtimer` instead. `scripts/setup_showdown.sh` installs that format. Serve a bot in it with `--format gen9randombattlelongtimer`, or with a username such as `AlakazamLong`, which picks the format ([#93](https://github.com/aryamantepal/pokemon-stockfish/issues/93)).

## Write an agent

Subclass `BaseAgent` and return one of the legal actions:

```python
from pkmn_engine import Action, BaseAgent, BattleState

class MyAgent(BaseAgent):
    def __init__(self, name: str = "MyAgent"):
        super().__init__(name=name)

    def choose_action(self, state: BattleState) -> Action:
        return state.get_legal_actions()[0]
```

Test it with `python -m arena.run --challenger path/to/agent.py --benchmark v0-heuristic`. [AGENTS.md](AGENTS.md) describes the interface, the leagues and the reference agents.

## License

MIT License. See [`LICENSE`](LICENSE).

[`NOTICE.md`](NOTICE.md) lists third-party data, dependencies and the Pokémon trademark disclaimer. Pokémon Stockfish Arena is an unofficial, non-commercial fan project.

Internal cross-evaluation: see [the reproducible local rating command](docs/cross-eval.md). Ratings are internal to the reference pool, not Showdown ladder Elo.
