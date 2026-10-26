# Pokémon Stockfish Arena ⚔️

> Pokémon battle agents, a benchmark harness to measure them, and a self-hosted Pokémon Showdown server as the referee, where people and bots can battle them.

The goal is an arena where you battle famous trainers' lineups piloted by our agents, and where anyone can submit an agent to take them on. Today that works **locally**; the public site is planned ([#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45)).

---

## 🏗️ How it fits together

```text
  You, in a browser ───────┐     ┌──────────────────────────┐
  (Showdown web client)    ├────►│ Pokémon Showdown server  │◄──── Our agent
  Your bot (poke-env, on   │     │ (self-hosted, local):    │      (python -m arena.serve)
  your machine) ───────────┘     │ the referee              │
                                 └──────────────────────────┘
```

- **Referee:** a self-hosted [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) server plays every real battle with the full game rules.
- **Agents:** the reference bots in `agents/`. They connect to Showdown through [`poke-env`](https://github.com/hsahovic/poke-env).
- **Fast sim:** `pkmn_engine/deterministic.py` and `arena/sim.py` are a small, seeded battle model that agents use to look ahead and that runs quick local benchmarks. It is not the referee: it models move priority, crits and major status (burn, paralysis, sleep, poison), but not abilities, most items, other status moves or hazards ([#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)).

---

## 🧭 Status

| Area | State |
|---|---|
| Reference agents: Random, MaxPower, Heuristic (v0), Search (v1) | ✅ Measured on Showdown: [`docs/showdown-baselines.md`](docs/showdown-baselines.md) |
| Benchmark CLI on the fast sim or on Showdown (`arena.run`, `arena.round_robin`) | ✅ |
| Serve an agent on Showdown so humans and bots can challenge it (`arena.serve`) | ✅ Local only |
| Host the server, web client and our bots on one machine ([`deploy/`](deploy/README.md)) | ✅ Scripts ready; not public yet |
| Trainer lineups: Red (Crystal, HGSS) in `pkmn_engine/data/bosses/` | ✅ Data only; nothing battles them yet |

### Planned
- **ChampBot**, an LLM-guided minimax agent (LLM League reference): [#43](https://github.com/aryamantepal/pokemon-stockfish/issues/43)
- **Engine fidelity**, so the fast sim matches Showdown where it matters: [#44](https://github.com/aryamantepal/pokemon-stockfish/issues/44)
- **Public Arena**: hosting, play in the browser, connect-your-bot, leaderboard: [#45](https://github.com/aryamantepal/pokemon-stockfish/issues/45)
- Trainer battles, a learned agent (NeuralBot), ratings and CPU League resource limits: see the roadmap, [#46](https://github.com/aryamantepal/pokemon-stockfish/issues/46)

---

## 🚀 Quickstart

```bash
pip install -r requirements.txt
python -m arena.run --challenger v0-heuristic --benchmark v1-search --matches 100 --seed 1
PYTHONPATH=. pytest -q
```

`--challenger` and `--benchmark` take an agent name (`random`, `max-power`, `v0-heuristic`, `v1-search`) or a path to an agent file. The fast sim plays its own sample teams and rejects fixed-team formats such as `gen9ou` (use `--engine showdown`). `--timeout` sets the seconds per decision (default 0.5). Mewtwo (`v1-search`) looks ahead on Showdown's own simulator once `scripts/setup_showdown.sh` has run (it is much stronger that way), and on the fast sim otherwise. Add `--replay-dir replays` to save each fast-sim battle as a Showdown replay you can open in a browser.

### Real battles on Showdown
Needs Node.js. Set up the server once, then start it in another terminal:

```bash
scripts/setup_showdown.sh
(cd .showdown && node pokemon-showdown start --no-security)

python -m arena.run --challenger v0-heuristic --benchmark v1-search --engine showdown --matches 100
python -m arena.round_robin --matches 100
python -m arena.round_robin --matches 100 --format gen9ou --team arena/teams/gen9ou-sample.txt
```

---

## ⚔️ Battle our agent (locally, today)

1. Start the Showdown server as above.
2. Serve an agent. It stays logged in and accepts any challenge:
   ```bash
   python -m arena.serve --agent v0-heuristic --username Alakazam
   ```
3. **As a human:** run `scripts/setup_showdown_client.sh serve`, which builds Showdown's web client once and serves it locally. Then open http://localhost:8080/testclient-new.html?~~localhost:8000, choose any name, and challenge `Alakazam` to `[Gen 9] Random Battle`. The bot only accepts its own format; it ignores challenges in other formats.
4. **As a bot:** your agent runs on your machine and challenges ours over the websocket:
   ```bash
   python examples/challenge_bot.py --opponent Alakazam --battles 3
   ```

Each battle uses the benchmark rules: a 500 ms deadline per decision, and forfeit after 3 timeouts in a row. Battles are played one at a time, and other challenges wait their turn. Showdown's battle timer is on, so an opponent who leaves loses after a few minutes and the next challenge goes ahead. `--timeout` changes our per-decision deadline, but Showdown's battle timer still applies. A slow agent, such as one that calls an LLM every move, can challenge in `gen9randombattlelongtimer` instead. That format gives it a 20 minute bank, 30 s back every turn and at most 300 s a turn. `scripts/setup_showdown.sh` installs the format. Serve a bot in it with `--format gen9randombattlelongtimer`, or with a username such as `AlakazamLong`, which picks the format. The hosted Arena has a long-timer copy of each bot for this ([#93](https://github.com/aryamantepal/pokemon-stockfish/issues/93)).

---

## 🤖 Write an agent

Subclass `BaseAgent` and return one of the legal actions:

```python
from pkmn_engine import Action, BaseAgent, BattleState

class MyAgent(BaseAgent):
    def __init__(self, name: str = "MyAgent"):
        super().__init__(name=name)

    def choose_action(self, state: BattleState) -> Action:
        return state.get_legal_actions()[0]
```

Test it with `python -m arena.run --challenger path/to/agent.py --benchmark v0-heuristic`. See [AGENTS.md](AGENTS.md) for the interface, the leagues and the reference agents.

---

## 📜 License

MIT License. See [`LICENSE`](LICENSE) for details.

Third-party data, dependencies and the Pokémon trademark disclaimer are listed in [`NOTICE.md`](NOTICE.md). Pokémon Stockfish Arena is an unofficial, non-commercial fan project; see `NOTICE.md` for the full disclaimer.
