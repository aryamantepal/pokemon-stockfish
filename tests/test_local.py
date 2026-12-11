"""The local runner (arena/local.py): what each side sees, the result format, the clock, and seeds."""

import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from agents.random.agent import RandomBot
from arena.local import BattleHost, HostError, Seat, play_battle, run_local_tournament
from arena.runner import FALLBACK_FIELDS, TimedAgentWrapper, battle_record, new_battle_clock
from pkmn_engine.agent import BaseAgent
from pkmn_engine.showdown_sim import available

needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


class Spy(RandomBot):
    """A random player that keeps every state it is shown."""

    def __init__(self, name="Spy"):
        super().__init__(name=name)
        self.states = []

    def choose_action(self, state):
        self.states.append(state)
        return super().choose_action(state)


class Sleeper(BaseAgent):
    """Takes longer than any clock."""

    def choose_action(self, state):
        time.sleep(5)
        return state.get_legal_actions()[0]


@pytest.fixture(scope="module")
def host():
    with BattleHost() as h:
        yield h


@pytest.fixture(scope="module")
def pool():
    with ThreadPoolExecutor(max_workers=2) as p:
        yield p


def play(host, pool, a, b, **kwargs):
    ta, tb = TimedAgentWrapper(a, kwargs.pop("timeout", 0.5)), TimedAgentWrapper(b, kwargs.pop("timeout", 0.5))
    return ta, tb, play_battle(host, ta, tb, index=kwargs.pop("index", 0), pool=pool, **kwargs)


# --- Seat.feed, with no simulator -------------------------------------------------------------------


class FakeBattle:
    battle_tag = "battle-test-1"
    wait = False
    finished = False

    def __init__(self):
        self.parsed, self.requests, self.winner = [], [], None

    def parse_message(self, parts):
        self.parsed.append(parts)

    def parse_request(self, request, strict):
        self.requests.append(request)

    def won_by(self, name):
        self.winner, self.finished = name, True

    def tied(self):
        self.finished = True


def seat():
    return Seat("p1", FakeBattle(), TimedAgentWrapper(RandomBot()))


def test_feed_treats_a_request_as_a_decision_to_make():
    s = seat()
    s.feed(['|request|{"active": []}'])
    assert s.needs_choice and s.battle.requests == [{"active": []}]


def test_feed_waits_when_the_request_says_wait():
    s = seat()
    s.battle.wait = True
    s.feed(['|request|{"wait": true}'])
    assert not s.needs_choice


def test_feed_decides_again_after_a_rejected_choice():
    s = seat()
    s.feed(['|request|{"active": []}'])
    s.needs_choice = False
    s.feed(["|error|[Unavailable choice] Can't move: Disable"])
    assert s.needs_choice


def test_feed_ends_the_decisions_at_the_win_line():
    s = seat()
    s.needs_choice = True
    s.feed(["|win|Someone"])
    assert s.battle.winner == "Someone" and not s.needs_choice


def test_feed_skips_what_pokeenv_skips():
    s = seat()
    s.feed(["|t:|1795728314", "plain chat text", "|move|p1a: A|Tackle|p2a: B", "|"])
    assert [p[1] for p in s.battle.parsed] == ["move", ""]


# --- real battles -----------------------------------------------------------------------------------


@needs_showdown
def test_a_side_is_shown_only_its_own_team(host):
    """Each side's lines hold its own request and no other: the other team's unrevealed Pokémon never appear."""
    first = host.start("gen9randombattle", 11, [{"name": "A", "team": None}, {"name": "B", "team": None}])
    lines = {side: list(first["msgs"][side]) for side in ("p1", "p2")}
    requests = {s: [json.loads(l.split("|", 2)[2]) for l in lines[s] if l.startswith("|request|")] for s in lines}
    teams = {s: {m["details"].split(",")[0] for m in requests[s][0]["side"]["pokemon"]} for s in lines}
    assert all(len(t) == 6 for t in teams.values())
    for me, other in (("p1", "p2"), ("p2", "p1")):
        assert len(requests[me]) == 1 and requests[me][0]["side"]["id"] == me
        switched_in = {l.split("|")[3].split(",")[0] for l in lines[me] if l.startswith("|switch|") and l.split("|")[2].startswith(other)}
        assert len(switched_in) == 1  # just the opponent's lead
        # Nothing but the lead, and no second request, tells this side about the other team (the two teams can
        # share a species, so the check is on the lines about the other side, not on names)
        assert not [l for l in lines[me] if l.startswith("|poke|") or l.startswith("|showteam|")]
        assert len(teams[other] - switched_in) == 5
        # The opponent's HP is a percentage in this side's lines; its own is exact
        opp_hp = [l.split("|")[4] for l in lines[me] if l.startswith("|switch|") and l.split("|")[2].startswith(other)]
        assert opp_hp == ["100/100"]


