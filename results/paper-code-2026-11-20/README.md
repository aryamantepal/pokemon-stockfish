# The paper's own PokeChamp code against our bots (2026-11-20)

Code: [sethkarten/pokechamp](https://github.com/sethkarten/pokechamp) at commit `0f84c46`, MIT licence, (c) 2025 Seth Karten. It was cloned outside this repo (`~/Documents/upstream/pokechamp`) and installed from `requirements.txt` without `bitsandbytes`, which has no macOS wheel and which Ollama doesn't need. `run_vs_arena.py` (copied here) builds their player with their `get_llm_player` and challenges a bot that `arena.serve` hosts on local Showdown. `mewtwo-gen9ou-team.txt` is their `gen9ou1.txt`.

## Their Abyssal bot (the paper's opponent) against ours, gen9randombattle

| Our bot | Our wins vs Abyssal | 95% Wilson interval |
|---|---|---|
| Mewtwo (`v1-search`) | 78/100, 78% | 69–85% |
| Alakazam (`v0-heuristic`) | 52/100, 52% | 42–62% |

The paper reports PokeChamp beating Abyssal 56% on Llama 3.1 8B and 84% on GPT-4o, in Gen 9 OU, a different format.

## Their PokeChamp (`--player_name pokechamp --player_prompt_algo minimax`, `ollama/llama3.1:8b`) against Mewtwo

| Format | Result | Turns | Decisions | Mean / max decision |
|---|---|---|---|---|
| gen9randombattle, Showdown's normal timer | lost on time on turn 1 | 1 | 1 | 406 s |
| gen9randombattlelongtimer | loss | 19 | 23 | 104 s / 578 s |
| gen9ou, their teams, timer off (`serve_no_timer.py`) | loss | 28 | 33 | 157 s / 476 s |
| gen9ou, their teams, timer off | loss | 27 | 35 | 161 s / 1,314 s |

- In Random Battles their code warns `gen9randombattle moves set not found, using empty dict`, so it plays without its set data there.
- In Gen 9 OU it picks one of its 10 bundled teams that our server accepts. Current Showdown bans Tera Blast in OU, which rules out 4 of the 14 (`gen9ou3`, `4`, `9`, `12`). Mewtwo always plays `gen9ou1`.
- Decision times are wall clock on this Mac, with two runs sometimes sharing one Ollama model. One Gen 9 OU battle took about 1.5 hours.
- A third Gen 9 OU battle stalled: after about 1.5 hours of play, neither their process nor Ollama used any CPU and nothing was logged for 35 minutes. It was stopped and isn't counted.
- Three battles played to the end is too few to estimate a win rate.
