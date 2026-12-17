"""After a double KO the opponent's next Pokémon is unseen, so the simulator has nobody to play against and every
switch used to score the same: Arceus took the first legal one (34 of 34 such decisions in one log, #228)."""

import pytest

from agents.arceus.agent import Arceus
from agents.arceus_cpu.agent import ArceusCPU
from pkmn_engine.action import Action
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState
from tests.test_search_bot import mon, move


def after_double_ko(bench, opponents=None, conditions=None):
    """Our active and every opponent Pokémon we have seen have fainted; ``bench`` is what we can send in."""
    fainted = mon("Pikachu", ("electric",), hp=0, moves=[move("thunderbolt", "electric")])
    opponents = [mon("Squirtle", ("water",), hp=0)] if opponents is None else opponents
    return BattleState("b", 9, fainted, [fainted, *bench], opponents[0] if opponents else None, opponents,
                       BattleField(side_conditions=conditions or {}), force_switch=True, opponent_team_size=6)


def bench_mon(species, types=("normal",), **kwargs):
    return mon(species, types, moves=[move("tackle", "normal", 40, "physical")], **kwargs)


@pytest.mark.parametrize("make", [Arceus, ArceusCPU])
@pytest.mark.parametrize("opponents", [None, []])
def test_the_healthiest_switch_goes_in_not_the_first(make, opponents):
    weak, healthy = bench_mon("Rattata", hp=20), bench_mon("Snorlax")
    for bench in ([weak, healthy], [healthy, weak]):
        assert make().choose_action(after_double_ko(bench, opponents)) == Action.create_switch("snorlax")


def test_entry_hazards_count():
    bench = [bench_mon("Charizard", ("fire", "flying")), bench_mon("Snorlax")]  # Stealth Rock: half its HP against 1/8
    state = after_double_ko(bench, conditions={"stealthrock": 1})
    assert Arceus().choose_action(state) == Action.create_switch("snorlax")


def test_speed_breaks_a_tie():
    slow, fast = bench_mon("Slowpoke"), bench_mon("Jolteon")
    slow.stats["spe"], fast.stats["spe"] = 50, 300
    assert Arceus().choose_action(after_double_ko([slow, fast])) == Action.create_switch("jolteon")


def test_a_known_opponent_on_the_bench_is_still_searched(monkeypatch):
    agent = Arceus()
    monkeypatch.setattr(agent, "_search_or_fall_back", lambda *a: "searched")
    agent._engine = object()
    seen = [mon("Squirtle", ("water",), hp=0), mon("Bulbasaur", ("grass",))]
    assert agent.choose_action(after_double_ko([bench_mon("Rattata"), bench_mon("Snorlax")], seen)) == "searched"


@pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_on_showdowns_simulator():
    """The case from the logs: the real engine, with the weak Pokémon first in the team."""
    agent = Arceus()
    with ShowdownSimEngine(seed=42, workers=1) as engine:
        agent._engine = engine
        state = after_double_ko([bench_mon("Rattata", hp=20), bench_mon("Snorlax")])
        assert agent.choose_action(state) == Action.create_switch("snorlax")
