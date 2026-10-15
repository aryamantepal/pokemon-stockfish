# Agent Submission & Architecture Guide (`AGENTS.md`)

Welcome to **Pokémon Stockfish Arena**. This document describes how agents are structured, evaluated, and ranked, the rules governing competitive submissions, and (at the end) the product direction and naming that every contributor, human or AI, should follow.

> **Read first if you are a coding agent working in this repo:** see [Project Direction & Terminology](#-project-direction--terminology-for-contributors). The web app is **not** "Daily Red".

---

## 🎯 Competition Philosophy: "Beat the Benchmark"

Instead of building an unconstrained black-box model, the goal of this benchmark is:

> **Design an agent that achieves the highest win rate against the Benchmark Agent under strict, reproducible resource constraints.**

To keep comparisons fair, agents compete in one of two **leagues**, each with its own budget: a **CPU League** for classical, search, RL and small neural agents, and an **LLM League** for agents that use large language models (any model, local or via API). Results are only ranked against agents in the same league; cross-league exhibition matches are encouraged.

---

## ⚙️ Submission Rules & Constraints

| Parameter | CPU League | LLM League *(provisional)* |
|---|---|---|
| **Time per Action** (clock-enforced by the server) | 500 ms hard timeout | 60 s per decision |
| **CPU Budget** | 2 vCPU cores | No limit: anything on your machine |
| **Memory Budget** | 4 GB RAM | No limit |
| **Network Access** | Completely disabled during battle (`--network none`) | Allowed: use any LLM, local or via any API |
| **Model Size Cap** | Max 150 MB local weights (CPU/quantized) | No cap |
| **Disclosure** | — | Required for leaderboard entries: the model(s) used and a short description of the approach |
| **Format** | Gen 9 OU (Standard 6v6) / Gen 9 Random Battles / Arena trainer battles (famous trainers' lineups) | Same |

> ⚠️ **Timeout Policy:** If an agent exceeds its league's time budget on a turn, the battle harness defaults to a random legal move. Multiple consecutive timeouts result in a forfeit.
>
> The LLM League budget is provisional and will be tuned after the first reference LLM agent is measured. For context, PokéChamp lost about a third of its ladder games to Showdown's 150 s + 15 s/turn clock (see Prior Art).

---

## 🧠 Core Agent Interface

Every submitted agent must inherit from `BaseAgent` and implement `choose_action`:

```python
from abc import ABC, abstractmethod
from typing import Dict, Any

class Action:
    """Represents either a Move or a Switch action."""
    pass

class BattleState:
    """Read-only view of the current game state from the agent's perspective."""
    active_pokemon: Any
    team: list
    opponent_active: Any
    opponent_revealed_team: list
    field: Dict[str, Any]
    turn_number: int
    
    def get_legal_actions(self) -> list[Action]:
        """Returns all currently legal actions (moves, switches, terastallization)."""
        pass

class BaseAgent(ABC):
    def __init__(self, name: str):
        self.name = name

    def reset(self, battle_id: str):
        """Called at the start of a new battle to reset internal state or beliefs."""
        pass

    @abstractmethod
    def choose_action(self, state: BattleState) -> Action:
        """
        Evaluate the game state and return an Action within the allotted time.
        """
        pass
```

---

## 🏆 Benchmark Evolution Tiers

We maintain progressive versions of the reference engine so agents have clear milestones to surpass:

> **Expected ELO figures below are unvalidated targets**, not measurements. See *Prior Art & References* for published numbers.

### Tier 0: `HeuristicBot` (Rule-Based Baseline)
* **Mechanisms:** Type effectiveness matrices, base speed comparison, expected damage calculations, and KO-range greedy checks.
* **Switching Logic:** Switches out if current matchup is heavily disfavored (e.g. 4x weakness, wall matchup).
* **Expected ELO:** ~1300–1400

### Tier 1: `SearchBot` (Simultaneous-Move MCTS / Expectimax)
* **Mechanisms:** Lookahead search exploring turns ahead.
* **Simultaneous-Move Resolution:** Solves $2 \times 2$ or $N \times M$ matrix games at search nodes using Nash equilibrium approximations / Double Oracle algorithm.
* **Branching Factor Handling:** Prunes low-probability RNG events (critical hits, low-roll damage).
* **Expected ELO:** ~1600–1750

### Tier 2: `NeuralBot` (Learned Value & Policy Evaluator)
* **Mechanisms:** Compact neural network evaluating $P(\text{win} \mid \text{state})$ as the leaf evaluation function in search.
* **Opponent Modeling:** Bayesian belief tracker predicting unrevealed moves, items, and abilities based on usage statistics.
* **Expected ELO:** ~1900+

### LLM League reference: `ChampBot` (LLM-guided minimax, planned)
* **Mechanisms:** PokéChamp-style depth-limited minimax where an LLM proposes candidate actions, predicts opponent actions, and scores leaf positions, grounded by the engine's damage calculator and one-step "turns to KO" lookahead.
* **Goals:** beat PokéChamp's published results while staying inside the LLM League clock. Fix its known weaknesses: timeouts, over-switching, stall/chip-damage blind spots, and static opponent modelling (track beliefs as described in *Hidden Information* below, plus usage stats).
* **Target:** first measured against the CPU-League tiers on real Showdown (Gen 9 OU), then on the PokéAgent ladder.

---

## 🕵️ Hidden Information & Belief Tracking

In competitive Pokémon, the opponent's full team, movesets, EVs, and held items are concealed until revealed. Advanced agents are encouraged to maintain a **Bayesian Belief State**. The repo does not ship one yet; this is the suggested shape:

```python
class BeliefState:
    def __init__(self):
        # Probability distributions over possible items, movesets, abilities
        self.pokemon_beliefs = {}

    def update(self, observed_event: str):
        # e.g., opponent took Stealth Rock damage -> infer item != Heavy-Duty Boots
        # e.g., opponent outsped a 100 Base Speed mon -> infer speed EVs/Nature/Choice Scarf
        pass
```

---

## 📊 Leaderboard & Scoring

1. **Round-Robin Swiss Tournament:** Every submission plays $N$ matches against each benchmark tier and competitor bots.
2. **Metrics Tracked:**
   - **ELO Rating** (Glicko-2)
   - **Win Rate vs. Stockfish Baseline**
   - **Average Turn Time**
   - **Turn Efficiency** (Average turns to victory)

---

## 🎮 Your Agent as an Arena Opponent

In the web Arena, players pick a famous trainer's lineup and choose **which agent pilots it**; that choice *is* the difficulty. The benchmark tiers above double as the built-in opponents:

| Arena difficulty | Agent |
|---|---|
| Easy | `RandomBot` |
| Normal | `MaxPowerBot` |
| Hard | `HeuristicBot` (Tier 0) |
| Expert | `SearchBot` (Tier 1) |
| (future) | `NeuralBot` (Tier 2) and accepted community submissions |

An agent that conforms to `BaseAgent` and stays within the resource budget can be offered as an Arena opponent with no extra code: the Arena calls `reset()` once per battle and `choose_action()` once per decision, exactly like the benchmark harness.

---

## 📦 How to Submit

**Challenge the Arena (planned, primary path):** your agent runs on **your own machine** and connects to the Arena's Pokémon Showdown server over a websocket, the same way PokéAgent Challenge entries do. Nothing you write runs on Arena infrastructure, and LLM agents pay for their own API calls.

1. Write your agent with [`poke-env`](https://github.com/hsahovic/poke-env), or subclass `BaseAgent` and wrap it with `pkmn_engine.PokeEnvAgentAdapter`.
2. Point it at the Arena server (URL published at launch) and log in with your username.
3. Challenge `ChampBot` (or any reference bot). The server records the result and the leaderboard updates.

The server enforces the per-move clock for everyone. It cannot see your machine, so the CPU League's compute and no-network limits are honour-system for remote play (and enforced for agents run in this repo's harness). The LLM League has no compute or network limits, only the clock and the disclosure requirement.

**Local validation (works today):**
```bash
python -m arena.run --challenger agents/<your_username>/agent.py --benchmark v0-heuristic --matches 100
```
Adding a reference agent to this repo still goes through a Pull Request under `agents/<your_username>/agent.py`.

---

## 📚 Prior Art & References (read before building benchmark agents)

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
1. The "Expected ELO" figures in the Benchmark Evolution Tiers above are **unvalidated** and look optimistic next to the published numbers: a strong heuristic bot sits around 1100 Elo, and an LLM minimax agent around 1270. Treat them as aspirations until measured.
2. Our tiers already mirror PokéChamp's baseline ladder (Random → MaxPower → one-step lookahead / heuristic → minimax). A **PokéChamp-style minimax with a heuristic (non-LLM) evaluator** is the natural next reference agent. A Metamon checkpoint is a candidate top-tier opponent (check its licence and the 150 MB / CPU limits first).
3. ~~The 500 ms / no-network budget excludes LLM agents.~~ **Decided:** LLM agents compete in a separate **LLM League** with a longer clock (see Submission Rules). Building a reference LLM agent that beats PokéChamp is a project goal.
4. For offline round-robins, a full-history **Bradley–Terry** fit is a better ranking than sequential Elo/Glicko. There is no rating code yet; round-robins report win rates.
5. Our fast sim does not yet model abilities, most items, status moves, priority, crits or hazards. Results that should be comparable to published numbers must run on real Showdown (`python -m arena.run --engine showdown`).

---

## 🧭 Project Direction & Terminology (for contributors)

This section is the shared source of truth for humans and coding agents. If code or older docs disagree with it, this section wins; fix the code/docs, not this section, unless the maintainer changes the direction.

**Product name:** **Pokémon Stockfish Arena**. Do not use "Daily Red" for anything new.

**What the web app is:** a place to battle **famous trainers** (Red, Cynthia, Ash, …) with their **prime lineups**, choosing:
1. **Trainer + era lineup:** the same trainer can have several lineups from different games/eras (e.g. Red: Gen 1 / HGSS; Ash: Kanto / Alola / World Champion).
2. **Level rule:** canon levels from the source, or a flat Lv. 50 / Lv. 100.
3. **Difficulty:** which opponent agent plays the trainer's team (table above).
4. **Your team:** the player picks **any 6** Pokémon from the pool (team builder). There is no daily seed, no 6-of-12 draft, and no Wordle-style share card.

**What it is not:** a daily puzzle. Don't add date-seeded pools, daily odds, streaks, or "Daily Red" branding.

**Where things live:**

| Concern | Location |
|---|---|
| Trainer lineups (one JSON per trainer + era, with a source citation) | `pkmn_engine/data/bosses/*.json`, loaded by `pkmn_engine/bosses.py` |
| Species/move data (from Pokémon Showdown's dex) | `pkmn_engine/data/dex_gen9.json` |
| Real battles (the referee) | Self-hosted Pokémon Showdown server; bots connect via `poke-env` |
| Fast internal battle model for search (validated against Showdown) | `pkmn_engine/deterministic.py` (`DeterministicEngine.step`) and `arena/sim.py` |
| Opponent agents | `agents/*/agent.py` (all subclass `BaseAgent`) |
| Web UI | `web/`: render-only. Battles come from the Showdown server and data/AI from Python; never re-implement battle logic in JavaScript. |

**Legacy names still in the code** (being replaced; don't extend them): `pkmn_engine/daily.py`, `arena/daily_odds.py`, `arena.run --vs-red`, and the "Daily Red" copy in `web/`. PR [#40](https://github.com/aryamantepal/pokemon-stockfish/pull/40) (a web API on our own engine) is parked: real battles will run on the Showdown server.

**Adding a trainer:** add `pkmn_engine/data/bosses/<trainer>-<era>.json` (id, trainer, title, avatar, location, `source` citation, `party` with species/level/moves/items, and stat rules), make sure every species and move exists in `dex_gen9.json`, and add a test in `tests/test_bosses.py`.
