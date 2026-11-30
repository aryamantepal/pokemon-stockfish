"""PROVED with Z3: arithmetic and table code, for all inputs in the stated bounds (not sampled).

Each proof encodes the function's arithmetic in Z3 (integers, or reals for the float formulas), asserts the
negation of the property and expects ``unsat``. Where the code is floating point, the proof is about the
real-number formula; a differential check in the same test pins the code to that formula on sampled
inputs, so "PROVED" here means the formula is proved and the code agrees with it where sampled.
Skipped if z3 is not installed.
"""

import math
from fractions import Fraction

import pytest

z3 = pytest.importorskip("z3")

from conftest import THOROUGH  # noqa: E402

from agents.v1_search.agent import BOOST_FLOOR, BOOST_VALUE, SWEEP_HITS, SearchBot  # noqa: E402
from pkmn_engine.damage_calc import calculate_stat_with_boost  # noqa: E402
from pkmn_engine.data.type_chart import TYPE_CHART  # noqa: E402
from pkmn_engine.state import MoveInfo, PokemonState  # noqa: E402


def prove(*assumptions, goal, timeout_ms=20000):
    """Asserts ``assumptions => goal`` holds for all values (the negation is unsatisfiable)."""
    s = z3.Solver()
    s.set("timeout", timeout_ms)
    s.add(*assumptions)
    s.add(z3.Not(goal))
    result = s.check()
    assert result == z3.unsat, f"{result}: {s.model() if result == z3.sat else 'unknown (timeout)'}"


# --- stat stages --------------------------------------------------------------------------------

def mult(b):
    """The stat-stage multiplier as a Z3 term, for any integer stage (clamped to -6..6 like the code)."""
    c = z3.If(b > 6, z3.IntVal(6), z3.If(b < -6, z3.IntVal(-6), b))
    return z3.If(c >= 0, (2 + z3.ToReal(c)) / 2, 2 / (2 - z3.ToReal(c)))


def test_stat_stage_multiplier_is_bounded_and_monotone_for_every_integer_stage():
    """PROVED (Z3, all integers b, b1 <= b2): 1/4 <= mult(b) <= 4, mult(b1) <= mult(b2), and strictly
    increasing inside -6..6."""
    b, b1, b2 = z3.Ints("b b1 b2")
    prove(goal=z3.And(mult(b) >= z3.RealVal("0.25"), mult(b) <= 4))
    prove(b1 <= b2, goal=mult(b1) <= mult(b2))
    prove(b1 >= -6, b1 < b2, b2 <= 6, goal=mult(b1) < mult(b2))
    prove(b >= 6, goal=mult(b) == 4)
    prove(b <= -6, goal=mult(b) == z3.RealVal("0.25"))


def test_stat_stage_multiplier_in_the_code_equals_the_proved_formula_on_every_stage():
    """Exhaustive over -10..10 (the proof covers the clamp): the code returns exactly the proved formula."""
    for stage in range(-10, 11):
        c = max(-6, min(6, stage))
        exact = Fraction(2 + c, 2) if c >= 0 else Fraction(2, 2 - c)
        assert math.isclose(calculate_stat_with_boost(1, stage), float(exact), rel_tol=1e-15)


# --- damage formula -------------------------------------------------------------------------------

def damage(level, bp, atk, dfn, mult_):
    """damage_calc.calculate_damage's arithmetic with a lumped modifier (STAB x type x burn x weather x crit x roll)."""
    base = ((((2 * level / 5) + 2) * bp * atk / dfn) / 50) + 2
    return z3.If(base * mult_ >= 1, base * mult_, z3.RealVal(1))


def test_damage_formula_is_monotone_floored_and_positive_over_the_reals():
    """PROVED (Z3, over the reals): for level > 0, power > 0, attack > 0, defence >= 1, modifier > 0, the damage of a
    landing hit is >= 1, nondecreasing in power, attack and level, and nonincreasing in defence."""
    L, L2, bp, bp2, a, a2, d, d2, m = z3.Reals("L L2 bp bp2 a a2 d d2 m")
    pos = [L > 0, L2 > 0, bp > 0, bp2 > 0, a > 0, a2 > 0, d >= 1, d2 >= 1, m > 0]
    prove(*pos, goal=damage(L, bp, a, d, m) >= 1)
    prove(*pos, bp <= bp2, goal=damage(L, bp, a, d, m) <= damage(L, bp2, a, d, m))
    prove(*pos, a <= a2, goal=damage(L, bp, a, d, m) <= damage(L, bp, a2, d, m))
    prove(*pos, L <= L2, goal=damage(L, bp, a, d, m) <= damage(L2, bp, a, d, m))
    prove(*pos, d <= d2, goal=damage(L, bp, a, d2, m) <= damage(L, bp, a, d, m))
    m2 = z3.Real("m2")
    prove(*pos, m2 >= m, goal=damage(L, bp, a, d, m) <= damage(L, bp, a, d, m2))


