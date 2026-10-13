# Pokémon Stockfish & Daily Red 🔴

> An open-source Pokémon Showdown engine benchmark, competition platform, and daily puzzle challenge.

Pokémon is an imperfect-information, simultaneous-turn, stochastic game with massive state complexity (abilities, items, switching, predictions). **Pokémon Stockfish** aims to be the reference evaluation engine and competition benchmark for Pokémon Showdown AI, paired with **Daily Red**, a daily browser-based challenge mode where players and bots face iconic champions under deterministic daily conditions.

---

## 🏗️ System Architecture

```text
                     ┌────────────────────────────────┐
                     │   Core Pokémon Engine / Bot    │
                     │  (Search + Damage Calc + Sim)  │
                     └───────────────┬────────────────┘
                                     │
           ┌─────────────────────────┴─────────────────────────┐
           ▼                                                   ▼
┌───────────────────────────────┐               ┌───────────────────────────────┐
│       "Daily Red" Mode        │               │   "Pokémon Stockfish" Arena   │
│       (Browser / Humans)      │               │     (AI Benchmark Ladder)     │
├───────────────────────────────┤               ├───────────────────────────────┤
│ • Daily Seeded Champion fight │               │ • Standardized Agent API      │
│ • Draft 6 of 12 Pokémon       │               │ • Fixed compute budget        │
│ • Win rate odds & difficulty  │               │ • Simultaneous-turn MCTS / RL │
│ • Wordle-style share cards    │               │ • Automated ELO tournament    │
└───────────────────────────────┘               └───────────────────────────────┘
```

---

## 🌟 Key Features

### 1. Daily Red (Daily Challenge Mode)
- **Face the Boss:** Battle Red’s (or rotating champions like Cynthia/Steven) fixed endgame team once a day with a randomly generated draft.
- **Draft 6 of 12:** Pick 6 out of 12 rolled Pokémon to mitigate pure RNG and reward team-building strategy.
- **Engine-Calculated Difficulty Rating:** Run 10,000 engine vs. boss simulations at midnight to publish the day's predicted win rate (e.g. *"Today's Odds: 14% — Brutal"*).
- **Wordle-Style Share Cards:** Spoiler-free emoji recaps showcasing turns taken, casualties, and difficulty.
- **Engine Ghost Replays:** Review the seed to see how the Stockfish reference agent would have navigated each turn.

### 2. The Benchmark Competition ("Defeat the Bot")
- **Standardized API:** Anyone can submit an agent conforming to a clean, decoupled `Agent` interface.
- **Strict Compute Limits:** e.g., max 500ms per decision, 2 vCPU cores, 4 GB RAM, no internet access during battle. Levels the playing field and emphasizes algorithmic quality over brute-force compute.
- **Leagues & Leaderboards:**
  - 🧠 Classical Search & Heuristics (Minimax, Expectimax)
  - 🎲 Monte Carlo Tree Search (MCTS / Simultaneous-move matrix solvers)
  - 🤖 Neural & Reinforcement Learning (Self-play, value networks)
  - 🔀 Hybrid & Bayesian Opponent-Modeling Agents

---

## 🔴 Play Daily Red Locally

The browser UI is render-only: drafts, damage, Red's AI and the odds all come from the Python engine through a small JSON API.

```bash
python -m arena.web            # then open http://127.0.0.1:8080/
```

| Endpoint | Purpose |
|---|---|
| `GET /api/daily/{YYYY-MM-DD}` | The day's 12-Pokémon draft pool, Red's team, and engine odds |
| `POST /api/battle` | `{"date", "draft": [6 species]}` → new battle (seeded from date + draft) |
| `GET /api/battle/{id}` | Current battle state |
| `POST /api/battle/{id}/action` | `{"type": "move", "id"}` or `{"type": "switch", "index"}` → events + new state |

---

## 🚀 Agent API Quickstart

Agents implement a standard interface that receives the current battle state and returns an action.

```python
from pkmn_engine import Agent, BattleState, Action

class MyCustomAgent(Agent):
    def __init__(self, name: str = "PikaBot"):
        super().__init__(name=name)

    def choose_action(self, state: BattleState) -> Action:
        # 1. Inspect active pokemon, team status, and opponent visible state
        active = state.active_pokemon
        opponent = state.opponent_active

        # 2. Score legal moves or switches
        legal_actions = state.get_legal_actions()
        
        # 3. Return best action within time limit
        return legal_actions[0]
```

See [AGENTS.md](AGENTS.md) for full submission guidelines, evaluation criteria, and reference architectures.

---

## 🗺️ Roadmap

- [ ] **Phase 0: Environment Harness:** Integrate with Showdown engine (`poke-env` / `@pkmn/sim`) and build local battle runner.
- [ ] **Phase 1: Baseline Bots:**
  - `RandomBot`: Baseline lower bound.
  - `HeuristicBot (v0)`: Damage calculation, type matchups, speed tiers, KO priority.
  - `SearchBot (v1)`: Expectimax / Simultaneous-move MCTS with heuristic leaf evaluation.
- [ ] **Phase 2: Daily Red MVP:** Web-based simulator for the daily Red battle, seed generator, and draft system.
- [ ] **Phase 3: Automated Ladder & Submissions:** Dockerized runner evaluating submitted agents in a round-robin tournament against the benchmark engine.
- [ ] **Phase 4: Value Network & Self-Play (v2/v3):** Neural evaluation model ($P(\text{win} \mid \text{state})$) trained via self-play.

---

## 📜 License

MIT License. See `LICENSE` for details.
