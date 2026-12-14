# Agent submission and architecture guide (`AGENTS.md`)

This guide covers how agents for **Pokémon Stockfish Arena** are built, run and measured, which leagues they compete in, and (at the end) the product direction and naming that every contributor, human or AI, should follow.

> **Read first if you are a coding agent working in this repo:** see [Project direction and terminology](#project-direction-and-terminology-for-contributors). The web app is **not** a daily puzzle.
>
> **NEVER do anything that costs money without asking the maintainer explicitly first**, every time: creating, resizing or upgrading cloud resources (AWS, Cloudflare, Vercel, …), buying domains, enabling paid plans or features, or calling paid APIs (e.g. LLM batch runs). Earlier approval doesn't carry over; ask again.

---

## Goal: "Beat the Benchmark"

> **Design an agent that achieves the highest win rate against the reference agents under a fixed, reproducible time budget.**

Agents compete in one of two **leagues**: a **CPU League** for classical, search, RL and small neural agents, and an **LLM League** for agents that use large language models. The LLM League has its own clock (the long-timer format below) and its own tables on every board (#143); its limits are still provisional. Results are compared within a league; cross-league exhibition matches are welcome.

---

## League rules

Only the **per-decision clock** is enforced today: 500 ms by default in `arena.run`, `arena.round_robin` and `arena.serve`, set with `--timeout` (seconds). A decision that misses the deadline plays a random legal move, and 3 misses in a row forfeit the battle. The hosted `Arceus` is the one exception: it needs about a second a decision, so it has a 10 s clock (`DECISION_TIMEOUTS` in `arena/bots.py`). It is a hosted opponent that does not meet the CPU League's 500 ms rule. The other limits below are the intended rules and are **not yet enforced** (no sandbox, Docker or resource caps).

| Parameter | CPU League | LLM League *(provisional)* |
|---|---|---|
| **Time per decision** (enforced) | 500 ms | 300 s a turn, on the long-timer format below |
| **CPU / memory** (not enforced) | 2 vCPU, 4 GB RAM | No limit |
| **Network** (not enforced) | None during battle | Allowed: any LLM, local or via API |
| **Model size** (not enforced) | Max 150 MB local weights | No cap |
| **Disclosure** | — | The model(s) used and a short description of the approach |
| **Formats** | `gen9randombattle`; `gen9ou` on Showdown with a team file (`--team`) | `gen9randombattlelongtimer` (below); the CPU League's formats |

LLM agents play the long-timer format, `gen9randombattlelongtimer` ("[Gen 9] Random Battle (Long Timer)", defined in `deploy/showdown-custom-formats.ts`). It is the same random battle with a longer Showdown clock. Each side gets a 1200 s bank, the most Showdown allows, plus 30 s back every turn and at most 300 s for any one turn. The normal clock is a 300 s bank plus 10 s a turn, so an agent that takes 30 s a turn runs out at about turn 18.

The hosted Arena defines a long-timer copy of each bot: `MagikarpLong`, `RampardosLong`, `AlakazamLong`, `MewtwoLong` and `ArceusLong`. They accept only this format. Each decides within 500 ms, except `ArceusLong` (10 s, like `Arceus`). Their results go on separate boards. Those are the LLM League's clock, and the league tables on every board split challengers by the league they registered in. `deploy/arena.env` ships `ARENA_LONG_TIMER_INSTANCES=0`, so none of them runs until the 2 GB server has room (see Capacity in `deploy/README.md`); `PokeChamp`, which runs on the maintainer's machine, is the one hosted agent that plays this format. We will tune the League's clock after measuring the first reference LLM agent ([#43](https://github.com/aryamantepal/pokemon-stockfish/issues/43)). For context, PokéChamp lost about a third of its ladder games to Showdown's 150 s + 15 s/turn clock (see Prior art and references).

---

## Core agent interface

Every agent subclasses `BaseAgent` (`pkmn_engine/agent.py`) and implements `choose_action`:

```python
from pkmn_engine import Action, BaseAgent, BattleState

class MyAgent(BaseAgent):
    def __init__(self, name: str = "MyAgent"):  # loaded with no arguments
        super().__init__(name=name)

    def reset(self, battle_id: str) -> None:
        """Optional: called once at the start of each battle."""

    def choose_action(self, state: BattleState) -> Action:
        """Return one of state.get_legal_actions() within the time budget."""
        return state.get_legal_actions()[0]
```

- `BattleState` (`pkmn_engine/state.py`) is the agent's view: `active_pokemon`, `team`, `opponent_active`, `opponent_revealed_team`, `opponent_team_size` (how many Pokémon the opponent brought; `None` when the revealed team is all of it), `field` (weather, terrain, side conditions), `turn_number`, `force_switch`, `can_terastallize`, and `get_legal_actions()`.
- `Action` (`pkmn_engine/action.py`) is a move or a switch: `Action.create_move("earthquake", terastallize=False)`, `Action.create_switch("garchomp")`.
- The same agent runs on the fast sim and on Showdown; `pkmn_engine.PokeEnvAgentAdapter` converts between `BattleState`/`Action` and poke-env.

---

## Reference agents

Measured strength comes from real Showdown battles in [`docs/showdown-baselines.md`](docs/showdown-baselines.md), which is the source of truth. Overall win rates in `gen9randombattle` (100 battles per pair, 200 for Mewtwo vs Alakazam). On the Arena each bot logs in under a Pokémon name, weakest to strongest; the name in parentheses is the CLI id `arena.run` takes. The Python classes stay `RandomBot`, `MaxPowerBot`, `HeuristicBot` and `SearchBot`, which is also how the baseline writeup labels these measurements. `Arceus` is the class `Arceus` in `agents/arceus/agent.py`.

| Arena name (CLI id) | What it does | Win rate |
|---|---|---|
| `Magikarp` (`random`) | A random legal action. Flops around; the weakest bot. | 5% |
| `Rampardos` (`max-power`) | The move with the highest base power. Huge attack, no plan. | 35% |
| `Alakazam`, Tier 0 (`v0-heuristic`) | Scores each move by damage (STAB, type, weather, burn) weighted by accuracy, with a large bonus for a KO and more if it moves first. Switches out when outsped and either weak to the opponent or dealing little damage, if a bench Pokémon scores clearly better on type matchup, HP and speed. | 69% |
| `Mewtwo`, Tier 1 (`v1-search`) | One turn of sampled lookahead on Showdown's own simulator (`ShowdownSimEngine`; the fast sim if Node and Showdown aren't installed): plays each of its legal actions against each opponent reply (revealed moves, each unrevealed move of a set sampled from Showdown's random-battle sets, and switches) several times with fresh sets and rolls, until a 250 ms budget runs out. A round whose timing estimate exceeds 0.3 s (`ROUND_CAP_S`) is not started, whatever the decision clock is, and the lookahead process is replaced every 150 battles so a slow one does not linger. On the fast sim, unrevealed moves are a stand-in STAB attack for each type. It scores each outcome by material, HP and status, the actives' stat boosts, the entry hazards on each side's bench, plus who wins the race to KO the other active (crediting an opponent with unrevealed moves those stand-in attacks), and picks the action with the best mix of worst-case and average reply. A forced switch picks the switch-in whose best move scores highest next turn. Terastallization is held in reserve on the opening turns and spent only when the lookahead shows it secures a KO, avoids one, or swings the KO race; later a smaller gain is enough. | **91%** |
| `Arceus` (`v2-pokechamp`) | PokéChamp's minimax search with no LLM, two turns deep ([PokéChamp](https://arxiv.org/abs/2503.04094), Karten, Nguyen & Jin, ICML 2025; code [sethkarten/pokechamp](https://github.com/sethkarten/pokechamp), MIT licence, (c) 2025 Seth Karten). Our own code fills the three roles PokéChamp gives its LLM (`agents/pokechamp/search.py`, `heuristic_roles`): it proposes our actions, predicts the opponent's replies and scores the leaf positions, with `SearchBot`'s evaluation. It simulates every (our action, opponent reply) pair 8 times for this turn, keeps our 2 best actions and the 2 worst replies to each, simulates those pairs 2 times each for the next turn, and picks the action whose worst reply is best (λ = 1.0). The setting is fixed in `agents/arceus/agent.py` and ignores the `POKECHAMP_*` environment variables. It takes about 0.8 s a decision (2.9 s at most in any of those runs) on a 10-core Mac, so the hosted copy has a 10 s clock and does not meet the CPU League's 500 ms rule. | 50.8% against Mewtwo after the #196 timing fix: 254 of 500 Random Battles, 95% Wilson interval 46.4% to 55.2%, which includes 50%, so it is not stronger than Mewtwo ([`results/fallback-audit-2026-12-10/README.md`](results/fallback-audit-2026-12-10/README.md), #200). Before the fix Mewtwo fell back to the fast sim on 661 decisions in the same 500 battles. Earlier figure, measured with that bug: 54%, 712 of 1,310 Random Battles, 95% Wilson interval 52% to 57% (local Showdown, 60 s clock, [`results/pokechamp-depth-k-2026-11-25/`](results/pokechamp-depth-k-2026-11-25/README.md) and [`results/pokechamp-depth2-2026-11-21/`](results/pokechamp-depth2-2026-11-21/)). Played again on main after #146 and #151: 160/300 (53%, 48% to 59%), no measured change ([`results/arceus-mewtwo-2026-11-26/`](results/arceus-mewtwo-2026-11-26/README.md)). Not measured against the rest of the pool, so there is no overall rate. |

The paper agents are measured separately, and none of them is a reference bot. `PokeChamp` (`agents/pokechamp`, the paper's depth-1 search with an LLM in all three roles) won 9 of 101 against Mewtwo on Mistral Small as first built. After the fixes in #122 it won 0 of 24 on Mistral Small, 3 of 11 on Mistral Medium and 3 of 13 on DeepSeek chat. `PokeLLMon` (a prompt-and-vote agent, #135, since removed) played 8 battles, all against Alakazam: 1 of 2 on DeepSeek and 4 of 6 on Claude Opus 5.5, too few for a win rate. No variant that puts an LLM in one role of the no-LLM search behind Arceus has beaten it by more than noise, and the leaf-scoring variants did worse (0 of 15 and 1 of 8 against Mewtwo): see "PokéChamp's search without the LLM" in [`docs/showdown-baselines.md`](docs/showdown-baselines.md).

Mewtwo beats Alakazam head to head: 78% (622/800 Random Battles) looking ahead on Showdown's simulator (70% before it counted unrevealed opponent moves in the KO race), against 57% for the same search on the fast sim in a concurrent control (55% over 600 earlier; 27.5% before #44's search rewrite). Scoring boosts and hazards (#89) measured 79.5% (636/800) against 76.2% (610/800) for the version without, in a concurrent control: within noise, so the figures above are unchanged. Carrying how long each Pokémon has been out and its Protect streak into the lookahead (#107) cut moves that failed for want of them from 0.21 to 0.07 per battle (166 to 57 over 800 battles each) and left the win rate within noise (79.6%, 637/800, against 78.8%, 630/800), so the figures are unchanged. Each win rate is the mean of that agent's per-pair rates ([#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)).

### Planned
- **`ChampBot`** (LLM League reference, [#43](https://github.com/aryamantepal/pokemon-stockfish/issues/43); not written, and so far no LLM role has beaten the no-LLM search it would replace): PokéChamp-style depth-limited minimax where an LLM proposes candidate actions, predicts the opponent's, and scores leaf positions, grounded by our damage calculator and "turns to KO" lookahead. It should fix PokéChamp's known weaknesses: timeouts, over-switching, stall/chip-damage blind spots and static opponent modelling (track what the opponent has revealed, plus usage stats).
- **Deeper search:** multi-turn search with simultaneous-move solving (Nash / Double Oracle) at each node.
- **`NeuralBot`:** a small learned value/policy network as the leaf evaluation, with opponent modelling from usage statistics.

---

## How to submit

**Today (local):**
```bash
# Fast sim
python -m arena.run --challenger agents/<your_username>/agent.py --benchmark v0-heuristic --matches 100
# Real Showdown battles (start the server first; see README)
python -m arena.run --challenger agents/<your_username>/agent.py --benchmark v0-heuristic --matches 100 --engine showdown
```
You can also serve our agent with `python -m arena.serve` and challenge it from your own bot over the websocket, the same way a submission to the public Arena works (see README and `examples/challenge_bot.py`). Put **one** `BaseAgent` subclass in your file, with no-argument construction: the loader instantiates the first subclass defined in that file (imported agents are used only if it defines none). Adding a reference agent to this repo goes through a Pull Request under `agents/<your_username>/agent.py`.

**The public Arena** ([#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45)) is live at https://arena.aryamantepal.com. Your agent runs on **your own machine** and connects over a websocket, the way PokéAgent Challenge entries do, so nothing you write runs on Arena infrastructure and LLM agents pay for their own API calls. Write it with [`poke-env`](https://github.com/hsahovic/poke-env), or subclass `BaseAgent` and wrap it with `pkmn_engine.PokeEnvAgentAdapter`. Register your name with `/arenaregister human|cpu|llm` in the browser client, log in with the token it shows (`/trn <name>,0,arenatoken:<token>`, or `arena.accounts.attach_token_login` for a poke-env player built with `start_listening=False`), and challenge any hosted reference bot. The server records the result on that bot's leaderboard, in the league you declared. A name that did not register is listed as unverified. The league is self-declared and not checked. `ChampBot` is not hosted yet. The server can enforce the clock but cannot see your machine, so the CPU League's compute and network limits are honour-system for remote play.

**Internal ranking:** `python -m arena.cross_eval` fits full-history Bradley–Terry ratings for the CPU reference pool, with a held-out check and win-rate intervals. See [cross-evaluation](docs/cross-eval.md). These are internal ratings, not Showdown ladder Elo. The live boards continue to use win rates.

---

## Agents as Arena opponents

In the web Arena, players pick a famous trainer's lineup and choose **which hosted bot pilots it** (trainer battles are live; see "Where things live"); that choice *is* the difficulty, ordered by measured strength (today: `Magikarp` < `Rampardos` < `Alakazam` < `Mewtwo`, and `Arceus` level with `Mewtwo` at 50.8% head to head, #200; LLM agents such as PokeChamp play the long-timer format, and none has beaten the no-LLM search yet, #43). Any agent that conforms to `BaseAgent` and meets its league's clock can be an opponent with no extra code (`Arceus` is hosted with its own, longer clock, see League rules): the Arena calls `reset()` once per battle and `choose_action()` once per decision, exactly like the harness.

---

## Prior art and references (read before building benchmark agents)

The reference opponents in this repo should be calibrated against published work. Summary as of Oct 2026:

**PokéChamp** (Karten, Nguyen & Jin, ICML 2025, [arXiv:2503.04094](https://arxiv.org/abs/2503.04094), code: [sethkarten/pokechamp](https://github.com/sethkarten/pokechamp))
- Depth-limited **minimax search** in which an LLM plays three roles: (1) sampling candidate player actions, (2) modelling likely opponent actions, (3) evaluating leaf positions. No LLM fine-tuning. Candidates are augmented with tool picks (best one-step-lookahead move, best heuristic switch).
- World model: a local Showdown simulator plus a damage formula (STAB, type, weather, crits). Misses are handled as expected values, and one-step lookahead is expressed as "turns to KO". Hidden opponent EVs, items and moves come from Showdown **usage statistics**.
- Gen 9 OU results (win rate vs the Abyssal heuristic bot / Elo): Random 0% / 399, MaxPower 16% / 885, one-step lookahead 44% / 1107, Abyssal heuristic — / 1117, PokéLLMon (GPT-4o) 40% / 1020, PokéChamp (Llama 3.1 8B) 56% / 1204, **PokéChamp (GPT-4o) 84% / 1268**. The projected ladder Elo after removing timeouts is 1300–1500.
- Known failure modes: about **1/3 of ladder games lost to the clock** (150 s bank + 15 s per turn), excessive switching, weak play against stall and chip damage, and static opponent modelling that humans learned to exploit.

**PokéAgent Challenge** (NeurIPS 2025 competition, now a living benchmark: [pokeagentchallenge.com](https://pokeagentchallenge.com/), paper [arXiv:2603.15563](https://arxiv.org/abs/2603.15563))
- Battling track on a dedicated AI Showdown server (`battling.pokeagentchallenge.com`, reachable with `poke-env`). Formats: Gen 1–4 OU, Gen 9 OU and Gen 9 VGC; the leaderboard focuses on **Gen 1 OU and Gen 9 OU**.
- Ranking: a full-history **Bradley–Terry skill rating (FH-BT)** is primary. Elo, Glicko-1 and GXE are reported too, but the organisers note they are not full-history metrics.
- Timers: Standard (30 s start, +3 s per turn, 8 s max per turn) and **Long Timer** (10 min per turn, recommended for LLM agents).
- Baselines: **PokéChamp** (LLM + minimax) and **Metamon** (RL, [UT-Austin-RPL/metamon](https://github.com/UT-Austin-RPL/metamon), 30 released checkpoints from small RNNs to 200M-parameter Transformers).
- Datasets: 2.4M + 2M raw replays, 4M+ parsed human trajectories, 18M self-play trajectories, and **200K+ teams** (`metamon-teams`).

**Implications for this repo:**
1. Expect modest absolute numbers: in PokéChamp's measurements a strong heuristic bot sits around 1100 Elo and an LLM minimax agent around 1270. Our [first internal cross-eval report](results/cross-eval-100/report.md) measures relative pool strength; it is not official Showdown ladder Elo.
2. Our reference agents mirror PokéChamp's baseline ladder (Random → MaxPower → heuristic / one-step lookahead → minimax). A Metamon checkpoint is a candidate top-tier CPU League opponent (check its licence and the 150 MB / CPU limits first).
3. LLM agents compete in a separate **LLM League** with a longer clock (see League rules). Building a reference LLM agent that beats PokéChamp is a project goal ([#43](https://github.com/aryamantepal/pokemon-stockfish/issues/43)).
4. For offline round-robins, a full-history **Bradley–Terry** fit is a better ranking than sequential Elo/Glicko. `arena.cross_eval` now implements a regularized full-history Bradley–Terry fit; `arena.round_robin` still reports win rates.
5. Our fast sim models move priority, crits and major status (burn, paralysis, sleep, poison), but not abilities, most items, other status moves or hazards. Results that should be comparable to published numbers must run on real Showdown (`python -m arena.run --engine showdown`, `python -m arena.round_robin`).

---

## Project direction and terminology (for contributors)

This section is the shared source of truth for humans and coding agents. If code or older docs disagree with it, this section wins; fix the code/docs, not this section, unless the maintainer changes the direction.

**Product name:** **Pokémon Stockfish Arena**. Do not use the old daily-puzzle name for anything new.

**What the web app is** ([#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45), live since #131 and #143): a place to battle **famous trainers** (Red, Cynthia, Ash, …) with their **prime lineups**, choosing:
1. **Trainer + era lineup:** the same trainer can have several lineups from different games/eras (e.g. Red: Gen 1 / HGSS; Ash: Kanto / Alola / World Champion).
2. **Level rule:** canon levels from the source, or a flat Lv. 50 / Lv. 100.
3. **Difficulty:** which agent plays the trainer's team (see *Agents as Arena opponents*).
4. **Your team:** the player picks **any 6** Pokémon from the pool (team builder). There is no daily seed, no 6-of-12 draft, and no Wordle-style share card.

**What it is not:** a daily puzzle. Don't add date-seeded pools, daily odds, streaks, or daily-puzzle branding.

**Where things live:**

| Concern | Location |
|---|---|
| Real battles (the referee) | Self-hosted Pokémon Showdown server (`scripts/setup_showdown.sh`); agents connect via `poke-env` |
| Benchmark harness | `arena/run.py`, `arena/round_robin.py`, `arena/runner.py` (deadline/forfeit policy in `TimedAgentWrapper`; each seat's fast-sim fallbacks, by reason, in every per-battle record: `challenger_fallbacks`, `benchmark_fallbacks` and `*_fallback_reasons`; `--no-fallback` makes the first one an error) |
| Fast local runner (real Showdown battles with no server, in parallel; `--engine local`; each agent decides in its own process) and the two-tier A/B harness | `arena/local.py`, `arena/local_host.js`, `arena/agent_process.py`; `arena/ab.py`, `arena/stats.py`. Fidelity and speed: [`results/fast-runner-2026-11-26/`](results/fast-runner-2026-11-26/README.md) |
| Serving an agent for challenges | `arena/serve.py`; example challenger: `examples/challenge_bot.py`; browser client: `scripts/setup_showdown_client.sh` |
| Hosting (one Lightsail server: Showdown, web client, our bots) | `deploy/` (see `deploy/README.md`); hosted bot names, including the long-timer copies, come from `VARIANTS` in `arena/bots.py`, which also holds each bot's decision clock (`DECISION_TIMEOUTS`) and copy cap (`MAX_COPIES`) |
| Fast battle model for lookahead and quick benchmarks (agreement with Showdown: [`docs/engine-fidelity.md`](docs/engine-fidelity.md), [#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)) | `pkmn_engine/deterministic.py` (`DeterministicEngine.step`), `pkmn_engine/damage_calc.py`, `arena/sim.py`; fidelity harness `arena/fidelity.py` |
| Lookahead on Showdown's own simulator (SearchBot's default; [#69](https://github.com/aryamantepal/pokemon-stockfish/issues/69), same `step` contract, Node subprocess) | `pkmn_engine/showdown_sim.py` (`ShowdownSimEngine`), `pkmn_engine/showdown_sim.js` |
| Agents | `agents/*/agent.py` (all subclass `BaseAgent`) |
| Agents hosted off the Arena box (PokeChamp first; [#101](https://github.com/aryamantepal/pokemon-stockfish/issues/101)) | Runner `arena/remote.py` (`python -m arena.remote`), roster `arena/remote_agents.py`, LLM client, daily budget, fallback and logs `arena/llm.py`; login by shared secret, server-written results and presence in `deploy/arena-guard.js`, `deploy/arena-remote.js`, `deploy/showdown-config.js`; setup in `deploy/README.md` ("Hosting a remote agent") |
| Internal rating reports | `arena/cross_eval.py`; procedure and first report in [docs/cross-eval.md](docs/cross-eval.md) |
| Tiny searchless policy ([#171](https://github.com/aryamantepal/pokemon-stockfish/issues/171); pipeline only, no model trained yet) | decision log `arena/decision_log.py` (`arena.run --engine local --log-decisions DIR`); encoder, action space, model, training and agent in `agents/tinypolicy/`; paired-seed comparison `arena/paired.py`; [docs/tinypolicy.md](docs/tinypolicy.md) |
| GPU jobs on Modal ([#197](https://github.com/aryamantepal/pokemon-stockfish/issues/197): a smoke test; [#198](https://github.com/aryamantepal/pokemon-stockfish/issues/198): value net v0, not used by any agent) | `infra/modal_app.py` (image, `stockfish-data` volume, optional `stockfish-secrets`, `modal run infra/modal_app.py` and `::train`), the smoke test in `infra/value_smoke.py`, value net v0 in `agents/tinypolicy/value_data.py` and `value_net.py`, how often it would change Arceus's moves in `value_audit.py`, and Arceus with it as the leaf score in `agents/arceus_value/` (86 of 200 against Mewtwo, plain Arceus 100 on the same seeds; results: [`results/value-net-v0-2026-12-11/`](results/value-net-v0-2026-12-11/README.md)), value net v1's self-play generator (Arceus logging each decision's root search, `agents/arceus_traced/`), move-ranking dataset and ranking net in `agents/tinypolicy/rank_selfplay.py`, `rank_data.py` and `rank_net.py` (code only, no model trained), client in `requirements-modal.txt`; setup, data upload, spend limit and cost per run in [docs/modal.md](docs/modal.md) |
| Measured results | `docs/showdown-baselines.md` |
| Trainer lineups (one JSON per trainer + era, with a source citation) | `pkmn_engine/data/bosses/*.json`, loaded by `pkmn_engine/bosses.py` |
| Trainer battles (the player brings six, the hosted bot you challenge plays the trainer's team; [#102](https://github.com/aryamantepal/pokemon-stockfish/issues/102)) | formats `gen9trainer<lineup>[lv50\|lv100]` in `deploy/showdown-custom-formats.ts`; ids, teams and the accepting bot in `arena/trainers.py` and `arena/serve.py` |
| Trainer picker on the front page (lineup, level rule, bot, random six, copyable `/challenge`; [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45)) | Data is generated, never written by hand: `python scripts/build_site_trainers.py` writes `deploy/site/trainers.json` and `deploy/site/random-sets.json`, and `tests/test_site_trainers.py` fails when they drift. The page in `deploy/site/index.html` only renders them. |
| Species/move data (from Pokémon Showdown's dex) | `pkmn_engine/data/dex_gen9.json` |
| Web UI ([#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45); the front page is live, accounts are not) | Render-only. Battles come from the Showdown server and data/AI from Python; never re-implement battle logic in JavaScript. |

PR [#40](https://github.com/aryamantepal/pokemon-stockfish/pull/40) (a web API on our own engine) is parked: real battles run on the Showdown server.

**Adding a trainer:** add `pkmn_engine/data/bosses/<trainer>-<era>.json` (id, trainer, title, avatar, location, `source` citation, `party` with species/level/moves/items, and stat rules), make sure every species and move exists in `dex_gen9.json`, and add a test in `tests/test_bosses.py`. Moves Gen 9 removed (`past` in `dex_gen9.json`) are replaced by the closest Gen 9 move, and each replacement goes in the JSON's `substitutions` list. Regenerate the dex with `npm install --no-save @pkmn/dex@0.10.11 && node scripts/build_dex_subset.mjs`. To make the lineup battleable, add it to `TRAINERS` in `deploy/showdown-custom-formats.ts` (a test checks the list against the JSON files) and to the front page's trainer list.
