"""CrossHair targets: each function asserts a property of real repo code, and CrossHair tries to find inputs
that break an assert (symbolic execution over an SMT solver). ``test_crosshair.py`` runs
``crosshair check --analysis_kind=asserts`` on this file. "No counterexample" within the time budget
is the result; CrossHair is exhaustive only when it reports the path space as fully explored, so these
are labelled bounded searches, not proofs. Preconditions are written as early returns."""

from pkmn_engine.action import Action
from pkmn_engine.deterministic import apply_residual, battle_winner
from pkmn_engine.state import BattleField, BattleState, PokemonState, estimate_stat
from arena.bots import SHOWDOWN_USERNAME_MAX, instance_usernames
from arena.runner import showdown_username
from agents.v1_search.agent import tera_cost, TERA_COST_EARLY, TERA_COST_LATER


def residual_keeps_hp_in_range(hp: int, max_hp: int, turns: int, status: int) -> None:
    """
    pre: 1 <= max_hp <= 1000 and 0 <= hp <= max_hp and 0 <= turns <= 20 and 0 <= status <= 2
    """
    mon = PokemonState("a", ("normal",), hp, max_hp, status=("brn", "psn", "tox")[status], status_turns=turns)
    lost = apply_residual(mon)
    assert 0 <= mon.current_hp <= hp
    assert lost == hp - mon.current_hp
    assert hp == 0 or lost >= 1
    assert mon.status_turns <= max(15, turns)


def estimate_stat_is_monotone(base: int, level: int) -> None:
    """
    pre: 1 <= base <= 254 and 1 <= level <= 100
    """
    for stat in ("hp", "atk"):
        assert estimate_stat(base + 1, level, stat) >= estimate_stat(base, level, stat) >= 1


def winner_rule(alive1: int, alive2: int, size1: int, size2: int) -> None:
    """battle_winner: a side with a live Pokémon, or unseen ones, has not lost.

    pre: 0 <= alive1 <= 6 and 0 <= alive2 <= 6 and 0 <= size1 <= 6 and 0 <= size2 <= 6
    """

    def side(n_alive):
        return [PokemonState(f"m{i}", ("normal",), 5 if i < n_alive else 0, 5) for i in range(max(1, n_alive))] if n_alive else [PokemonState("x", ("normal",), 0, 5)]

    t1, t2 = side(alive1), side(alive2)
    s1 = BattleState("b", 1, t1[0], t1, t2[0], t2, BattleField(), opponent_team_size=size2 or None)
    s2 = BattleState("b", 1, t2[0], t2, t1[0], t1, BattleField(), opponent_team_size=size1 or None)
    w = battle_winner(s1, s2)
    p1_left = alive1 > 0 or size1 > len(t1)
    p2_left = alive2 > 0 or size2 > len(t2)
    assert w == (None if p1_left and p2_left else "p1" if p1_left else "p2" if p2_left else "draw")


def tera_cost_is_a_step_down(turn: int) -> None:
    """
    pre: -1000 <= turn <= 1000
    """
    assert tera_cost(turn) == (TERA_COST_EARLY if turn <= 2 else TERA_COST_LATER)
    assert tera_cost(turn) > 0
    assert tera_cost(turn + 1) <= tera_cost(turn)


def create_switch_is_idempotent(n: int) -> None:
    """
    pre: 0 <= n <= 6
    """
    a = Action.create_switch(n)
    assert Action.create_switch(a.choice) == a and not a.terastallize


def instance_names_fit_showdown(count: int) -> None:
    """
    pre: 1 <= count <= 99
    """
    try:
        names = instance_usernames("Mewtwo", count)
    except ValueError:
        assert False, "Mewtwo copies must always be valid"
    assert len(set(names)) == count and all(len(n) <= SHOWDOWN_USERNAME_MAX for n in names)
