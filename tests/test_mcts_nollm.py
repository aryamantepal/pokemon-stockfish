"""MCTSNoLLM tests. They run on the fast sim, so they need no Node and cost nothing."""

import gc
import math
import time
import urllib.request

import pytest

import arena.llm
from agents.mcts_nollm import search
from agents.mcts_nollm.agent import MCTSNoLLM
from arena.runner import load_agent_from_path
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.showdown_sim import SampledSet
from pkmn_engine.state import BattleField, BattleState
from tests.test_pokechamp import lethal_position, mon, move


@pytest.fixture(autouse=True)
def collector_on():
    """A decision leaves the cyclic collector off until the next one frees its tree; don't let that leak into other tests."""
    gc.enable()
    yield
    gc.enable()


def agent(**env):
    bot = MCTSNoLLM()
    bot._engine = DeterministicEngine(seed=42)
    bot.settings = search.Settings(**env)
    bot.reset("b1")
    return bot


def decide(seed=0, iterations=300, state=None):
    state = state or lethal_position()
    action, tree = search.mcts(state, DeterministicEngine(seed=42), seed=seed, max_iterations=iterations)
    return action, tree


def test_finds_the_ko():
    action, _ = decide()
    assert action == Action.create_move("shadowball")


def test_the_agent_returns_a_legal_action():
    state = lethal_position()
    bot = agent(budget_ms=100)
    assert bot.choose_action(state) in state.get_legal_actions()


def test_respects_the_budget():
    bot = agent(budget_ms=150)
    started = time.monotonic()
    bot.choose_action(lethal_position())
    assert 0.1 < time.monotonic() - started < 0.6


def test_respects_the_budget_on_an_injected_clock():
    ticks = iter(range(10_000))
    _, tree = search.mcts(lethal_position(), DeterministicEngine(seed=42), search.Settings(budget_ms=3000),
                          clock=lambda: float(next(ticks)))
    assert 1 <= tree.iterations < 10  # the clock moves 1 s per read, so about 3 iterations fit


def test_does_not_start_an_iteration_the_slowest_one_says_would_overrun():
    class Clock:
        """Each read is 4 s after the last, so each iteration takes 4 s."""

        def __init__(self):
            self.now = -4.0

        def __call__(self):
            self.now += 4.0
            return self.now

    tree = search.MCTS(lethal_position(), DeterministicEngine(seed=42))
    clock = Clock()
    tree.run(deadline=14.0, clock=clock)
    # reads at 0, 4, 8, 12: the iteration begun at 8 s ends at 12 s, but one begun at 12 s would end at 16 s, past the deadline
    assert tree.iterations == 2 and tree.slowest == 4.0


def test_the_garbage_collector_is_off_for_the_decision_and_back_on_after():
    seen = []

    class Engine(DeterministicEngine):
        def step(self, *args):
            seen.append(gc.isenabled())
            return super().step(*args)

    bot = MCTSNoLLM()
    bot._engine = Engine(seed=42)
    bot.settings = search.Settings(budget_ms=50)
    assert gc.isenabled()
    try:
        bot.choose_action(lethal_position())
        assert seen and not any(seen)
        assert not gc.isenabled()  # still off: the tree is alive until the next decision (or reset, or close) frees it
        assert bot._tree is not None
        bot.reset("b2")
        assert gc.isenabled() and bot._tree is None
    finally:
        gc.enable()


def test_the_next_decision_frees_the_last_tree_and_turns_the_collector_back_on_when_it_ends():
    bot = MCTSNoLLM()
    bot._engine = DeterministicEngine(seed=42)
    bot.settings = search.Settings(budget_ms=20)
    try:
        bot.choose_action(lethal_position())
        first = bot._tree
        bot.choose_action(lethal_position())
        assert bot._tree is not first
        bot.close()
        assert gc.isenabled() and bot._tree is None
    finally:
        gc.enable()


def test_the_garbage_collector_comes_back_on_when_the_search_raises():
    class Broken(DeterministicEngine):
        def step(self, *args):
            raise RuntimeError("boom")

    bot = MCTSNoLLM()
    bot._engine = bot.fallback = Broken(seed=1)
    with pytest.raises(RuntimeError):
        bot.choose_action(lethal_position())
    assert gc.isenabled()


def test_always_runs_one_iteration():
    _, tree = search.mcts(lethal_position(), DeterministicEngine(seed=42), search.Settings(budget_ms=0))
    assert tree.iterations == 1


