# Reference Agent Design: the "Stockfish" behind Champion Red

> Status: **proposal** · Tracking issue: #32 · Consumers: Daily Red (#30), the benchmark arena, and every challenger agent

This document describes what a strong Pokémon battle agent looks like today and how we build one under this repository's rules (AGENTS.md):

- **500 ms per decision**
- **2 vCPU, 4 GB RAM**
- **no network** during a battle
- **at most 150 MB** of model weights

It starts from what has actually won, then makes concrete choices for this repo.

---

## 1. What the state of the art says

### 1.1 The NeurIPS 2025 PokéAgent Challenge

The [PokéAgent Challenge](https://arxiv.org/abs/2603.15563) ran a Gen 1 OU and a Gen 9 OU battling track. It drew more than 100 teams across its battling and speedrunning tracks.

- **Winners:**
  - **Foul Play** (search) won Gen 9 OU, 50–14 in the finals.
  - **PA-Agent** (offline RL) won Gen 1 OU.
- **Qualifiers:** 13 of 16 qualifying spots went to teams extending the public Metamon RL baselines.
- **The organizers' cross-track conclusion:** *"RL and search methods outperform LLM approaches. In battling, the top participants all used RL or MCTS rather than LLM reasoning."*
  - The paper calls out LLM failure modes such as "panic behavior": compounding mistakes after a small error.
  - It also finds that battling skill is nearly orthogonal to standard LLM benchmarks.

### 1.2 Foul Play: the search champion

From its write-up in the challenge paper (Appendix E.1.2), the [foul-play](https://github.com/pmariglia/foul-play) source, and the [poke-engine](https://github.com/pmariglia/poke-engine) source:

| Component | What it does |
|---|---|
| Simulator | **poke-engine**, written in Rust. States apply and revert *instructions* instead of being copied. **Damage-roll grouping** clusters the 16 rolls × crit outcomes by whether they KO, instead of branching on all 32. |
| Search | **Root-parallel MCTS with DUCT** (Decoupled UCT): at each node, each player independently picks its own action by UCB1 over its own statistics. This is the standard simultaneous-move adaptation. Chance outcomes are sampled. |
| Leaf value | **No rollouts.** Leaves score `sigmoid(eval(state) − eval(root))`, where `eval` is a hand-tuned linear function (`src/genx/evaluate.rs`). Example weights: alive +30, HP fraction ×100, attack/speed boost +30 per stage, burn −25, toxic −30, Stealth Rock −10, Sticky Web −25, substitute +75, using Tera −75. |
| Depth | Moving from expectiminimax (≈5 turns, exhaustive) to MCTS gave 10+ turns on promising lines, with only 2–3 turns on bad ones. |
| Hidden info | Per-species **set datasets** from Smogon usage stats, forum teams and replays. Each turn it **samples N likely opponent worlds**, searches each in parallel, and **sums root visit shares weighted by each world's probability** (`fp/search/main.py`). It samples twice as many worlds while the opponent has revealed few moves. |
| Inference | It narrows sets using game evidence (`fp/battle/inference.py`): **speed order** gives speed ranges and Choice Scarf; **damage taken** constrains stats and items; **status-move use** rules out Assault Vest; **hazard damage** rules out Heavy-Duty Boots; **weather duration** reveals rocks. |
| Move choice | **A mixed strategy:** it samples among every action whose aggregated share is at least 75% of the best one's. It does not take the argmax. |
| Budget | 100 ms per sampled world by default. Results: 90%+ GXE in Gen 9 Random Battles (peak rating 2341) and 80%+ GXE in Gen 9 OU (peak 1879). |

### 1.3 Metamon: search-free offline RL

[Grigsby et al., RLC 2025](https://arxiv.org/abs/2504.04395) and [metamon](https://github.com/UT-Austin-RPL/metamon) trained transformers (up to 200M parameters) on millions of Showdown replays. They first rebuild each replay from a single player's point of view. Training then goes from imitation learning, to offline RL, to fine-tuning on self-play.

The agents select moves **without any explicit search**:

- They reached the top 10% of active ladder players, with a GXE of 41–58% (Gens 1–4).
- They drew with Foul Play in Gens 3–4 and beat it in Gens 1–2.
- The later **Kakuna** (142M) and **Abra** (57M) checkpoints are the challenge's public Gen 9 OU baselines.

Lesson: learned priors capture "how people actually play" in a way hand-written heuristics don't. They are strongest where search is shallow, i.e. long games with a lot of hidden information.

### 1.4 PokéChamp: LLM-guided minimax

[Karten et al., ICML 2025](https://arxiv.org/abs/2503.04094) use an LLM for three parts of a minimax search: proposing actions, modeling the opponent, and estimating values. A damage calculator supplies the one-step lookahead. With GPT-4o it beat PokéLLMon 76% and the best heuristic bot 84%, for a projected Elo of 1300–1500.

It works under Showdown's 15 s/turn timer with network access. Neither is available to us, and §1.1 shows search and RL specialists ahead of it.

### 1.5 Simultaneous-move search theory

Pokémon turns are simultaneous, so the right object is a matrix game at every node, not a minimax tree.

- **What wins in practice:** across Tron and nine other simultaneous-move games, **Decoupled UCT performs best in practice** despite lacking convergence guarantees ([Lanctot et al. 2013](https://dke.maastrichtuniversity.nl/m.winands/documents/sm-tron-bnaic2013.pdf); [CIG 2014](https://cris.maastrichtuniversity.nl/portal/en/publications/monte-carlo-tree-search-variants-for-simultaneous-move-games(5e4c8118-4db7-49bf-b12d-d16ee90fe167).html)).
- **What converges in theory:** selection rules based on regret minimization (Regret Matching, Exp3) **provably converge to an approximate Nash equilibrium** ([Lisý et al., NeurIPS 2013](https://proceedings.neurips.cc/paper/2013/hash/1579779b98ce9edb98dd85606f2c119d-Abstract.html)).
- **Our choice:** DUCT is the default; regret matching is an upgrade path for the root, where exploitability matters most.

### 1.6 Takeaways

1. **The simulator is the agent's ceiling.** Every strong agent searches over a faithful, fast model of the rules.
2. **Belief tracking is half the game.** Predicting sets and narrowing them from evidence is what Foul Play's authors call "critical."
3. **DUCT-MCTS plus a good static evaluation beats deeper exhaustive search.** No rollouts are needed.
4. **Mixed strategies, not argmax.** A deterministic agent can be exploited in a simultaneous-move game.
5. **Learned priors are the next step,** not a replacement for search under our CPU budget.
6. **LLMs belong offline,** if anywhere. They cannot run inside 500 ms with no network.

---

## 2. Where this repo is today

| Piece | State | Gap |
|---|---|---|
| `pkmn_engine/deterministic.py`, `arena/sim.py` | Damage formula, STAB, types, Tera, speed order | No status moves, items, abilities, priority, hazards, crits or secondary effects. Roughly 10% of real mechanics. Search on this model learns the wrong game. |
| `agents/v1_search` | 1-ply minimax over `DeterministicEngine` | Depth 1, a pure (deterministic) strategy, assumes perfect information. |
| `pkmn_engine/belief.py` | Interface placeholder | No set data and no likelihood updates. |
| `BattleState` | Active and team HP, moves, types, boosts | Missing volatiles, side conditions per side, revealed-vs-hidden flags, and request IDs. |
| Daily Red browser Red | A greedy JS heuristic | Not an agent at all (#30). |

---

## 3. Architecture

```
                 ┌──────────────────────── authoritative game ────────────────────────┐
                 │  Pokémon Showdown simulator (node pokemon-showdown simulate-battle) │
                 │  → |protocol| stream → replays (#28), 3DS UI (#27), BattleState      │
                 └─────────────▲───────────────────────────────┬───────────────────────┘
                               │ choice ("move 2", "switch 4")  │ request JSON + protocol
┌──────────────────────────────┴───────────────────────────────▼───────────────────────┐
│ Agent (BaseAgent.choose_action, ≤ 500 ms, 2 cores)                                    │
│                                                                                       │
│  ① Observation  ── protocol history → own state (exact) + opponent public state        │
│  ② Belief       ── P(opponent sets | evidence): set priors × inference filters         │
│  ③ Sampler      ── K determinized worlds ~ belief (K grows with uncertainty)            │
│  ④ Search       ── per world: DUCT-MCTS on poke-engine, chance sampled, no rollouts    │
│                    leaf = sigmoid(eval(s) − eval(root));  eval = hand-tuned → learned │
│  ⑤ Aggregate    ── Σ_worlds P(world) · root visit share                                │
│  ⑥ Policy       ── sample among actions ≥ 75 % of best (temperature = difficulty)      │
│  ⑦ Safety net   ── anytime: always holds a legal answer; heuristic fallback at 450 ms  │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

### 3.1 Rules engine: two engines, two jobs

**Authoritative game: the Pokémon Showdown simulator.** We run the real simulator headless with `pokemon-showdown simulate-battle` (stdin/stdout, documented in Showdown's `COMMANDLINE.md` and `sim/README.md`) from Python as a subprocess, with no server and no network.

- It is ground truth for both the arena and Daily Red.
- It emits the same protocol our replays and 3DS UI already consume, so a browser battle, an arena match and a replay are literally the same log.
- It also makes our hand-written engine's divergence (#29) and the web/backend mismatch (#30) go away.

**Search model: poke-engine** (MIT, Rust, Python bindings).

- It is the engine the Gen 9 OU champion searches with, and it gives us damage-roll grouping and instruction-based state without building our own.
- PyPI ships it as a source distribution (sdist), so the arena image needs a Rust toolchain at build time. Generation is a compile-time feature.
- Foul Play itself is GPL-3. We **learn from its design but do not copy its code** into this MIT repo. We may run it as an *external opponent process* for evaluation.

**`pkmn_engine/` stays** as a lightweight, dependency-free sim for unit tests and the fast-sim CLI mode. No reference agent should depend on its simplifications.

**Conformance:** a test suite replays Showdown battle logs through poke-engine and reports how often they diverge, for example a different HP after a known move. The search is only as good as this number.

### 3.2 Observation and interface

Real Showdown agents see a *request* (own team, legal choices) plus the protocol history. We adopt that as the source of truth, which also keeps challenger agents portable to real Showdown:

- `BattleState` becomes a derived convenience view. It gains volatiles, both sides' conditions, `revealed` flags per opponent move/item/ability, and the raw request.
- `choose_action` is unchanged, so existing agents keep working.

### 3.3 Belief state

`P(set_i | evidence)` for each opponent Pokémon, where a set is (moves, item, ability, Tera type, stat spread).

**Priors, bundled offline because there is no network in battle:**

- **Daily Red:** the human's team is 6 of the day's **12 public candidates with fixed sets**. The belief is just which 6 were picked and in what order: C(12,6) = 924 subsets, pruned on every reveal. That is **near-perfect information**. Search will be very strong here early on, which is exactly what makes "a hard Red" achievable.
- **Random Battles:** the per-species set lists Showdown itself uses.
- **OU:** a Smogon usage-stats snapshot plus a teams dataset, refreshed monthly by a script.

**Likelihood filters,** each a function `(set, observed event) → keep / weight`:

- **speed order** → speed range, Choice Scarf
- **damage dealt or taken** → attack/defense spread, Choice Band, Life Orb, Assault Vest
- **moves revealed** → moveset; a status move rules out Assault Vest; locked moves imply a Choice item
- **hazard and weather side effects** → Heavy-Duty Boots, weather rocks
- **items and abilities revealed** → exact

**Fairness rule:** the agent may know only what a human player could see. Daily Red's server must never pass the human's draft to the agent before team preview, or to it at all.

### 3.4 Search: determinized DUCT-MCTS

- **Budget:** a 500 ms hard limit, split as about 50 ms for observation and belief, 380 ms for search and 70 ms of safety margin.
  - With 2 cores: 2 processes × 2 worlds × about 95 ms, or 2 × 4 × 45 ms when uncertainty is high.
  - The time controller is internal. `TimedAgentWrapper` cannot pre-empt (#29), so search must stop itself.
- **Per world:**
  - DUCT selection with UCB1.
  - Chance nodes are sampled through poke-engine's grouped outcomes.
  - Expansion is one node per iteration.
  - The leaf value is the sigmoid-normalized static evaluation (§1.2).
- **Aggregation:** the probability-weighted sum of root visit shares across worlds.
- **Known limitations, accepted for now:**
  - Determinization suffers from strategy fusion: it acts as if it will know the opponent's hidden set later.
  - DUCT has no Nash guarantee.
  - The paths forward are information-set MCTS and regret matching at the root. These are only worth adding once evaluation shows they're the bottleneck.

### 3.5 Evaluation function

- **v1:** port the feature set in §1.2 (material, HP, boosts, status, hazards, screens, Tera spent), with weights tuned by self-play using CMA-ES or simple coordinate ascent against a fixed opponent pool.
- **v2:** a learned value head (§3.7).

### 3.6 Move selection and difficulty

- Aggregate the policy over worlds, then sample among actions ≥ τ·best, with τ = 0.75 by default.
  - Humans who play Red every day *will* learn and exploit a deterministic bot. Mixing is a defense, not just a nicety.
- **Daily Red difficulty** has two knobs: search time and τ. "Really difficult" is a high budget with τ near 0.85.
  - The daily odds are computed by simulating this same agent against a draft bot. Because the real simulator has real RNG, this also fixes the 0%/100% odds bug (#29).

### 3.7 Learned components (Tier 2, after the search agent is solid)

- **Policy/value network:** trained first on the Metamon/PokéChamp replay datasets (imitation, then offline RL), then on search self-play, distilling MCTS visit counts and outcomes as in AlphaZero.
- **Uses:**
  - as a PUCT prior at the root and shallow nodes
  - as the value at a limited number of leaves
- **CPU reality check:**
  - A 57M-parameter transformer costs on the order of tens of ms per forward pass on 2 vCPU, so it cannot evaluate every leaf.
  - The 150 MB cap allows roughly 70M parameters in fp16, or about 140M with int8 quantization.
  - Start small (10–30M) and measure.
- **No LLM** in the decision path. If used at all, it is offline, for example to generate set or strategy priors.

### 3.8 Modeling human opponents (Daily Red)

- DUCT treats the opponent as an adversary choosing by UCB. Humans aren't Nash.
- With players' consent, log anonymized Daily Red decisions and fit a human-move prior: for example, how often humans click the super-effective move or double-switch.
- Use it as the *opponent's* prior inside search, **blended** with DUCT so the agent exploits common habits without becoming exploitable.

---

## 4. Evaluation protocol

| Item | Choice |
|---|---|
| Opponent pool | `random`, `max-power`, `v0-heuristic`, `v1-search`, and each new tier. External opponents: **Foul Play** and **Metamon** checkpoints run as separate processes via the local Showdown sim or server. |
| Formats | Daily Red (fixed boss team vs drafted pools over many dates), Gen 9 Random Battles, Gen 9 OU with a fixed team set |
| Sample size | ≥ 400 games per pairing for about ±5 pp at 95% (Wilson interval). Swap sides each game and fix the RNG seeds so runs are reproducible. |
| Ratings | Bradley–Terry over the full battle history (the challenge's primary metric), plus Glicko-1 and GXE for familiarity |
| Budget compliance | Latency p50 and p99 per decision, and the count of turns over 500 ms. Zero timeouts is a release gate. |
| Ablations | Number of worlds, per-world time, τ, evaluation weights, belief on vs off |

Pass gate for the new reference tier: **≥ 90% vs `v1-search`** and **≥ 60% vs `v0`** on Daily Red, with no timeouts. A competitive result vs Foul Play is the long-term target.

---

## 5. Milestones

Each one becomes an issue and a PR:

1. **Showdown sim harness:** `arena/showdown_sim.py` drives `simulate-battle`. The arena and replays run on it, and the fast-sim stays for tests.
2. **poke-engine adapter:** convert observations into poke-engine state strings, plus a conformance suite against Showdown logs.
3. **Belief v2:** set data (the Daily Red pool first, then random-battle sets) and the likelihood filters from §3.3.
4. **`v2-mcts` agent:** determinized DUCT-MCTS with a time controller and mixed policy, meeting the §4 gate.
5. **Server-backed Daily Red (#30):** the browser plays the Showdown sim against `v2-mcts`. The daily odds come from the same agent.
6. **Learned prior and value (Tier 2):** imitation learning on public datasets, then search-distillation self-play.
7. **Human modeling:** opt-in Daily Red decision logs feed an opponent prior.

## 6. Decisions and open questions

**Decided:**
- **Boss teams are canonical game data.** "Red" is the HGSS Mt. Silver team, transcribed from the [pret/pokeheartgold](https://github.com/pret/pokeheartgold) decompilation. It has **Lapras, not Espeon**; Espeon is from the GSC/Crystal team, which ships as `red-crystal`.
- **Bosses rotate through a registry** (`pkmn_engine/bosses.py`, `pkmn_engine/data/bosses/*.json`, #34). Cynthia, Ash's teams and others are added as data files.
  - Each file cites its source.
  - Ash's teams are anime-only, with no game data, so they need a documented convention for levels and movesets.
- **Canonical teams run under Gen 9 rules.** Every move on both Red teams exists unchanged in Gen 9, and one rule set and one compiled poke-engine can serve every champion, including Ash's Gen 8 Pokémon. The data still records each team's source generation.

**Open:**
- **Balance.** Canonical Red is level 80–88 with untrained stats (IV 30, 0 EVs), about 1,100 total stats per Pokémon. The Daily Red draft is level 100 with trained stats, about 1,500. In the fast sim, even a random-move player beats him 19 of 24 times. Options:
  - **(a)** Scale the *draft* to the boss's level, the way your team is in the real game. This keeps the boss canonical.
  - **(b)** Keep canonical species, moves and items, but give the boss level 100 and perfect stats.
  - **(c)** Leave stats alone and let the agent supply all the difficulty.
- **Consent and storage** for Daily Red decision logs (§3.8).

## Sources

- [The PokéAgent Challenge: Competitive and Long-Context Learning at Scale](https://arxiv.org/abs/2603.15563): results, winner methodologies (Appendix E), and cross-track insights
- [PokéChamp: an Expert-level Minimax Language Agent](https://arxiv.org/abs/2503.04094) (ICML 2025)
- [Human-Level Competitive Pokémon via Scalable Offline RL with Transformers](https://arxiv.org/abs/2504.04395) (RLC 2025) · [metamon](https://github.com/UT-Austin-RPL/metamon)
- [pmariglia/foul-play](https://github.com/pmariglia/foul-play) (GPL-3) · [pmariglia/poke-engine](https://github.com/pmariglia/poke-engine) (MIT): `fp/search/main.py`, `fp/battle/inference.py`, `src/mcts.rs`, `src/genx/evaluate.rs`
- [Monte Carlo Tree Search for Simultaneous Move Games: A Case Study in the Game of Tron](https://dke.maastrichtuniversity.nl/m.winands/documents/sm-tron-bnaic2013.pdf) · [MCTS Variants for Simultaneous Move Games](https://cris.maastrichtuniversity.nl/portal/en/publications/monte-carlo-tree-search-variants-for-simultaneous-move-games(5e4c8118-4db7-49bf-b12d-d16ee90fe167).html) · [Convergence of MCTS in Simultaneous Move Games](https://proceedings.neurips.cc/paper/2013/hash/1579779b98ce9edb98dd85606f2c119d-Abstract.html)
- [smogon/pokemon-showdown `COMMANDLINE.md`](https://github.com/smogon/pokemon-showdown/blob/master/COMMANDLINE.md): headless `simulate-battle`
