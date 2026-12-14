"""OracleArceus and the oracle hook (#198): true sets for seen opponent Pokémon, local runner only."""

import copy
import re
from pathlib import Path

import pytest

from agents.arceus.agent import Arceus
from agents.arceus_oracle.agent import OracleArceus
from agents.pokechamp.search import opponent_view
from agents.random.agent import RandomBot
from arena.local import BattleHost, play_battle
from arena.runner import TimedAgentWrapper
from pkmn_engine.oracle import OracleBattleState, apply_true_sets, match_true_mon
from pkmn_engine.showdown_sim import ShowdownSimEngine, available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

ROOT = Path(__file__).resolve().parents[1]
needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown")


def move(mid, pp=None):
    return MoveInfo(id=mid, name=mid, type="normal", base_power=80, accuracy=1.0, category="physical",
                    current_pp=pp, max_pp=pp or 16, priority=0)


def seen(species="garchomp", hp=50, moves=("earthquake",)):
    """An opponent Pokémon as we see it: estimated stats, half HP, one move, item and ability unknown."""
    return PokemonState(species=species, types=("dragon", "ground"), current_hp=hp, max_hp=100,
                        stats={"hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
                        moves=[move(m) for m in moves], item="unknown_item", level=80)


def truth(species="garchomp", moves=("earthquake", "outrage", "stealthrock", "swordsdance")):
    return PokemonState(species=species, types=("dragon", "ground"), current_hp=300, max_hp=300,
                        stats={"hp": 300, "atk": 250, "def": 200, "spa": 150, "spd": 180, "spe": 220},
                        moves=[move(m, 8) for m in moves], item="rockyhelmet", ability="roughskin",
                        tera_type="steel", level=80)


def state(opp, ours=None):
    me = ours or seen("pikachu")
    return BattleState(battle_id="b", turn_number=3, active_pokemon=me, team=[me], opponent_active=opp[0],
                       opponent_revealed_team=list(opp), field=BattleField())


def test_a_seen_pokemon_gets_its_true_set():
    s, applied, missed = apply_true_sets(state([seen()]), [truth(), truth("tyranitar")])
    mon = s.opponent_active
    assert (applied, missed) == (1, [])
    assert mon is s.opponent_revealed_team[0]
    assert [m.id for m in mon.moves] == ["earthquake", "outrage", "stealthrock", "swordsdance"]
    assert [m.sampled for m in mon.moves] == [False, True, True, True]
    assert (mon.item, mon.ability, mon.tera_type) == ("rockyhelmet", "roughskin", "steel")
    assert mon.stats["atk"] == 250 and mon.max_hp == 300 and mon.current_hp == 150


def test_what_we_saw_is_kept():
    mon = seen()
    mon.item, mon.ability, mon.tera_type, mon.status = "leftovers", "sandforce", "fire", "brn"
    s, _, _ = apply_true_sets(state([mon]), [truth()])
    got = s.opponent_active
    assert (got.item, got.ability, got.tera_type, got.status) == ("leftovers", "sandforce", "fire", "brn")


def test_a_fainted_pokemon_stays_fainted():
    s, _, _ = apply_true_sets(state([seen(hp=0)]), [truth()])
    assert s.opponent_active.current_hp == 0


def test_a_species_with_no_match_keeps_its_sampling():
    s, applied, missed = apply_true_sets(state([seen("pikachu")]), [truth()])
    assert (applied, missed) == (0, ["pikachu"]) and len(s.opponent_active.moves) == 1
    assert s.opponent_active.item == "unknown_item"


def test_a_changed_forme_matches_the_only_pokemon_of_its_base_species():
    assert match_true_mon("urshifu", [truth("urshifu-rapid-strike"), truth("tyranitar")]).species == "urshifu-rapid-strike"
    assert match_true_mon("urshifu", [truth("urshifu-rapid-strike"), truth("urshifu-single-strike")]) is None


def test_the_input_state_is_not_changed():
    original = state([seen()])
    before = copy.deepcopy(original)
    apply_true_sets(original, [truth()])
    assert original == before


@needs_showdown
def test_the_search_view_holds_the_true_set_for_seen_pokemon_and_samples_the_rest():
    """Through ``opponent_view``: the seen Pokémon plays its true set; one the true team lacks is sampled as before."""
    with ShowdownSimEngine(seed=3) as engine:
        s, _, _ = apply_true_sets(state([seen(), seen("tyranitar", moves=("crunch",))]), [truth()])
        opp = opponent_view(s, engine)
        chomp, tyranitar = opp.team
        assert [m.id for m in chomp.moves] == ["earthquake", "outrage", "stealthrock", "swordsdance"]
        assert (chomp.item, chomp.ability, chomp.tera_type) == ("rockyhelmet", "roughskin", "steel")
        assert not (chomp.item_sampled or chomp.ability_sampled or chomp.tera_sampled)
        assert tyranitar.item_sampled and tyranitar.ability_sampled and len(tyranitar.moves) == 4


class Recorder(RandomBot):
    def __init__(self, name="Recorder"):
        super().__init__(name=name)
        self.states = []

    def choose_action(self, state):
        self.states.append(state)
        return super().choose_action(state)


def play(oracle):
    a, b = Recorder("A"), Recorder("B")
    with BattleHost() as host:
        play_battle(host, TimedAgentWrapper(a, 5), TimedAgentWrapper(b, 5), index=0, seed=4, oracle_challenger=oracle)
    return a.states, b.states


@needs_showdown
def test_the_runner_shows_the_true_team_to_the_challenger_only_and_only_when_asked():
    ours, theirs = play(True)
    assert ours and all(type(s) is OracleBattleState and len(s.oracle_opponent_team) == 6 for s in ours)
    assert all(type(s) is BattleState for s in theirs)
    ours_plain, theirs_plain = play(False)
    assert all(type(s) is BattleState for s in ours_plain + theirs_plain)


@needs_showdown
def test_the_true_team_matches_what_the_opponent_plays():
    ours, theirs = play(True)
    their_team = {m.species for m in theirs[0].team}
    assert {m.species for m in ours[0].oracle_opponent_team} == their_team
    mon = theirs[0].team[0]
    got = next(m for m in ours[0].oracle_opponent_team if m.species == mon.species)
    assert (got.item, got.ability, got.stats) == (mon.item, mon.ability, mon.stats)


def test_oracle_arceus_without_oracle_info_is_arceus(monkeypatch):
    """A plain ``BattleState`` reaches ``Arceus.choose_action`` untouched, and the settings are Arceus's."""
    seen_states = []
    monkeypatch.setattr(Arceus, "choose_action", lambda self, st: seen_states.append(st) or "ok")
    plain = state([seen()])
    agent = OracleArceus()
    assert agent.choose_action(plain) == "ok" and seen_states == [plain] and seen_states[0] is plain
    assert agent.oracle_decisions == 0
    for name in ("samples", "depth", "top_k", "samples2", "top_k_replies", "budget_ms", "speed_beliefs"):
        assert getattr(agent, name) == getattr(Arceus(), name)
    assert agent.reduce(([1.0, 2.0])) == Arceus().reduce([1.0, 2.0])


def test_oracle_arceus_searches_the_state_with_true_sets(monkeypatch):
    got = []
    monkeypatch.setattr(Arceus, "choose_action", lambda self, st: got.append(st) or "ok")
    plain = state([seen()])
    oracle = OracleBattleState.of(plain, [truth()])
    agent = OracleArceus()
    assert agent.choose_action(oracle) == "ok"
    assert type(got[0]) is BattleState and len(got[0].opponent_active.moves) == 4
    assert (agent.oracle_decisions, agent.oracle_sets_applied, agent.oracle_unmatched) == (1, 1, 0)


def test_the_hook_is_not_reachable_from_the_server_path_or_hosted_bots():
    """Only the local runner, the oracle's own files and tests name the oracle state or the oracle agent."""
    pattern = re.compile(r"OracleBattleState|oracle_from|oracle_opponent_team|arceus_oracle|OracleArceus|oracle_challenger|oracle_teams")
    allowed = {"arena/local.py", "arena/run.py", "pkmn_engine/oracle.py", "agents/arceus_oracle/agent.py",
               "agents/arceus_oracle/__init__.py", "tests/test_arceus_oracle.py"}
    hits = set()
    for sub in ("arena", "pkmn_engine", "agents", "deploy", "scripts"):
        for path in (ROOT / sub).rglob("*"):
            if path.suffix in (".py", ".js", ".ts", ".json", ".env", ".service", ".sh") and path.is_file() \
                    and pattern.search(path.read_text(errors="ignore")):
                hits.add(str(path.relative_to(ROOT)))
    assert hits <= allowed, hits - allowed


def test_from_poke_env_builds_a_plain_state():
    src = (ROOT / "pkmn_engine" / "state.py").read_text()
    assert "Oracle" not in src