def test_never_calls_an_llm(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("an LLM or network call was made")

    monkeypatch.setattr(arena.llm.LLMClient, "__init__", boom)
    monkeypatch.setattr(arena.llm.LLMClient, "chat", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    state = lethal_position()
    assert agent(budget_ms=100).choose_action(state) in state.get_legal_actions()


def test_a_forced_switch_takes_searchbots_path():
    fainted = mon("Pikachu", ("electric",), hp=0)
    grass = mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass", 75)])
    fire = mon("Charmander", ("fire",), moves=[move("ember", "fire", 40)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water", 90)])
    state = BattleState("b1", 3, fainted, [fainted, fire, grass], opp, [opp], BattleField(), force_switch=True)
    assert agent(budget_ms=100).choose_action(state).choice == "bulbasaur"


def test_a_forced_switch_inside_the_tree_costs_no_turn():
    """Squirtle's Surf KOs the only mon we have on the field; we must switch in the next node, and that step is not a turn."""
    weak = mon("Pikachu", ("electric",), hp=1, spe=50, moves=[move("thundershock", "electric", 40)])
    bench = mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass", 75)])
    opp = mon("Squirtle", ("water",), spe=300, moves=[move("surf", "water", 120)])
    state = BattleState("b1", 3, weak, [weak, bench], opp, [opp], BattleField())
    action, tree = decide(state=state, iterations=200)
    assert action in state.get_legal_actions()
    forced = [c for e in tree.root.edges.values() for c in e.children if c.node is not None and c.node.state.force_switch]
    assert forced, "no child reached a forced switch"
    for child in forced:
        assert child.node.turns_left == child.turns_left == search.DEPTH - 1  # the switch-in step below it is free
        assert len(child.node.theirs) == 1  # the engine ignores the opponent's choice, so it has one stand-in


def test_deterministic_for_a_fixed_seed_and_iterations():
    a = [decide(seed=7)[0] for _ in range(2)]
    assert a[0] == a[1]
    trees = [decide(seed=7)[1] for _ in range(2)]
    assert trees[0].root.our_n == trees[1].root.our_n
    assert trees[0].root.our_sum == pytest.approx(trees[1].root.our_sum)


def test_double_progressive_widening_limits_the_children_per_edge():
    _, tree = decide(state=long_position(), iterations=400)
    seen = 0
    stack = [tree.root]
    while stack:
        node = stack.pop()
        for edge in node.edges.values():
            assert len(edge.children) <= math.ceil(search.DPW_K * edge.visits ** search.DPW_ALPHA)
            seen += len(edge.children) > 1
            stack.extend(c.node for c in edge.children if c.node is not None)
    assert seen, "no edge ever widened"


def long_position():
    """Neither side can KO the other in two turns."""
    a = mon("Snorlax", ("normal",), moves=[move("bodyslam", "normal", 40), move("rest", "psychic", 0)])
    b = mon("Blissey", ("normal",), moves=[move("seismictoss", "fighting", 40)])
    return BattleState("b1", 1, a, [a], b, [b], BattleField())


def test_search_depth_is_capped():
    _, tree = decide(state=long_position(), iterations=400)

    def depth(node):
        return max((1 + depth(c.node) for e in node.edges.values() for c in e.children if c.node is not None), default=0)

    assert 1 <= depth(tree.root) <= search.DEPTH - 1  # the leaves of a depth-2 tree are children, not nodes


def test_visits_add_up():
    _, tree = decide(iterations=250)
    root = tree.root
    assert root.visits == sum(root.our_n) == sum(root.their_n) == tree.iterations == 250
    assert sum(e.visits for e in root.edges.values()) == 250


def test_settings_come_from_the_environment(monkeypatch):
    for name in ("MCTS_BUDGET_MS", "MCTS_DEPTH", "MCTS_K", "MCTS_ALPHA", "MCTS_C", "MCTS_SCALE"):
        monkeypatch.delenv(name, raising=False)
    assert search.Settings.from_env() == search.Settings()
    assert search.Settings().budget_ms == 8000
    monkeypatch.setenv("MCTS_BUDGET_MS", "400")
    monkeypatch.setenv("MCTS_DEPTH", "3")
    monkeypatch.setenv("MCTS_ALPHA", "")
    settings = search.Settings.from_env()
    assert (settings.budget_ms, settings.depth, settings.alpha) == (400, 3, search.DPW_ALPHA)


def test_a_failing_engine_falls_back_to_the_fast_sim():
    class Broken(DeterministicEngine):
        def step(self, *args):
            raise RuntimeError("the Showdown sim process failed")

    bot = MCTSNoLLM()
    bot._engine = Broken(seed=1)
    bot.settings = search.Settings(budget_ms=100)
    state = lethal_position()
    assert bot.choose_action(state) in state.get_legal_actions()


def test_loads_from_path():
    bot = load_agent_from_path("agents/mcts_nollm/agent.py")
    assert type(bot).__name__ == "MCTSNoLLM"
    assert bot._engine is None  # loading must not start Node


# --- MCTS_RESAMPLE=iteration ---

HIDDEN_POOL = ("flamethrower", "icebeam", "thunderbolt", "earthquake", "surf", "focusblast")


class SamplingEngine(DeterministicEngine):
    """The fast sim, plus ``sample_sets``: each Pokémon gets two moves it doesn't list, drawn from a pool the way Showdown's sets are."""

    def __init__(self, seed=42):
        super().__init__(seed=seed)
        self.draws = 0

    def sample_sets(self, mons):
        self.draws += 1
        return [SampledSet([move(m, "normal", 60) for m in self.rng.sample(HIDDEN_POOL, 2)], "") for _ in mons]


def resample_search(seed=0, iterations=300, mode="iteration", state=None, engine=None):
    engine = engine or SamplingEngine()
    return search.mcts(state or lethal_position(), engine, search.Settings(resample=mode), seed=seed, max_iterations=iterations)


def test_resample_returns_a_legal_action():
    state = lethal_position()
    action, tree = resample_search(state=state)
    assert action in state.get_legal_actions()
    assert tree.resample


def test_resample_still_finds_the_ko():
    action, _ = resample_search()
    assert action == Action.create_move("shadowball")


def test_resample_draws_a_set_every_iteration_and_decision_mode_draws_one():
    engine = SamplingEngine()
    resample_search(iterations=50, engine=engine)
    assert engine.draws == 51  # the root's own draw, then one per iteration
    engine = SamplingEngine()
    _, tree = resample_search(iterations=50, mode="decision", engine=engine)
    assert engine.draws == 1 and not tree.resample


def test_different_seeds_give_different_draws_and_each_iteration_a_new_one():
    class Recording(SamplingEngine):
        def sample_sets(self, mons):
            drawn = super().sample_sets(mons)
            self.log.append(tuple(sorted(m.id for m in drawn[0].moves)))
            return drawn

    def draws(seed):
        engine = Recording()
        engine.log = []
        resample_search(seed=seed, iterations=40, engine=engine)
        return engine.log

    one, two = draws(1), draws(2)
    assert one != two
    assert len(set(one)) > 3  # 15 pairs are possible; the draws are not one repeated set


def test_replies_seen_in_later_draws_join_the_root():
    _, tree = resample_search(iterations=200)
    seen = {a.choice for a in tree.root.theirs}
    assert "psychic" in seen  # revealed
    assert len(seen & set(HIDDEN_POOL)) > 2  # one draw holds only two of them
    assert len(tree.root.their_n) == len(tree.root.their_sum) == len(tree.root.their_avail) == len(tree.root.theirs)


def test_availability_counts():
    _, tree = resample_search(iterations=300)
    root = tree.root
    revealed = root.their_index[Action.create_move("psychic")]
    assert root.their_avail[revealed] == tree.iterations  # legal in every draw
    for k, action in enumerate(root.theirs):
        assert root.their_n[k] <= root.their_avail[k] <= tree.iterations  # a reply is picked only where it was legal
        if action.choice in HIDDEN_POOL:
            assert root.their_avail[k] < tree.iterations  # held by some draws only
    # every iteration finds exactly 3 legal replies: psychic and two drawn moves
    assert sum(root.their_avail) == 3 * tree.iterations
    assert root.visits == sum(root.our_n) == sum(root.their_n) == tree.iterations


def test_a_reply_is_never_picked_when_the_draw_lacks_it():
    class Strict(SamplingEngine):
        def step(self, state1, state2, a1, a2):
            assert any(m.id == a2.choice for m in state2.active_pokemon.moves), f"{a2} is not legal in this draw"
            return super().step(state1, state2, a1, a2)

    resample_search(iterations=200, engine=Strict())


def test_resample_without_sample_sets_keeps_one_draw():
    _, tree = resample_search(engine=DeterministicEngine(seed=42))
    assert not tree.resample
    assert all(n == 0 for n in tree.root.their_avail)


def test_resample_is_off_for_a_forced_switch_at_the_root():
    fainted = mon("Pikachu", ("electric",), hp=0)
    bench = mon("Bulbasaur", ("grass",), moves=[move("gigadrain", "grass", 75)])
    opp = mon("Squirtle", ("water",), moves=[move("surf", "water", 90)])
    state = BattleState("b1", 3, fainted, [fainted, bench], opp, [opp], BattleField(), force_switch=True)
    assert not search.MCTS(state, SamplingEngine(), search.Settings(resample="iteration")).resample


def test_resample_respects_the_budget_and_never_calls_an_llm(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("an LLM or network call was made")

    monkeypatch.setattr(arena.llm.LLMClient, "__init__", boom)
    monkeypatch.setattr(arena.llm.LLMClient, "chat", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    bot = agent(budget_ms=150, resample="iteration")
    bot._engine = SamplingEngine()
    started = time.monotonic()
    state = lethal_position()
    assert bot.choose_action(state) in state.get_legal_actions()
    assert 0.1 < time.monotonic() - started < 0.6


def test_resample_is_deterministic_for_a_fixed_seed():
    a, b = resample_search(seed=5)[1], resample_search(seed=5)[1]
    assert a.root.our_n == b.root.our_n and a.root.their_avail == b.root.their_avail


def test_resample_setting_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("MCTS_RESAMPLE", raising=False)
    assert search.Settings.from_env().resample == "decision"
    monkeypatch.setenv("MCTS_RESAMPLE", "Iteration")
    assert search.Settings.from_env().resample == "iteration"
    monkeypatch.setenv("MCTS_RESAMPLE", "sometimes")
    with pytest.raises(ValueError):
        search.Settings.from_env()
