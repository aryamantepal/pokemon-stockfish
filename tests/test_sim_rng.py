import threading
import time

from agents.max_power.agent import MaxPowerBot
from agents.v0_heuristic.agent import HeuristicBot
from arena.runner import TimedAgentWrapper, new_battle_clock, run_tournament
from arena.sim import AgentForfeit, BattleSimulator
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState, MoveInfo, PokemonState


def _summary(res):
    return (res.winner, res.turns, res.p1_fainted, res.p2_fainted, tuple(res.protocol))


def test_same_seed_replays_identical_battle():
    a = BattleSimulator(seed=123).run_battle(HeuristicBot("A"), MaxPowerBot("B"))
    b = BattleSimulator(seed=123).run_battle(HeuristicBot("A"), MaxPowerBot("B"))
    assert _summary(a) == _summary(b)


def test_different_seeds_vary_outcomes():
    logs = {
        tuple(BattleSimulator(seed=s).run_battle(HeuristicBot("A"), MaxPowerBot("B")).protocol)
        for s in range(10)
    }
    assert len(logs) > 1


def test_terastallization_is_once_per_side():
    class AlwaysTera(BaseAgent):
        def choose_action(self, state):
            if state.force_switch or state.active_pokemon is None:
                return state.get_legal_actions()[0]
            assert state.can_terastallize == self.can_tera_expected
            move = state.active_pokemon.moves[0].id
            self.can_tera_expected = False
            return Action.create_move(move, terastallize=True)

    bot = AlwaysTera("Tera")
    bot.can_tera_expected = True
    res = BattleSimulator(seed=1).run_battle(bot, MaxPowerBot("B"))
    assert res.turns > 1


def test_hung_agent_forfeits_and_tournament_completes():
    stop = threading.Event()

    class Hangs(BaseAgent):
        def choose_action(self, state):
            stop.wait()  # Never returns until the test releases it
            return state.get_legal_actions()[0]

    try:
        start = time.perf_counter()
        stats = run_tournament(
            Hangs("Hangs"), MaxPowerBot("B"), matches=3, seed=0,
            timeout_seconds=0.05, reset_timeout_seconds=0.2,
        )
        elapsed = time.perf_counter() - start
    finally:
        stop.set()

    assert stats.total_matches == 3
    assert stats.benchmark_wins == 3
    assert stats.challenger_forfeits == 3
    # Battle 1: 3 timeouts. Battle 2: waits out the reset budget once. Battle 3: forfeits immediately.
    assert stats.challenger_timeouts == 3
    assert elapsed < 2.0


def test_timeout_plays_random_legal_move_before_forfeit():
    class Slow(BaseAgent):
        def choose_action(self, state):
            time.sleep(0.05)
            return state.get_legal_actions()[0]

    timed = TimedAgentWrapper(Slow("Slow"), timeout_seconds=0.005, max_consecutive_timeouts=10, seed=0)
    state = BattleState(
        battle_id="b",
        turn_number=1,
        active_pokemon=None,
        team=[
            PokemonState(species="A", types=("normal",), current_hp=1, max_hp=1),
            PokemonState(species="B", types=("normal",), current_hp=1, max_hp=1),
        ],
        opponent_active=None,
        opponent_revealed_team=[],
        field=None,
        force_switch=True,
    )
    act = timed.choose_action(state)
    assert timed.timeout_count == 1
    assert act in state.get_legal_actions()


def test_missed_deadlines_are_kept_per_battle(caplog):
    class Slow(BaseAgent):
        def choose_action(self, state):
            if state.battle_id == "slow":
                time.sleep(0.3)
            return None if state.battle_id == "none" else Action.create_move("struggle")

    timed = TimedAgentWrapper(Slow("Slow"), timeout_seconds=0.1, max_consecutive_timeouts=10)
    with caplog.at_level("WARNING"):
        timed.choose_action(BattleState("slow", 7, None, [], None, [], None))
        time.sleep(0.4)  # let the abandoned call finish, or the next decision waits on it and misses too
        timed.choose_action(BattleState("none", 2, None, [], None, [], None))
    timed.choose_action(BattleState("fast", 1, None, [], None, [], None))
    timed.note_random_move("fast")  # e.g. the adapter replaced an illegal choice
    assert "in slow, turn 7" in caplog.text and "no action in none, turn 2" in caplog.text
    slow = timed.pop_battle_clock("slow")
    assert (slow["timeouts"], slow["random_moves"], slow["forfeited"]) == (1, 1, False)
    assert slow["max_decision_ms"] >= 100
    assert (timed.pop_battle_clock("none")["timeouts"], timed.battle_clocks["fast"]["random_moves"]) == (0, 1)
    assert timed.pop_battle_clock("fast")["timeouts"] == 0
    assert timed.battle_clocks == {}
    assert timed.pop_battle_clock("never-played") == new_battle_clock()


def test_forfeit_raised_after_consecutive_timeouts():
    class Slow(BaseAgent):
        def choose_action(self, state):
            time.sleep(0.2)
            return Action.create_move("struggle")

    timed = TimedAgentWrapper(Slow("Slow"), timeout_seconds=0.01, max_consecutive_timeouts=2)
    state = BattleState("b", 1, None, [], None, [], None)
    timed.choose_action(state)
    try:
        timed.choose_action(state)
        raise AssertionError("expected forfeit")
    except AgentForfeit as e:
        assert e.agent is timed
    assert timed.pop_battle_clock("b")["forfeited"]