@needs_showdown
def test_the_state_an_agent_sees_hides_the_opponents_team(host, pool):
    a, b = Spy("A"), Spy("B")
    ta, tb, result = play(host, pool, a, b, seed=3)
    assert result.record["outcome"] in ("win", "loss", "draw")
    first_a, first_b = a.states[0], b.states[0]
    for mine, theirs in ((first_a, first_b), (first_b, first_a)):
        assert mine.turn_number == 1
        assert len(mine.team) == 6 and all(len(m.moves) == 4 for m in mine.team)
        assert mine.opponent_team_size == 6
        assert [m.species for m in mine.opponent_revealed_team] == [theirs.active_pokemon.species]  # only their lead
        assert mine.opponent_active.moves == []  # nothing revealed yet
        assert mine.opponent_active.max_hp != 0
    # Later on, whatever is known about the opponent was seen: revealed species and moves came from the protocol
    for mine, theirs_all in ((a.states, b.states), (b.states, a.states)):
        true_moves = {m.id for t in theirs_all[0].team for m in t.moves}
        true_species = {t.species for t in theirs_all[0].team}
        for state in mine:
            assert {m.species for m in state.opponent_revealed_team} <= true_species
            assert {mv.id for m in state.opponent_revealed_team for mv in m.moves} <= true_moves
        assert len(mine[-1].opponent_revealed_team) <= 6
        assert max(len(s.opponent_revealed_team) for s in mine) <= 1 + len(mine)


@needs_showdown
def test_the_record_has_the_server_paths_fields(host, pool):
    ta, tb, result = play(host, pool, RandomBot("A"), RandomBot("B"), seed=5)
    reference = battle_record("battle-x", "gen9randombattle", ta, "B", "win", 1, new_battle_clock())
    assert set(reference) <= set(result.record)
    assert set(result.record) - set(reference) == set(FALLBACK_FIELDS)  # the fallback fields are all it adds
    assert result.record["challenger_fallbacks"] == result.record["benchmark_fallbacks"] == 0
    r = result.record
    assert r["format"] == "gen9randombattle" and r["challenger"] == "A" and r["benchmark"] == "B"
    assert isinstance(r["turns"], int) and r["turns"] > 0 and r["unplayed"] is False
    assert r["timeouts"] == r["random_moves"] == r["agent_exceptions"] == 0
    json.dumps(r)


@needs_showdown
def test_jsonl_from_a_tournament(tmp_path):
    out = tmp_path / "r.jsonl"
    stats = run_local_tournament("random", "random", matches=4, workers=2, seed=1, results_jsonl=str(out))
    rows = [json.loads(l) for l in out.read_text().splitlines()]
    assert len(rows) == stats.total_matches == 4
    assert {r["battle_id"] for r in rows} == {f"battle-gen9randombattle-{i}" for i in range(1, 5)}
    assert all(set(r) >= {"outcome", "turns", "latency_mean_ms", "latency_max_ms", "timeouts", "random_moves", "agent_exceptions", "unplayed"} for r in rows)
    assert stats.challenger_wins + stats.benchmark_wins + stats.draws == 4
    assert stats.tera_turns is not None and len(stats.tera_turns) == 4


