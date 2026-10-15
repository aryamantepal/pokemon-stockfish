---
trigger: always_on
---

# Product Direction: Pokémon Stockfish Arena

The full version is in `AGENTS.md` under "Project Direction & Terminology". In short:

1. **Name:** the product is **Pokémon Stockfish Arena**. Never introduce "Daily Red" naming in new code, UI copy, docs, branches or PRs.
2. **Web app:** players battle **famous trainers** (Red, Cynthia, Ash, …) using their **prime lineups**. The player chooses:
   - the trainer and **era lineup** (e.g. Red Gen 1 vs HGSS, Ash Kanto vs Alola),
   - a **level rule** (canon levels, or flat Lv. 50 / Lv. 100),
   - the **difficulty**, which is the **opponent agent** that plays the trainer's team (Random → MaxPower → Heuristic → Search → future Neural/submitted agents),
   - **their own team: any 6 Pokémon** from the pool.
3. **Not a daily puzzle:** no date seeds, daily odds, streaks, 6-of-12 drafts, or share cards.
4. **Showdown is the referee:** real battles run on a self-hosted Pokémon Showdown server. Humans play from the Arena site, and bots (ours and submitted ones) connect via `poke-env`. Our Python engine is the agents' fast internal lookahead model, validated against Showdown, not the referee. The browser never re-implements battle logic.
5. **Legacy code** (`pkmn_engine/daily.py`, `arena/daily_odds.py`, `--vs-red`, the "Daily Red" copy in `web/`) is being replaced. Don't extend it; migrate it to the trainer/era/level-rule/agent model when you touch it.
6. **Trainer data** goes in `pkmn_engine/data/bosses/<trainer>-<era>.json` with a `source` citation, and needs a test in `tests/test_bosses.py`.
