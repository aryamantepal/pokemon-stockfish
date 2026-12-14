"""Properties of the arena package: runner counters, leaderboard, bot naming, LLM budget and pricing, replays."""

import json
import os
import tempfile
import threading
from pathlib import Path

import pytest
from hypothesis import assume, given, settings, strategies as st

from arena import bots
from arena.leaderboard import MIN_GAMES, TABLES, parse_results, standings
from arena.llm import CACHE_READ, CACHE_WRITE, DailyBudget, FREE, Price, price_from_env, LLMConfigError
from arena.runner import (ArenaStatistics, SwitchingStats, _summarize_records, battle_record, challenger_failed_moves,
                          challenger_switching, challenger_tera_turn, new_battle_clock, showdown_username,
                          format_tera_summary)
from arena.serve import result_record, results_path_for
from arena.trainers import is_trainer_format, trainer_format, trainer_formats
from agents.pokechamp.prompts import TERA_WORD, parse_actions

from prop_strategies import battle_states


# --- runner: per-battle protocol counters ----------------------------------------------------------

SIDES = ["p1a: A", "p2a: B"]


def event():
    side = st.sampled_from(SIDES)
    return st.one_of(
        st.integers(1, 40).map(lambda n: ["", "turn", str(n)]),
        side.map(lambda s: ["", "switch", s, "X, L80", "100/100"]),
        side.map(lambda s: ["", "drag", s, "X, L80", "100/100"]),
        side.map(lambda s: ["", "move", s, "Tackle", "p2a: B"]),
        side.map(lambda s: ["", "cant", s, "par"]),
        side.map(lambda s: ["", "faint", s]),
        st.tuples(side, st.booleans()).map(lambda t: ["", "-damage", t[0], "50/100"] + (["[from] Stealth Rock"] if t[1] else [])),
        side.map(lambda s: ["", "-terastallize", s, "Fire"]),
        side.map(lambda s: ["", "-boost", s, "atk", "1"]),
        side.map(lambda s: ["", "-fail", s]),
        st.just(["", "-hint", "only works on your first turn out"]),
        st.just(["", "upkeep"]),
    )


class FakeBattle:
    def __init__(self, role, data):
        self.player_role, self._replay_data = role, data


def swap(data):
    flip = {"p1a": "p2a", "p2a": "p1a"}
    out = []
    for e in data:
        e = list(e)
        if len(e) > 2 and e[2][:3] in ("p1a", "p2a"):
            e[2] = flip[e[2][:3]] + e[2][3:]
        out.append(e)
    return out


@given(st.lists(event(), max_size=40), st.sampled_from(["p1", "p2"]))
def test_switching_counters_are_bounded_by_the_protocol_and_role_symmetric(data, role):
    s = challenger_switching(FakeBattle(role, data))
    mine = [e for e in data if len(e) > 2 and e[2].startswith(role)]
    assert s.turns == sum(1 for e in data if e[1] == "turn")
    assert 0 <= s.voluntary_switches <= sum(1 for e in mine if e[1] == "switch")
    assert 0 <= s.ko_before_moving <= sum(1 for e in mine if e[1] == "faint") and s.ko_before_moving <= s.turns
    other = "p2" if role == "p1" else "p1"
    assert challenger_switching(FakeBattle(other, swap(data))) == s


@given(st.lists(event(), max_size=40), st.lists(event(), max_size=20), st.sampled_from(["p1", "p2"]))
def test_switching_counters_never_decrease_as_the_battle_goes_on(data, more, role):
    a, b = challenger_switching(FakeBattle(role, data)), challenger_switching(FakeBattle(role, data + more))
    assert b.turns >= a.turns and b.voluntary_switches >= a.voluntary_switches and b.ko_before_moving >= a.ko_before_moving


@given(st.lists(event(), max_size=40), st.sampled_from(["p1", "p2", None]))
def test_tera_turn_is_the_turn_of_the_first_own_terastallize(data, role):
    got = challenger_tera_turn(FakeBattle(role, data))
    turn, expected = 0, None
    for e in data:
        if e[1] == "turn":
            turn = int(e[2])
        elif e[1] == "-terastallize" and role and e[2].startswith(role) and expected is None:
            expected = turn or 1
    assert got == (expected if role else None)


@given(st.lists(event(), max_size=40), st.sampled_from(["p1", "p2", None]))
def test_failed_move_counts_are_bounded_by_moves_used(data, role):
    s = challenger_failed_moves(FakeBattle(role, data))
    own_moves = sum(1 for e in data if e[1] == "move" and role and e[2].startswith(role))
    assert s.moves == own_moves and s.protects >= 0 and s.curses >= 0 and s.first_turn_moves >= 0
    assert s.first_turn_moves + s.protects <= len(data)