@needs_showdown
def test_a_run_from_a_later_battle_replays_the_same_battles(tmp_path):
    """--first-battle: battle 3 of a run from 3 is battle 3 of a run from 1 (deterministic agents, same seed)."""
    full, tail = tmp_path / "full.jsonl", tmp_path / "tail.jsonl"
    run_local_tournament("max-power", "max-power", matches=4, workers=1, seed=5, results_jsonl=str(full))
    run_local_tournament("max-power", "max-power", matches=2, workers=1, seed=5, results_jsonl=str(tail), first_battle=3)
    rows = {r["battle_id"]: r for r in map(json.loads, full.read_text().splitlines())}
    later = [json.loads(l) for l in tail.read_text().splitlines()]
    assert sorted(r["battle_id"] for r in later) == ["battle-gen9randombattle-3", "battle-gen9randombattle-4"]
    for r in later:
        assert (r["outcome"], r["turns"]) == (rows[r["battle_id"]]["outcome"], rows[r["battle_id"]]["turns"])


@needs_showdown
def test_missed_deadlines_play_random_moves_then_forfeit(host, pool):
    """The clock policy of TimedAgentWrapper: each miss is a random move, the third in a row forfeits."""
    ta, tb, result = play(host, pool, Sleeper("Slow"), RandomBot("Fast"), timeout=0.05, seed=9)
    r = result.record
    assert r["outcome"] == "loss"
    assert r["timeouts"] == 3 and r["random_moves"] == 3
    assert result.challenger_clock["forfeited"] and ta.forfeit_count == 1
    assert r["latency_max_ms"] < 1000  # the harness stopped waiting at the deadline


@needs_showdown
def test_a_stalled_battle_is_flagged(host, pool):
    ta, tb, result = play(host, pool, RandomBot("A"), RandomBot("B"), battle_timeout_seconds=-1, seed=2)
    assert result.stalled


@needs_showdown
def test_the_seed_fixes_the_teams(host, pool):
    def lead_team(seed):
        first = host.start("gen9randombattle", seed, [{"name": "A", "team": None}, {"name": "B", "team": None}])
        request = next(l for l in first["msgs"]["p1"] if l.startswith("|request|"))
        return [m["details"] for m in json.loads(request.split("|", 2)[2])["side"]["pokemon"]]

    assert lead_team(21) == lead_team(21)
    assert lead_team(21) != lead_team(22)


@needs_showdown
def test_sides_alternate_between_battles(host, pool):
    def challenger_side(index):
        ta, tb, result = play(host, pool, RandomBot("A"), RandomBot("B"), index=index, seed=4, keep_protocol=True)
        players = [l.split("|") for l in result.protocol if l.startswith("|player|")]
        return next(p[2] for p in players if p[3] == "ChallengerBot"), result.record["battle_id"]

    assert challenger_side(0) == ("p1", "battle-gen9randombattle-1")
    assert challenger_side(1) == ("p2", "battle-gen9randombattle-2")


@needs_showdown
def test_team_preview_gets_an_order_without_asking_the_agent(host, pool, caplog):
    from arena.trainers import trainer_formats, trainer_team

    fmt = sorted(f for f in trainer_formats() if f.endswith("lv50"))[0]
    team = trainer_team(fmt)
    a, b = Spy("A"), Spy("B")
    with caplog.at_level("INFO", logger="arena.local"):
        _, _, result = play(host, pool, a, b, battle_format=fmt, seed=5, challenger_team=team, benchmark_team=team)
    assert not [r.getMessage() for r in caplog.records if "rejected" in r.getMessage()]
    assert result.record["outcome"] in ("win", "loss")
    assert a.states and b.states and min(s.turn_number for s in a.states + b.states) >= 1  # never asked at turn 0


class BrokenHost:
    """A battle host whose battles always fail, as when Node dies."""

    restarts = 0

    def start(self, *args, **kwargs):
        raise HostError("the battle host exited")

    def restart(self):
        self.restarts += 1


def test_a_battle_that_fails_in_the_runner_is_dropped_and_the_host_restarted(monkeypatch):
    import arena.local as local

    host = BrokenHost()
    challenger, benchmark = TimedAgentWrapper(RandomBot("A"), 0.5), TimedAgentWrapper(RandomBot("B"), 0.5)
    config = dict(battle_format="gen9randombattle", seed=None, challenger_team=None, benchmark_team=None,
                  battle_timeout_seconds=60.0)
    with ThreadPoolExecutor(max_workers=2) as threads:
        monkeypatch.setattr(local, "_worker", dict(config=config, challenger=challenger, benchmark=benchmark, host=host,
                                                   pool=threads))
        assert local._play_index(0) is None
    assert host.restarts == 1
