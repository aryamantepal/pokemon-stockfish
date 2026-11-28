"""Diagnostic: what does the evaluation make of an opponent at +N Attack, with a full team facing it?

Run from the repo root: PYTHONPATH=. python results/setup-sweeper-eval-2026-11-27/diagnose.py
"""
from agents.v1_search.agent import SearchBot
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def mon(name, hp=300, atk=200, spe=150, moves=()):
    return PokemonState(species=name, types=("normal",), current_hp=hp, max_hp=300, level=80,
                        stats={"hp": 300, "atk": atk, "def": 200, "spa": 150, "spd": 200, "spe": spe}, moves=list(moves))


def mv(id, bp=90, cat="physical"):
    return MoveInfo(id=id, name=id, type="normal", base_power=bp, accuracy=1.0, category=cat)


def comps(bot, me, bench, opp):
    mine = BattleState("b", 1, me, [me, *bench], opp, [opp], BattleField())
    theirs = BattleState("b", 1, opp, [opp], me, [me, *bench], BattleField())
    return bot.evaluation_components(mine, theirs), bot.evaluate_state(mine, theirs)


if __name__ == "__main__":
    bot = SearchBot(engine=DeterministicEngine(seed=1))
    for stage in (0, 2, 4):
        me = mon("tank", moves=[mv("hit", 60)])
        bench = [mon(f"b{i}", moves=[mv("hit", 60)]) for i in range(5)]
        opp = mon("sweeper", atk=250, moves=[mv("swordsdance", 0, "status"), mv("hit", 100)])
        opp.boosts["atk"] = stage
        c, total = comps(bot, me, bench, opp)
        print(f"opp +{stage} Atk: total={total:+.3f}", {k: round(v, 3) for k, v in c.items()})