@given(st.lists(st.one_of(st.none(), st.integers(1, 30)), max_size=20))
def test_tera_summary_never_raises(turns):
    text = format_tera_summary(turns)
    assert f"/{len(turns)} battles" in text


# --- runner: records and the clean win rate (#123) ---------------------------------------------------

clocks = st.fixed_dictionaries({
    "timeouts": st.integers(0, 5), "random_moves": st.integers(0, 9), "max_decision_ms": st.floats(0, 1000),
    "forfeited": st.booleans(), "errors": st.integers(0, 2), "decisions": st.integers(0, 40),
    "latency_total_ms": st.floats(0, 40000),
})


class FakeChallenger:
    name = "C"

    def end_battle(self, battle_id, outcome):
        return {}


@given(st.lists(st.tuples(st.sampled_from(["win", "loss", "draw"]), clocks), max_size=30))
def test_bug_123_unplayed_battles_are_left_out_of_the_clean_rate(battles):
    """#123 (fcec428): battles the challenger never played were recorded as losses."""
    records = [battle_record(f"b{i}", "f", FakeChallenger(), "B", outcome, 5, clock) for i, (outcome, clock) in enumerate(battles)]
    assert all(r["unplayed"] == (c["decisions"] == 0) for r, (_, c) in zip(records, battles))
    stats = _summarize_records(ArenaStatistics("C", "B", len(records), 0, 0, 0, 0, 0, 0), records)
    played = [r for r in records if not r["unplayed"]]
    clean = [r for r in played if not r["agent_exceptions"]]
    assert stats.unplayed_battles == len(records) - len(played)
    assert stats.clean_matches == len(clean) and stats.clean_wins == sum(r["outcome"] == "win" for r in clean)
    assert 0 <= stats.clean_wins <= stats.clean_matches <= len(records)
    assert 0.0 <= stats.clean_win_rate <= 100.0


def test_new_battle_clock_is_fresh_each_time():
    a, b = new_battle_clock(), new_battle_clock()
    a["timeouts"] += 1
    assert b["timeouts"] == 0


@given(st.text(max_size=30), st.text(alphabet="0123456789abcdef", min_size=0, max_size=8))
def test_showdown_username_is_valid_and_keeps_the_tag_when_it_fits(name, tag):
    u = showdown_username(name, tag)
    assert 1 <= len(u) <= 18 and u.isalnum()
    if len(tag) <= 6 and tag:
        assert u.endswith(tag)  # the tag is what makes two runs' names differ


# --- leaderboard -----------------------------------------------------------------------------------

record = st.fixed_dictionaries({
    "opponent": st.sampled_from(["Ann", "ann", "A.N.N", "Bob", "Cy", "d"]),
    "outcome": st.sampled_from(["won", "lost", "tied", "weird"]),
}, optional={
    "fallback": st.booleans(), "league": st.sampled_from(["human", "cpu", "llm", "x"]),
    "time": st.sampled_from(["2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00", ""]),
})


@given(st.lists(record, max_size=80), st.integers(1, 6))
def test_standings_account_for_every_finished_game_and_are_sorted(records, min_games):
    lb = standings(records, min_games)
    counted = [r for r in records if r["outcome"] in ("won", "lost") and not r.get("fallback")]
    assert lb.battles == len(counted) and lb.boss_wins == sum(r["outcome"] == "won" for r in counted)
    rows = [s for t in TABLES for s in lb.ranked[t]] + list(lb.provisional)
    assert sum(s.games for s in rows) == lb.battles
    assert sum(s.wins for s in rows) + lb.boss_wins == lb.battles
    for s in rows:
        assert 0 <= s.wins <= s.games and 0.0 <= s.win_rate <= 1.0
    for t in TABLES:
        ranked = lb.ranked[t]
        assert all(s.games >= min_games and s.league == t for s in ranked)
        keys = [(-s.win_rate, -s.games, s.name.casefold()) for s in ranked]
        assert keys == sorted(keys)
    assert all(s.games < min_games for s in lb.provisional)
    assert all(s.wins > 0 for s in lb.beat)