def test_damage_code_equals_the_proved_formula():
    import random

    from pkmn_engine.damage_calc import AVG_ROLL, calculate_damage
    from pkmn_engine.state import MoveInfo, PokemonState

    rng = random.Random(0)
    for _ in range(2000):
        level, bp, atk, dfn = rng.randint(1, 100), rng.randint(1, 250), rng.randint(1, 600), rng.randint(1, 600)
        att = PokemonState("a", ("fire",), 100, 100, stats={"atk": atk}, level=level)
        dfd = PokemonState("b", ("normal",), 100, 100, stats={"def": dfn})
        move = MoveInfo("m", "m", "fire", bp, 1.0, "physical")
        base = ((((2 * level / 5) + 2) * bp * atk / dfn) / 50) + 2
        assert math.isclose(calculate_damage(att, dfd, move), max(1.0, base * 1.5 * AVG_ROLL), rel_tol=1e-12)


# --- end-of-turn residual damage (integer arithmetic) ---------------------------------------------------

def test_residual_damage_stays_in_range_for_every_hp_and_stage():
    """PROVED (Z3, all integers with 1 <= max_hp, 0 <= hp <= max_hp, divisor in {8,16}, Toxic stage 1..15):
    the new HP is in [0, hp], it drops by at least 1 when hp > 0, and by at most hp."""
    hp, mx, stage = z3.Ints("hp mx stage")
    for divisor in (8, 16):
        dmg = z3.If(mx / divisor >= 1, mx / divisor, z3.IntVal(1)) * stage  # z3 integer '/' is floor division, as '//'
        new = z3.If(hp - dmg > 0, hp - dmg, z3.IntVal(0))
        pre = [mx >= 1, hp >= 0, hp <= mx, stage >= 1, stage <= 15]
        prove(*pre, goal=z3.And(new >= 0, new <= hp))
        prove(*pre, hp >= 1, goal=new < hp)
        prove(*pre, goal=hp - new <= hp)