def test_agent_cannot_mutate_live_battle_state():
    class Cheater(BaseAgent):
        def choose_action(self, state):
            if state.opponent_active is not None:
                state.opponent_active.current_hp = 0
            return state.get_legal_actions()[0]

    class Honest(BaseAgent):
        def choose_action(self, state):
            return state.get_legal_actions()[0]

    cheat = BattleSimulator(seed=3).run_battle(
        TimedAgentWrapper(Cheater("P")), TimedAgentWrapper(MaxPowerBot("B")), battle_id="x"
    )
    honest = BattleSimulator(seed=3).run_battle(
        TimedAgentWrapper(Honest("P")), TimedAgentWrapper(MaxPowerBot("B")), battle_id="x"
    )
    assert _summary(cheat) == _summary(honest)


def test_agent_exceptions_are_logged(caplog):
    class Crasher(BaseAgent):
        def choose_action(self, state):
            raise RuntimeError("boom")

    timed = TimedAgentWrapper(Crasher("Crasher"))
    with caplog.at_level("WARNING"):
        act = timed.choose_action(BattleState("b", 1, None, [], None, [], None))
    assert act.choice == "struggle"
    assert timed.error_count == 1
    assert "boom" in caplog.text


def _switch_state():
    return BattleState(
        battle_id="b",
        turn_number=1,
        active_pokemon=None,
        team=[PokemonState(species="A", types=("normal",), current_hp=1, max_hp=1)],
        opponent_active=None,
        opponent_revealed_team=[],
        field=None,
        force_switch=True,
    )


def test_one_slow_call_does_not_cascade_into_forfeit():
    calls = []

    class SlowOnce(BaseAgent):
        def choose_action(self, state):
            calls.append(1)
            if len(calls) == 1:
                time.sleep(0.08)  # Just over the budget, once
            return state.get_legal_actions()[0]

    timed = TimedAgentWrapper(SlowOnce("S"), timeout_seconds=0.05, max_consecutive_timeouts=2)
    timed.choose_action(_switch_state())  # times out
    timed.choose_action(_switch_state())  # old call finishes within this turn's budget; new call runs
    timed.choose_action(_switch_state())
    assert timed.timeout_count == 1
    assert timed.forfeit_count == 0
    assert len(calls) == 3


def test_slow_last_move_does_not_forfeit_next_battle():
    class SlowOnce(BaseAgent):
        slow = True

        def choose_action(self, state):
            if self.slow:
                self.slow = False
                time.sleep(0.08)
            return state.get_legal_actions()[0]

    timed = TimedAgentWrapper(SlowOnce("S"), timeout_seconds=0.05, reset_timeout_seconds=1.0)
    timed.choose_action(_switch_state())  # times out, call still running
    timed.reset("next-battle")  # must wait for it rather than forfeit
    assert timed.forfeit_count == 0


def test_slow_reset_is_allowed_up_to_reset_budget():
    class SlowSetup(BaseAgent):
        def reset(self, battle_id):
            time.sleep(0.1)  # e.g. loading model weights

        def choose_action(self, state):
            return state.get_legal_actions()[0]

    timed = TimedAgentWrapper(SlowSetup("S"), timeout_seconds=0.05, reset_timeout_seconds=1.0)
    timed.reset("b")
    timed.choose_action(_switch_state())
    assert timed.timeout_count == 0
    assert timed.forfeit_count == 0


def test_both_agents_reset_even_if_first_forfeits():
    resets = []

    class HangsInReset(BaseAgent):
        def reset(self, battle_id):
            time.sleep(0.3)

        def choose_action(self, state):
            return state.get_legal_actions()[0]

    class Recorder(MaxPowerBot):
        def reset(self, battle_id):
            resets.append(battle_id)

    res = BattleSimulator(seed=0).run_battle(
        TimedAgentWrapper(HangsInReset("H"), reset_timeout_seconds=0.05),
        Recorder("R"),
        battle_id="b1",
    )
    assert res.forfeited_by == "H"
    assert res.winner == "R"
    assert resets == ["b1"]


def test_missed_moves_appear_in_replay_protocol():
    def mon(name):
        return PokemonState(
            species=name,
            types=("normal",),
            current_hp=5000,
            max_hp=5000,
            moves=[MoveInfo(id="inaccurate", name="Inaccurate", type="normal", base_power=10, accuracy=0.3, category="physical")],
        )

    res = BattleSimulator(max_turns=10, seed=7).run_battle(
        MaxPowerBot("A"), MaxPowerBot("B"), team1=[mon("X")], team2=[mon("Y")]
    )
    assert any(line.startswith("|-miss|") for line in res.protocol)


def test_status_and_full_paralysis_appear_in_replay_protocol():
    def mon(name, move):
        return PokemonState(species=name, types=("normal",), current_hp=5000, max_hp=5000, moves=[move])

    twave = MoveInfo(id="thunderwave", name="Thunder Wave", type="electric", base_power=0, accuracy=1.0, category="status", status="par")
    tackle = MoveInfo(id="tackle", name="Tackle", type="normal", base_power=40, accuracy=1.0, category="physical")
    res = BattleSimulator(max_turns=20, seed=0).run_battle(
        MaxPowerBot("A"), MaxPowerBot("B"), team1=[mon("X", twave)], team2=[mon("Y", tackle)]
    )
    assert any(line.startswith("|-status|p2a: Y|par") for line in res.protocol)
    assert any(line.startswith("|cant|p2a: Y|par") for line in res.protocol)
