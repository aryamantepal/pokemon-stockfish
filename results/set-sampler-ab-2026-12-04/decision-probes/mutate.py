import sys
sys.path.insert(0, ".")
import pkmn_engine.showdown_sim as sim
from agents.pokechamp import search
import tests.test_pokechamp as t

def run(name):
    try:
        t.test_protect_streaks_survive_the_sampled_opponent_view()
        print(name, "-> test PASSED (fault not caught)")
    except AssertionError as e:
        print(name, "-> test FAILED as it should:", str(e).splitlines()[0][:120] if str(e) else "assertion")

orig_view, orig_mon = search.opponent_view, sim._mon
def view_resets(state, engine=None):
    opp = orig_view(state, engine)
    for m in opp.team:
        if m.ability_sampled:
            m.protect_counter = 0
    return opp
search.opponent_view = view_resets
run("opponent_view resets the streak")
search.opponent_view = orig_view
sim._mon = lambda m: {**orig_mon(m), "protectCounter": 0 if m.ability_sampled else m.protect_counter}
run("_mon drops a sampled mon's streak")
sim._mon = lambda m: {**orig_mon(m), "protectCounter": 0}
run("_mon drops every streak")
sim._mon = orig_mon
run("no fault")
