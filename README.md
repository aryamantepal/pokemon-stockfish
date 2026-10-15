# Pokémon Stockfish Arena ⚔️

> An open-source Pokémon battle engine, AI benchmark, and arena where you take on famous trainers and the bots that play them.

Pokémon is an imperfect-information, simultaneous-turn, stochastic game with massive state complexity (abilities, items, switching, predictions). **Pokémon Stockfish** aims to be the reference evaluation engine and competition benchmark for Pokémon AI. The **Arena** puts that engine in front of people: pick a famous trainer's prime lineup, pick which bot plays it, build your own team, and battle.

---

## 🏗️ System Architecture

```text
  Human (browser) ──────┐                                  ┌── ChampBot & reference bots
  via the Arena site    │     ┌──────────────────────────┐ │   (log in, accept challenges)
                        ├────►│  Arena Showdown server   │◄┤
  Submitted bot ────────┘     │  (self-hosted Pokémon    │ └── Leaderboard
  (runs on the submitter's    │   Showdown: the referee, │     ("who beat ChampBot")
   machine, via poke-env)     │   full real mechanics)   │
                              └──────────────────────────┘
```

- **Referee:** a self-hosted [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) server runs every real battle with the full game rules.
- **The brain:** ChampBot and the reference bots in `agents/`. Our Python engine (`pkmn_engine/`) is their **fast internal model** for searching ahead, validated against Showdown. It is not the referee.
- **Challengers:** humans play from the Arena site, and bots connect from their own machines with [`poke-env`](https://github.com/hsahovic/poke-env), so no third-party code runs on Arena infrastructure.

---

## 🌟 Key Features

### 1. Play the Arena (vs. famous trainers)
- **Trainer roster:** Battle iconic trainers (Red, Cynthia, Ash, Steven, Lance, …), each with their **prime lineup** taken from the games/anime and cited in the data.
- **Era lineups:** The same trainer across eras, e.g. Red in Gen 1 vs. HGSS Mt. Silver, or Ash in Kanto vs. Alola vs. World Champion.
- **Level rules:** Canon levels as they appear in the source, or everyone at a flat Lv. 50 / Lv. 100 for a fair fight.
- **Difficulty = opponent bot:** Choose which agent pilots the trainer's team, from the benchmark tiers below (Random → MaxPower → Heuristic → Search → future Neural bots). Any submitted agent can become an opponent.
- **Build your team:** Pick any 6 Pokémon from the pool.

| Difficulty | Opponent agent | Notes |
|---|---|---|
| Easy | `RandomBot` | Random legal moves |
| Normal | `MaxPowerBot` | Always picks the strongest-looking move |
| Hard | `HeuristicBot` (v0) | Damage calc, type matchups, KO checks, defensive switching |
| Expert | `SearchBot` (v1) | Lookahead search over both sides' actions |
| Champion *(planned)* | `ChampBot` | LLM-guided minimax (LLM League reference agent) |

### 2. The Agent Benchmark ("Defeat the Bot")
- **Standardized API:** Anyone can submit an agent conforming to a clean, decoupled `BaseAgent` interface.
- **Two leagues:** a **CPU League** (500 ms per decision, 2 vCPU, 4 GB RAM, no network) that rewards algorithmic quality, and an **LLM League** (60 s per decision, any model or API, disclose what you used) for language-model agents.
- **Reference LLM agent:** a PokéChamp-style LLM-guided minimax agent (`ChampBot`, planned) that aims to set the bar for the LLM League.
- **Leagues & Leaderboards:**
  - 🧠 Classical Search & Heuristics (Minimax, Expectimax)
  - 🎲 Monte Carlo Tree Search (MCTS / Simultaneous-move matrix solvers)
  - 🤖 Neural & Reinforcement Learning (Self-play, value networks)
  - 🔀 Hybrid & Bayesian Opponent-Modeling Agents
- **Prior art:** reference agents are calibrated against [PokéChamp](https://arxiv.org/abs/2503.04094) and the [PokéAgent Challenge](https://pokeagentchallenge.com/); see *Prior Art & References* in [AGENTS.md](AGENTS.md).

---

## 🧭 Project Status

| Area | State |
|---|---|
| Engine, damage calc, seeded fast sim, replays | ✅ On `main` |
| Benchmark CLI (`python -m arena.run`, `--seed`, `--replay-dir`) | ✅ On `main` |
| Bots: Random, MaxPower, Heuristic (v0), Search (v1) | ✅ On `main` |
| Trainer data: Red (Crystal, HGSS) in `pkmn_engine/data/bosses/` | ✅ On `main`; more trainers needed |
| Self-hosted Showdown server + bots playing real battles on it (`scripts/setup_showdown.sh`, `python -m arena.round_robin`) | ✅ First baselines in [`docs/showdown-baselines.md`](docs/showdown-baselines.md) |
| ChampBot (LLM-guided minimax reference agent) | 📋 Planned |
| Public Arena site, human play, connect-your-bot, leaderboard | 📋 Planned (the prototype web API in [#40](https://github.com/aryamantepal/pokemon-stockfish/pull/40) is parked) |

---

## ⚔️ Battle our agent (locally, today)

1. Start a Showdown server: `scripts/setup_showdown.sh` once, then `cd .showdown && node pokemon-showdown start --no-security`.
2. Serve an agent. It stays logged in and accepts any challenge:
   ```bash
   python -m arena.serve --agent v0-heuristic --username HeuristicBot
   ```
3. **As a human:** run `scripts/setup_showdown_client.sh serve`, which builds Showdown's web client once and serves it locally. Then open http://localhost:8080/testclient-new.html?~~localhost:8000, choose any name, and challenge `HeuristicBot` to `[Gen 9] Random Battle`. The bot only accepts its own format; it ignores challenges in other formats.
4. **As a bot:** your agent runs on your machine and challenges ours over the websocket:
   ```bash
   python examples/challenge_bot.py --opponent HeuristicBot --battles 3
   ```

Each battle uses the benchmark rules: a 500 ms deadline per decision, and forfeit after 3 timeouts in a row. Battles are played one at a time, and other challenges wait their turn. Showdown's battle timer is on, so an opponent who leaves loses after a few minutes and the next challenge goes ahead. Use `--timeout 60` to serve an LLM League agent.

---

## 🚀 Agent API Quickstart

Agents implement a standard interface that receives the current battle state and returns an action.

```python
from pkmn_engine import BaseAgent, BattleState, Action

class MyCustomAgent(BaseAgent):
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
- [ ] **Phase 2: Arena MVP:** Web app with a trainer roster (prime lineups, era lineups, level rules), a team builder (any 6), and a choice of opponent bot as the difficulty.
- [ ] **Phase 3: Automated Ladder & Submissions:** Dockerized runner evaluating submitted agents in a round-robin tournament against the benchmark engine; submitted agents selectable as Arena opponents.
- [ ] **Phase 4: Value Network & Self-Play (v2/v3):** Neural evaluation model ($P(\text{win} \mid \text{state})$) trained via self-play.

---

## 📜 License

MIT License. See [`LICENSE`](LICENSE) for details.

Third-party data, dependencies and the Pokémon trademark disclaimer are listed in [`NOTICE.md`](NOTICE.md). This is an unofficial, non-commercial fan project, not affiliated with or endorsed by Nintendo, Game Freak or Creatures Inc.
