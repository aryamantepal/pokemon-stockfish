"""Arceus's decision on random positions where its active has a Protect-like move.

python probe.py <repo> <teams.json> <out.jsonl> <counter> [limit]
Runs the repo's own code (main or the branch) on the same positions and engine seeds."""
import json, random, sys, time
repo, teams_path, out_path, counter = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
limit = int(sys.argv[5]) if len(sys.argv) > 5 else 10**9
sys.path.insert(0, repo)
from agents.pokechamp.search import _pruned_values, heuristic_roles, opponent_view
from pkmn_engine.showdown_sim import ShowdownSimEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, estimate_stat

PROTECTS = {"protect", "detect", "spikyshield", "kingsshield", "banefulbunker", "burningbulwark", "obstruct", "silktrap", "endure"}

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
    moves = rng.sample(p["moves"], revealed)
    return PokemonState(species=p["species"], types=tuple(p["types"]), current_hp=max(1, round(frac * stats["hp"])), max_hp=stats["hp"],
                        stats=stats, moves=[move(m) for m in moves], ability=p["abilities"][0] if p["nAbilities"] == 1 else None,
                        item="unknown_item", level=p["level"])

def positions(teams):
    for b, battle in enumerate(teams):
        for side in (0, 1):
            mine, other = battle[side], battle[1 - side]
            user = next((p for p in mine if any(m["id"] in PROTECTS for m in p["moves"])), None)
            if user is None:
                continue
            rng = random.Random(b * 2 + side)
            team = [own(p, rng.uniform(0.15, 1.0) if p is user else rng.uniform(0.3, 1.0)) for p in mine]
            active = team[mine.index(user)]
            active.protect_counter, active.active_turns = counter, 2
            k = rng.randrange(len(other))
            order = [k] + rng.sample([i for i in range(len(other)) if i != k], rng.randint(0, 2))
            opp = [theirs(other[i], rng.uniform(0.2, 1.0), rng.randint(1, 2) if i == k else rng.randint(0, 1), rng) for i in order]
            opp[0].active_turns = 2
            state = BattleState(battle_id=f"probe-{b}-{side}", turn_number=6, active_pokemon=active, team=team,
                                opponent_active=opp[0], opponent_revealed_team=opp, field=BattleField(), opponent_team_size=6)
            protect = next(m["id"] for m in user["moves"] if m["id"] in PROTECTS)
            yield b * 2 + side, state, protect

teams = json.load(open(teams_path))
with open(out_path, "w") as out:
    for n, (key, state, protect) in enumerate(positions(teams)):
        if n >= limit:
            break
        with ShowdownSimEngine(seed=key, workers=2) as engine:
            started = time.monotonic()
            roles = heuristic_roles(engine)
            opp_state = opponent_view(state, engine)
            values = _pruned_values(engine, state, opp_state, roles, min, 8, 2, 2, depth=2, top_k_replies=2)
            best = max(values, key=lambda pair: pair[1])[0]
            out.write(json.dumps({"key": key, "species": state.active_pokemon.species, "protect": protect,
                                  "opp": opp_state.active_pokemon.species, "opp_ability": opp_state.active_pokemon.ability,
                                  "chosen": best.choice + ("+tera" if best.terastallize else ""), "is_switch": best.is_switch,
                                  "values": [[a.choice, round(v, 4)] for a, v in values],
                                  "ms": round((time.monotonic() - started) * 1000)}) + "\n")
            out.flush()
