# Agent Submission & Architecture Guide (`AGENTS.md`)

Welcome to the **Pokémon Stockfish** benchmark arena. This document describes how agents are structured, evaluated, and ranked, as well as the rules governing competitive submissions.

---

## 🎯 Competition Philosophy: "Beat the Benchmark"

Instead of building an unconstrained black-box model, the goal of this benchmark is:

> **Design an agent that achieves the highest win rate against the Benchmark Agent under strict, reproducible resource constraints.**

To ensure true algorithmic fairness, all bots compete under strict sandboxed resource budgets.

---

## ⚙️ Submission Rules & Constraints

| Parameter | Limit |
|---|---|
| **Time per Action** | 500 ms hard timeout (default) |
| **CPU Budget** | 2 vCPU cores |
| **Memory Budget** | 4 GB RAM |
| **Network Access** | Completely disabled during battle (`--network none`) |
| **Model Size Cap** | Max 150 MB weights (must run locally on CPU/quantized) |
| **Format** | Gen 9 OU (Standard 6v6) / Gen 9 Random Battles / Daily Red Boss Battles |

> ⚠️ **Timeout Policy:** If an agent exceeds 500ms on a turn, the battle harness defaults to a random legal move. Multiple consecutive timeouts result in a forfeit.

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

---

## 🕵️ Hidden Information & Belief Tracking

In competitive Pokémon, the opponent's full team, movesets, EVs, and held items are concealed until revealed. Advanced agents are encouraged to maintain a **Bayesian Belief State**:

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

## 📦 How to Submit

1. Clone this repository.
2. Create your agent file under `agents/<your_username>/agent.py`.
3. Include any dependencies in `requirements.txt` (must conform to the standard environment).
4. Run local validation against the baseline:
   ```bash
   python -m arena.run --challenger agents/<your_username>/agent.py --benchmark v0-heuristic --matches 100
   ```
5. Open a Pull Request with your agent and local benchmark results!