@given(st.lists(record, max_size=60), st.randoms(use_true_random=False))
def test_standings_do_not_depend_on_record_order_except_for_display_spelling(records, rnd):
    shuffled = list(records)
    rnd.shuffle(shuffled)
    a, b = standings(records, 2), standings(shuffled, 2)
    key = lambda lb: ({t: [(bots.to_id(s.name), s.wins, s.games) for s in lb.ranked[t]] for t in TABLES}, lb.battles, lb.boss_wins)
    assert key(a) == key(b)


@given(st.text(max_size=200))
def test_parse_results_never_raises_and_returns_only_objects(text):
    assert all(isinstance(r, dict) for r in parse_results(text))


@given(st.lists(record, max_size=20))
def test_parse_results_round_trips_json_lines(records):
    text = "\n".join(json.dumps(r) for r in records) + "\n\nnot json\n"
    assert parse_results(text) == records


def test_standings_rejects_a_zero_cutoff():
    with pytest.raises(ValueError):
        standings([], 0)


# --- hosted bot names -------------------------------------------------------------------------------

@given(st.text(max_size=30))
def test_to_id_is_idempotent_and_folds_case_and_punctuation(name):
    i = bots.to_id(name)
    assert bots.to_id(i) == i and i.isalnum() or i == ""
    assert bots.to_id(name.upper()) == bots.to_id(name.lower()) or not name.isascii()


@given(st.sampled_from([n for n, _ in bots.HOSTED_BOTS]), st.integers(1, 6), st.sampled_from(["", "Long"]))
def test_hosted_copies_are_valid_unique_and_resolve_to_their_bot(base, count, suffix):
    names = bots.instance_usernames(base + suffix, count)
    assert len(names) == len(set(names)) == count and names[0] == base + suffix
    for n in names:
        assert 1 <= len(n) <= bots.SHOWDOWN_USERNAME_MAX and n.isalnum()
        assert bots.is_hosted_username(n) and bots.is_hosted_username(n.upper()) and bots.is_hosted_username(" " + n.lower())
        assert bots.format_for_username(n) == (bots.LONG_TIMER_FORMAT if suffix else bots.DEFAULT_FORMAT)
        assert bots.canonical_agent_spec(n) == dict(bots.HOSTED_BOTS)[base]
        assert bots._base_name(n) == base


@given(st.integers(1, 9))
def test_the_roster_respects_max_copies_and_has_no_collisions(count):
    names = bots.expand_roster([n for n, _ in bots.HOSTED_BOTS], count)
    assert len(names) == len(set(names))
    for base, cap in bots.MAX_COPIES.items():
        assert sum(bots._base_name(n) == base for n in names) == min(count, cap)


@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyzABC .-_'0123456789", max_size=20))
def test_a_non_hosted_name_is_not_hosted_and_gets_the_default_format(name):
    ident = bots.to_id(name)
    hosted = {n.lower() for n, _ in bots.HOSTED_BOTS} | {(n + "Long").lower() for n, _ in bots.HOSTED_BOTS}
    base = ident.rstrip("0123456789")
    assert bots.is_hosted_username(name) == bool(ident and (ident in bots.BOT_AGENTS or (base and base != ident and base in bots.BOT_AGENTS)))
    if base not in hosted:
        assert bots.format_for_username(name) == bots.DEFAULT_FORMAT and not bots.serves_trainer_formats(name)


def test_trainer_formats_are_unique_and_recognised():
    formats = trainer_formats()
    assert len(formats) == len(set(formats)) and all(is_trainer_format(f) for f in formats)
    assert len({trainer_format(b.boss_id, b.level) for b in formats.values()}) == len(formats)


@given(st.sampled_from(["gen9randombattle", "gen9ou", *list(trainer_formats())]), st.text(alphabet="abcxyz-", min_size=1, max_size=8))
def test_results_path_keeps_trainer_battles_out_of_the_main_file(fmt, stem):
    path = results_path_for(f"/r/{stem}.jsonl", fmt)
    assert (path == f"/r/{stem}.jsonl") == (not is_trainer_format(fmt))
    assert Path(path).parent == Path("/r")


# --- LLM budget (#118) and pricing (#136) ------------------------------------------------------------

@given(st.lists(st.tuples(st.integers(0, 5), st.integers(0, 1000)), max_size=25))
def test_budget_adds_exactly_and_persists(adds):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "budget.json"
        b = DailyBudget(path, max_usd=0, max_tokens=0)
        for usd, tokens in adds:
            b.add(usd, tokens)
        assert b.spent_tokens == sum(t for _, t in adds) and abs(b.spent_usd - sum(u for u, _ in adds)) < 1e-9
        again = DailyBudget(path, max_usd=0, max_tokens=0)
        assert again.spent_tokens == b.spent_tokens
        assert not b.exhausted()  # a cap of 0 is off


