"""Decisions where the opponent's active has terastallized (its Tera type known), on main or the branch.

python probe2.py <repo> <teams.json> <out.jsonl> <arceus|mewtwo> [limit]
arceus: Arceus's search (depth 2, 2/2, 8 and 2 sims, lambda 1).
mewtwo: SearchBot's decision with the clock and round cap lifted, so every decision plays all 16 rounds."""
import json, random, sys, time

repo, teams_path, out_path, who = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
limit = int(sys.argv[5]) if len(sys.argv) > 5 else 10**9
sys.path.insert(0, repo)
import agents.v1_search.agent as sb  # noqa: E402
from agents.pokechamp.search import _pruned_values, heuristic_roles, opponent_view  # noqa: E402
from pkmn_engine.showdown_sim import ShowdownSimEngine  # noqa: E402
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, estimate_stat  # noqa: E402

sb.ROUND_CAP_S = 1e9


def move(m):
    return MoveInfo(id=m["id"], name=m["id"], type=m["type"], base_power=m["basePower"], accuracy=m["accuracy"],
                    category=m["category"], current_pp=m["pp"], max_pp=m["pp"], priority=m["priority"],
                    status=m["status"], status_chance=m["statusChance"])


def own(p, frac):
    hp = p["stats"]["hp"]
    return PokemonState(species=p["species"], types=tuple(p["types"]), current_hp=max(1, round(frac * hp)), max_hp=hp,
                        stats=dict(p["stats"]), moves=[move(m) for m in p["moves"]], ability=p["ability"], item=p["item"] or None,
                        tera_type=p["teraType"], level=p["level"])


def theirs(p, frac, revealed, rng):
    stats = {s: estimate_stat(p["baseStats"][s], p["level"], s) for s in ("hp", "atk", "def", "spa", "spd", "spe")}
    return PokemonState(species=p["species"], types=tuple(p["types"]), current_hp=max(1, round(frac * stats["hp"])), max_hp=stats["hp"],
                        stats=stats, moves=[move(m) for m in rng.sample(p["moves"], revealed)],
                        ability=p["abilities"][0] if p["nAbilities"] == 1 else None, item="unknown_item", level=p["level"])


def positions(teams):
    for b, battle in enumerate(teams):
        for side in (0, 1):
            mine, other = battle[side], battle[1 - side]
            rng = random.Random(10_000 + b * 2 + side)
            team = [own(p, rng.uniform(0.3, 1.0)) for p in mine]
            active = team[rng.randrange(len(team))]
            active.active_turns = 2
            k = rng.randrange(len(other))
            order = [k] + rng.sample([i for i in range(len(other)) if i != k], rng.randint(0, 2))
            opp = [theirs(other[i], rng.uniform(0.2, 1.0), rng.randint(1, 2) if i == k else rng.randint(0, 1), rng) for i in order]
            opp[0].active_turns = 2
            opp[0].terastallized, opp[0].tera_type = True, other[k]["teraType"]  # it terastallized: its Tera type is known
            state = BattleState(battle_id=f"probe2-{b}-{side}", turn_number=6, active_pokemon=active, team=team,
                                opponent_active=opp[0], opponent_revealed_team=opp, field=BattleField(), opponent_team_size=6,
                                can_terastallize=False)
            yield b * 2 + side, state


teams = json.load(open(teams_path))
with open(out_path, "w") as out:
    for n, (key, state) in enumerate(positions(teams)):
        if n >= limit:
            break
        with ShowdownSimEngine(seed=key, workers=2) as engine:
            started = time.monotonic()
            if who == "arceus":
                opp_state = opponent_view(state, engine)
                values = _pruned_values(engine, state, opp_state, heuristic_roles(engine), min, 8, 2, 2, depth=2, top_k_replies=2)
                best = max(values, key=lambda pair: pair[1])[0]
                shown = [[a.choice, round(v, 4)] for a, v in values]
                extra = {"opp_set": sorted(m.id for m in opp_state.active_pokemon.moves), "opp_item": opp_state.active_pokemon.item,
                         "opp_ability": opp_state.active_pokemon.ability}
            else:
                bot = sb.SearchBot(engine=engine, budget_ms=1e9)
                best = bot.choose_action(state)
                shown, extra = [], {}
            out.write(json.dumps({"key": key, "species": state.active_pokemon.species, "opp": state.opponent_active.species,
                                  "opp_tera": state.opponent_active.tera_type, "chosen": best.choice + ("+tera" if best.terastallize else ""),
                                  "is_switch": best.is_switch, "values": shown, **extra,
                                  "ms": round((time.monotonic() - started) * 1000)}) + "\n")
            out.flush()