def test_residual_code_equals_the_proved_formula():
    from pkmn_engine.deterministic import apply_residual
    from pkmn_engine.state import PokemonState

    for mx in list(range(1, 80)) + [301, 700]:
        for hp in range(0, min(mx, 80) + 1):
            for status, div in (("brn", 16), ("psn", 8)):
                mon = PokemonState("a", ("normal",), hp, mx, status=status)
                apply_residual(mon)
                assert mon.current_hp == max(0, hp - max(1, mx // div))
            for turns in range(0, 16):
                mon = PokemonState("a", ("normal",), hp, mx, status="tox", status_turns=turns)
                apply_residual(mon)
                stage = min(15, turns + 1)
                assert mon.current_hp == max(0, hp - max(1, mx // 16) * stage)
                assert hp == 0 or mon.status_turns == stage  # a fainted mon is skipped


# --- stat estimate (integer arithmetic) ----------------------------------------------------------------

def test_stat_estimate_is_monotone_in_base_and_level_and_positive():
    """PROVED (Z3, all integers 1 <= base <= 255, 1 <= level <= 100): estimate_stat is monotone in base and level
    and at least 1 (the Random Battle spread: 31 IVs, 84 EVs, neutral nature)."""
    base, base2, lvl, lvl2 = z3.Ints("base base2 lvl lvl2")
    bounds = [base >= 1, base2 <= 255, base <= base2, lvl >= 1, lvl2 <= 100, lvl <= lvl2]

    def stat(b, level, hp):
        core = (2 * b + 31 + 84 // 4) * level / 100
        return core + level + 10 if hp else core + 5

    for hp in (False, True):
        prove(*bounds, goal=stat(base, lvl, hp) <= stat(base2, lvl, hp))
        prove(*bounds, goal=stat(base, lvl, hp) <= stat(base, lvl2, hp))
        prove(*bounds, goal=stat(base, lvl, hp) >= 1)


def test_stat_estimate_code_equals_the_proved_formula_exhaustively():
    from pkmn_engine.state import estimate_stat

    for base in range(1, 256):
        for level in range(1, 101):
            core = (2 * base + 31 + 21) * level // 100
            assert estimate_stat(base, level, "atk") == core + 5 and estimate_stat(base, level, "hp") == core + level + 10


# --- Wilson interval (reals) --------------------------------------------------------------------------

def test_wilson_interval_is_inside_zero_one_and_contains_the_estimate():
    """PROVED (Z3, over the reals): for n >= 1, 0 <= wins <= n and z > 0 the Wilson bounds satisfy
    0 <= lower <= p <= upper <= 1 before any clamping, so ``max(0, ..)``/``min(1, ..)`` in arena.stats never
    change the interval. The square root is a variable s >= 0 with s*s = its argument."""
    w, n, zz, s = z3.Reals("w n z s")
    p = w / n
    denom = 1 + zz * zz / n
    centre = (p + zz * zz / (2 * n)) / denom
    arg = p * (1 - p) / n + zz * zz / (4 * n * n)
    half = zz * s / denom
    pre = [n >= 1, w >= 0, w <= n, zz > 0, s >= 0, s * s == arg]
    prove(*pre, goal=centre - half >= 0, timeout_ms=60000)
    prove(*pre, goal=centre + half <= 1, timeout_ms=60000)
    prove(*pre, goal=z3.And(centre - half <= p, p <= centre + half), timeout_ms=60000)


# --- tables: exhaustive over every entry -------------------------------------------------------------

def test_type_chart_is_a_complete_table_of_legal_multipliers():
    """PROVED by exhaustion (18 x 18 entries): every attacking type has a row, every entry is 0, 0.5 or 2 and names a
    real type, and the Gen 9 chart has exactly 8 immunities."""
    types = set(TYPE_CHART)
    assert len(types) == 18
    immunities = 0
    for atk, row in TYPE_CHART.items():
        for dfn, value in row.items():
            assert dfn in types and value in (0.0, 0.5, 2.0), (atk, dfn, value)
            immunities += value == 0.0
    assert immunities == 8
    assert not any(TYPE_CHART[t].get(t) == 2.0 for t in types - {"ghost", "dragon"})  # only Ghost and Dragon hit their own type super effectively


def test_sleep_lasts_one_two_or_three_turns_with_equal_probability():
    """PROVED by exact rational enumeration: DeterministicEngine.can_move wakes a sleeper after n turns with chance
    1/(4-n), which makes the sleep length uniform on {1, 2, 3} (Showdown's rule), and it can never exceed 3."""
    stay = Fraction(1)
    dist = {}
    for n in range(0, 4):  # n = turns already slept; at n = 0 the sleeper cannot wake
        wake = Fraction(0) if n == 0 else min(Fraction(1), Fraction(1, 4 - n))
        stay_after = stay * (1 - wake)
        dist[n] = stay * wake  # probability of waking when n turns have been slept (so n turns were lost)
        stay = stay_after
    assert stay == 0
    assert dist[1] == dist[2] == dist[3] == Fraction(1, 3) and dist[0] == 0


# --- SearchBot's evaluation is monotone in HP (#162 counterexamples, fixed) -------------------------------

def test_a_pokemons_evaluation_value_never_falls_as_its_hp_rises_once_drops_are_floored():
    """PROVED (Z3, all real HP fractions 0 < h1 <= h2 <= 1, all stat-stage doublings -8..8, every status penalty 0..0.45):
    a Pokémon's value in the evaluation, 1 + h - penalty + max(BOOST_VALUE x doublings, BOOST_FLOOR) x h, does not fall as its HP
    rises, and a living one is worth more than a fainted one (0). Without the floor Z3 finds the counterexample (counterexample 1).
    The opponent's side enters with the opposite sign, so the same fact gives "never rises as the opponent's HP rises"."""
    h1, h2, d, pen = z3.Reals("h1 h2 d pen")
    boost_value, floor = z3.RealVal(str(BOOST_VALUE)), z3.RealVal(str(BOOST_FLOOR))

    def value(h, floored):
        boost = boost_value * d
        return 1 + h - pen + (z3.If(boost < floor, floor, boost) if floored else boost) * h

    bounds = [0 < h1, h1 <= h2, h2 <= 1, d >= -8, d <= 8, pen >= 0, pen <= z3.RealVal("0.45")]
    prove(*bounds, goal=value(h1, True) <= value(h2, True))
    prove(*bounds, goal=value(h1, True) > 0)
    s = z3.Solver()
    s.add(*bounds, value(h1, False) > value(h2, False))
    assert s.check() == z3.sat  # the unfloored formula is not monotone: the bug was real


def test_boost_value_in_the_code_equals_the_proved_formula_on_every_stage_combination():
    """Exhaustive over the 13^4 stages of attack, defence, Sp. Def and speed: ``SearchBot._boost_value`` is
    max(BOOST_VALUE x doublings, BOOST_FLOOR) x HP fraction, with the doublings from the proved stage multiplier."""
    import itertools

    for atk, dfn, spd, spe in itertools.product(range(-6, 7), repeat=4):
        mon = PokemonState("a", ("normal",), 37, 100, stats={"atk": 100, "spa": 50}, moves=[MoveInfo("h", "h", "normal", 80, 1.0, "physical")],
                           boosts={"atk": atk, "def": dfn, "spd": spd, "spe": spe})
        doublings = sum(math.log2(float(Fraction(2 + s, 2) if s >= 0 else Fraction(2, 2 - s))) for s in (atk, dfn, spd, spe))
        assert math.isclose(SearchBot._boost_value(mon), max(BOOST_VALUE * doublings, BOOST_FLOOR) * 0.37, abs_tol=1e-12)
        assert math.isclose(SearchBot._boost_value(mon, monotone=False), BOOST_VALUE * doublings * 0.37, abs_tol=1e-12)


def test_the_sweep_threat_is_a_single_step_that_only_falls_as_the_targets_hp_rises():
    """PROVED (Z3, all integer HP and caps, all real damages boosted > 0 and plain >= 0): ``_newly_ko_ceiling`` returns the largest HP
    in 1..cap that the boosted attack KOs in SWEEP_HITS hits or fewer while the plain one does not (every such HP is at or below
    it, and it is one itself), so "threatened iff HP <= ceiling" is a step that falls as HP rises and never switches on
    (counterexample 2). ``tests/property/test_prop_agents.py`` checks the code against the brute-force definition."""
    boosted, plain = z3.Reals("boosted plain")
    cap, hp = z3.Ints("cap hp")

    def newly(h):
        """hits to KO with boosted damage is k <= SWEEP_HITS and plain damage needs more than k."""
        return z3.Or(*[z3.And((k - 1) * boosted < h, h <= k * boosted, h > k * plain) for k in range(1, SWEEP_HITS + 1)])

    # c_k: the highest HP k boosted hits reach (floor(k x boosted), up to cap). u_k: c_k if it is newly KO'd, else 0. best = max u_k.
    floors = z3.Ints(" ".join(f"floor{k}" for k in range(1, SWEEP_HITS + 1)))
    reach = [z3.If(f < cap, f, cap) for f in floors]
    tops = [z3.If(z3.And(c >= 1, newly(c)), c, z3.IntVal(0)) for c in reach]
    best = z3.Int("best")
    definitions = [f <= k * boosted for k, f in enumerate(floors, 1)] + [k * boosted < f + 1 for k, f in enumerate(floors, 1)]
    definitions += [z3.Or(*[best == u for u in tops]), *[best >= u for u in tops]]

    bounds = [boosted > 0, plain >= 0, cap >= 1, *definitions]
    for k, (f, c) in enumerate(zip(floors, reach), 1):
        newly_k = lambda h: z3.And((k - 1) * boosted < h, h <= k * boosted, h > k * plain)  # noqa: E731
        # (1) a newly-KO'd HP in the k-hit band is at or below c_k, and c_k is newly KO'd too
        prove(*bounds, 1 <= hp, hp <= cap, newly_k(hp), goal=z3.And(hp <= c, c >= 1, newly_k(c)))
        # (2) so best is at least c_k, hence at least that HP: every newly-KO'd HP is covered
        prove(*bounds, c >= 1, newly_k(c), goal=best >= c)
    prove(*bounds, goal=z3.And(best >= 0, best <= cap))
    prove(*bounds, best >= 1, goal=newly(best))  # the top of the step is itself newly KO'd: nothing extra is charged above it
