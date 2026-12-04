import copy, sys
sys.path.insert(0, ".")
from tests.test_showdown_sim import mon, views
from pkmn_engine.showdown_sim import ShowdownSimEngine
from pkmn_engine.action import Action

def rate(engine, k, full):
    n = 0
    for _ in range(150):
        user = mon("screamtail", ["protect", "playrough", "wish", "encore"], ability="cutecharm", tera_type="fairy", protect_counter=k)
        if full:
            tgt = mon("snorlax", ["bodyslam", "curse", "rest", "sleeptalk"], item="leftovers", ability="thickfat", tera_type="normal")
            tgt.item_sampled = tgt.ability_sampled = tgt.tera_sampled = True
        else:
            tgt = mon("snorlax", ["bodyslam"])
        s1, s2 = views([user], [tgt])
        r = engine.step(s1, s2, Action.create_move("protect"), Action.create_move("bodyslam"))
        n += r.state1.active_pokemon.current_hp == 300
    return n / 150

with ShowdownSimEngine(seed=3) as e:
    for full in (False, True):
        print("full sampled set" if full else "draws", [round(rate(e, k, full), 2) for k in range(3)])
