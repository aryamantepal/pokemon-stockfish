"""Run the paper's own PokeChamp code (sethkarten/pokechamp, MIT, (c) 2025 Seth Karten) against a bot that
pokemon-stockfish's `arena.serve` hosts on the local Showdown server.

usage (from ~/Documents/upstream/pokechamp):
  uv run python ../run_vs_arena.py --opponent MewtwoLocal --player_name pokechamp \
      --player_prompt_algo minimax --player_backend ollama/llama3.1:8b --N 50

The opponent's results are written by arena.serve (--results); this script prints its own tally and each
decision's time, which the paper's code doesn't limit when played locally.
"""

import argparse
import asyncio
import json
import random
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "pokechamp"))

from common import PNUMBER1, bot_choices, prompt_algos  # noqa: E402
from poke_env.player.team_util import get_llm_player, load_random_team  # noqa: E402

LEGAL_OU_TEAMS = [1, 2, 5, 6, 7, 8, 10, 11, 13, 14]

parser = argparse.ArgumentParser()
parser.add_argument("--opponent", required=True, help="Showdown username of the bot arena.serve hosts")
parser.add_argument("--player_name", default="pokechamp", choices=bot_choices)
parser.add_argument("--player_prompt_algo", default="minimax", choices=prompt_algos)
parser.add_argument("--player_backend", default="ollama/llama3.1:8b")
parser.add_argument("--battle_format", default="gen9randombattle")
parser.add_argument("--temperature", type=float, default=0.3)
parser.add_argument("--log_dir", default="./battle_log/vs_arena")
parser.add_argument("--N", type=int, default=50)
parser.add_argument("--results", required=True, help="JSON lines, one per finished battle")
args = parser.parse_args()


def timed(player):
    """Wrap choose_move to record wall-clock time per decision (async or sync)."""
    inner = player.choose_move
    player.decision_times = {}

    def choose_move(battle):
        start = time.perf_counter()
        out = inner(battle)
        if asyncio.iscoroutine(out):
            async def wait():
                try:
                    return await out
                finally:
                    player.decision_times.setdefault(battle.battle_tag, []).append(time.perf_counter() - start)
            return wait()
        player.decision_times.setdefault(battle.battle_tag, []).append(time.perf_counter() - start)
        return out

    player.choose_move = choose_move
    return player


async def main():
    os.makedirs(args.log_dir, exist_ok=True)
    player = timed(get_llm_player(args, args.player_backend, args.player_prompt_algo, args.player_name,
                                  PNUMBER1=PNUMBER1, battle_format=args.battle_format))
    seen = set()
    with open(args.results, "a") as out:
        for i in range(args.N):
            if "random" not in args.battle_format:
                # One of their bundled gen9ou teams, as local_1v1.py does, leaving out the four with Tera Blast,
                # which current Showdown bans in OU (the local server rejects them)
                player.update_team(load_random_team(id=random.choice(LEGAL_OU_TEAMS)))
            await player.send_challenges(args.opponent, n_challenges=1)
            for tag, battle in player.battles.items():
                if tag in seen or not battle.finished:
                    continue
                seen.add(tag)
                times = player.decision_times.get(tag, [])
                row = {"battle_id": tag, "player": args.player_name, "algo": args.player_prompt_algo,
                       "backend": args.player_backend, "opponent": args.opponent,
                       "outcome": "win" if battle.won else ("loss" if battle.lost else "tie"),
                       "turns": battle.turn, "decisions": len(times),
                       "decision_mean_s": round(sum(times) / len(times), 2) if times else None,
                       "decision_max_s": round(max(times), 2) if times else None}
                out.write(json.dumps(row) + "\n")
                out.flush()
                print(f"[{len(seen)}/{args.N}] {row['outcome']} turns={row['turns']} "
                      f"mean={row['decision_mean_s']}s max={row['decision_max_s']}s "
                      f"wins={player.n_won_battles}/{player.n_finished_battles}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