@given(st.integers(1, 50), st.lists(st.integers(1, 20), min_size=1, max_size=10))
def test_budget_cap_is_exhausted_exactly_when_the_total_reaches_it(cap, tokens):
    with tempfile.TemporaryDirectory() as d:
        b = DailyBudget(Path(d) / "b.json", max_usd=0, max_tokens=cap)
        total = 0
        for t in tokens:
            assert b.exhausted() == (total >= cap)
            b.add(0.0, t)
            total += t




@given(st.floats(0, 100), st.floats(0, 100), st.integers(0, 10**6), st.integers(0, 10**6))
def test_price_cost_is_linear_nonnegative_and_free_is_free(pin, pout, a, b):
    p = Price(pin, pout)
    assert p.cost(a, b) >= 0 and abs(p.cost(2 * a, 2 * b) - 2 * p.cost(a, b)) <= 1e-9 * (1 + p.cost(a, b))
    assert FREE.cost(a, b) == 0.0


@given(st.one_of(st.just(""), st.sampled_from(["1", "2.5", "x"])), st.one_of(st.just(""), st.sampled_from(["1", "2.5", "x"])))
def test_bug_136_price_from_env_needs_both_numbers_or_neither(pin, pout):
    env = {"POKECHAMP_PRICE_IN": pin, "POKECHAMP_PRICE_OUT": pout}
    if not pin and not pout:
        assert price_from_env(env) is None
    elif not (pin and pout):
        with pytest.raises(LLMConfigError, match="POKECHAMP_PRICE_" + ("OUT" if pin else "IN")):
            price_from_env(env)
    elif "x" in (pin, pout):
        with pytest.raises(LLMConfigError):
            price_from_env(env)
    else:
        assert price_from_env(env) == Price(float(pin), float(pout))


def test_cache_prices_are_the_documented_multiples():
    assert (CACHE_WRITE, CACHE_READ) == (1.25, 0.1)


# --- PokeChamp's reply parser (#114, #122) ----------------------------------------------------------------

@given(battle_states(hp_state="alive", pp="usable"), st.data())
def test_parse_actions_only_returns_distinct_legal_actions(state, data):
    state.force_switch, state.can_terastallize = False, data.draw(st.booleans())
    legal = state.get_legal_actions()
    text = data.draw(st.lists(st.one_of(st.text(max_size=30), st.sampled_from([a.choice for a in legal])), max_size=6).map("\n".join))
    got = parse_actions(text, state)
    assert all(a in legal for a in got) and len(got) == len(set(got))


@given(battle_states(hp_state="alive", pp="usable"), st.sampled_from(["", "1. ", "2) ", "- "]), st.sampled_from(["", " (ghost, 80 BP)", " (no tera)", "!"]))
def test_bug_114_and_122_a_named_move_is_found_through_decoration_and_a_bare_name_is_the_plain_move(state, prefix, suffix):
    """#114 (f7f02e0): 'shadowball (ghost, 80 BP)' was dropped. #122 (f1392a1): a bare name returned the Tera action."""
    state.force_switch, state.can_terastallize = False, True
    state.active_pokemon.terastallized = False
    moves_ = [a for a in state.get_legal_actions() if a.is_move and not a.terastallize]
    assume(moves_)
    # one name that no other move's name contains, so the longest-name rule cannot change the answer
    target = moves_[0]
    assume(not any(a.choice != target.choice and (a.choice in target.choice or target.choice in a.choice) for a in moves_))
    got = parse_actions(f"{prefix}{target.choice}{suffix}", state)
    assert got == [target] and not got[0].terastallize


@given(battle_states(hp_state="alive", pp="usable"))
def test_a_move_followed_by_tera_spends_it_only_when_allowed(state):
    state.force_switch, state.can_terastallize = False, True
    state.active_pokemon.terastallized = False
    moves_ = [a for a in state.get_legal_actions() if a.is_move and not a.terastallize]
    assume(moves_)
    target = moves_[0]
    assume(target.choice != "struggle")  # Struggle has no Tera variant
    assume(not any(a.choice != target.choice and (a.choice in target.choice or target.choice in a.choice) for a in moves_))
    assert [a.terastallize for a in parse_actions(f"{target.choice} {TERA_WORD}", state)] == [True]
    state.can_terastallize = False
    assert [a.terastallize for a in parse_actions(f"{target.choice} {TERA_WORD}", state)] == [False]
