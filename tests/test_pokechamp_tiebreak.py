"""``agents/pokechamp_tiebreak``: when the LLM is asked, how it picks, and when the heuristic stands. No network."""

import json

import pytest

from agents.pokechamp.fake_llm import FakeLLM
from agents.pokechamp.search import DecisionTrace
from agents.pokechamp_tiebreak.agent import PokeChampTiebreak, parse_llm_score, tied_candidates
from arena.llm import LLMError
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState

from tests.test_pokechamp import STATS, mon, move  # noqa: F401

A, B, C = (Action.create_move(n) for n in ("aqua", "blaze", "cut"))
REPLY = Action.create_move("psychic")


def side(species):
    return mon(species, ("normal",), moves=[move("tackle", "normal")])


def position(species):
    """A leaf's (our view, their view); the species is in the prompt, so a script can tell positions apart."""
    ours = side(species)
    theirs = side("Opp")
    return BattleState("b1", 3, ours, [ours], theirs, [theirs], BattleField()), BattleState("b1", 3, theirs, [theirs], ours, [ours], BattleField())


def trace(values, leaves=None, pairs=None):
    """A root trace for ``values`` [(action, value)], one reply, leaves named after the action."""
    t = DecisionTrace()
    t.values = list(values)
    t.pair_values = pairs or [[v] for _, v in values]
    t.root_replies = [REPLY]
    t.leaves = leaves if leaves is not None else {(k, 0): position(a.choice) for k, (a, _) in enumerate(values)}
    return t


def agent(llm, margin=0.5, calls=2, cap=3, tmp_path=None, monkeypatch=None):
    monkeypatch.setenv("ARENA_LLM_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("POKECHAMP_TIE_MARGIN", str(margin))
    monkeypatch.setenv("POKECHAMP_TIE_CALLS", str(calls))
    monkeypatch.setenv("POKECHAMP_TIE_MAX", str(cap))
    a = PokeChampTiebreak(llm=llm)
    a.reset("b1")
    return a


def scored(table):
    """A script that answers by the species named in the prompt: ``{"aqua": "70", ...}``."""
    def script(messages):
        text = messages[-1]["content"]
        for name, reply in table.items():
            if f"{name} (" in text:
                return reply(text) if callable(reply) else reply
        raise AssertionError(f"no scripted reply for {text[:200]}")
    return script


def state():
    return position("x")[0]


# --- tie detection ------------------------------------------------------------


def test_tied_candidates_takes_actions_within_the_margin_best_first_capped():
    values = [(A, 1.0), (B, 1.4), (C, 0.2)]
    assert tied_candidates(values, 0.5, 3) == [1, 0]
    assert tied_candidates(values, 0.5, 1) == [1]
    assert tied_candidates(values, 5.0, 3) == [1, 0, 2]
    assert tied_candidates(values, 0.0, 3) == [1]
    assert tied_candidates([(A, 1.0), (B, 1.0)], 0.0, 3) == [0, 1]  # an exact tie keeps proposal order
    assert tied_candidates([], 0.5, 3) == []
    assert tied_candidates([(A, 1001.0), (B, 1001.0)], 0.5, 3) == []  # two sure wins: nothing to score
    assert tied_candidates([(A, -1001.0), (B, -1001.0)], 0.5, 3) == []


# --- picking ------------------------------------------------------------------


def test_picks_the_candidate_with_the_highest_mean_llm_score(tmp_path, monkeypatch):
    llm = FakeLLM(scored({"aqua": "40", "blaze": "80"}))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    pick = a._break_tie(state(), A, trace([(A, 1.0), (B, 0.9), (C, -3.0)]))
    assert pick == B
    assert len(llm.calls) == 4  # two candidates (C is outside the margin) x two calls
    assert {c.meta["candidate"] for c in llm.calls} == {"move:aqua", "move:blaze"}
    stats = a.llm_battle_summary("b1")
    assert (stats["tb_ties"], stats["tb_scored"], stats["tb_changed"], stats["tb_fallbacks"]) == (1, 1, 1, 0)


def test_calls_are_averaged_per_candidate(tmp_path, monkeypatch):
    replies = {"aqua": iter(["90", "30"]), "blaze": iter(["70", "70"])}  # means 60 and 70
    llm = FakeLLM(scored({k: (lambda text, it=it: next(it)) for k, it in replies.items()}))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, trace([(A, 1.0), (B, 1.0)])) == B


def test_an_equal_mean_keeps_the_heuristics_best(tmp_path, monkeypatch):
    llm = FakeLLM(scored({"aqua": "50", "blaze": "50"}))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, trace([(A, 1.0), (B, 0.9)])) == A
    assert a.llm_battle_summary("b1")["tb_changed"] == 0


def test_uses_the_position_after_the_worst_reply(tmp_path, monkeypatch):
    other = Action.create_move("shadowball")
    t = trace([(A, 1.0), (B, 1.0)], pairs=[[5.0, 1.0], [0.5, 3.0]])
    t.root_replies = [REPLY, other]
    t.leaves = {(0, 0): position("wrong0"), (0, 1): position("aqua"), (1, 0): position("blaze"), (1, 1): position("wrong1")}
    llm = FakeLLM(scored({"aqua": "60", "blaze": "55"}))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, t) == A
    record = json.loads(a.decision_log.read_text().splitlines()[-1])
    assert [c["reply"] for c in record["candidates"]] == ["move:shadowball", "move:psychic"]


# --- fallback -----------------------------------------------------------------


@pytest.mark.parametrize("failing,reason", [
    (LLMError("provider down"), "error"),
    (TimeoutError("slow"), "error"),
    ("I cannot say", "unparsed"),
])
def test_a_failed_call_plays_the_heuristics_best_and_is_counted(failing, reason, tmp_path, monkeypatch):
    replies = {"aqua": "30", "blaze": failing if isinstance(failing, str) else (lambda text: (_ for _ in ()).throw(failing))}
    llm = FakeLLM(scored(replies))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, trace([(A, 1.0), (B, 0.9)])) == A
    stats = a.llm_battle_summary("b1")
    assert (stats["tb_scored"], stats["tb_changed"], stats["tb_fallbacks"], stats["tb_fallback_reasons"]) == (0, 0, 1, {reason: 1})


def test_a_spent_budget_skips_the_calls(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    llm.budget_exhausted = True
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, trace([(A, 1.0), (B, 1.0)])) == A
    assert llm.calls == [] and a.llm_battle_summary("b1")["tb_fallback_reasons"] == {"budget": 1}


def test_a_candidate_with_no_unfinished_sim_falls_back(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    t = trace([(A, 1.0), (B, 1.0)], leaves={(0, 0): position("aqua")})
    assert a._break_tie(state(), A, t) == A
    assert llm.calls == [] and a.llm_battle_summary("b1")["tb_fallback_reasons"] == {"no_position": 1}


def test_a_tied_candidate_with_no_position_is_dropped_and_the_rest_still_break_the_tie(tmp_path, monkeypatch):
    llm = FakeLLM(scored({"aqua": "40", "blaze": "80"}))
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    t = trace([(A, 1.0), (B, 0.9), (C, 0.8)], leaves={(0, 0): position("aqua"), (1, 0): position("blaze")})
    assert a._break_tie(state(), A, t) == B
    assert {c.meta["candidate"] for c in llm.calls} == {"move:aqua", "move:blaze"}
    assert a.llm_battle_summary("b1")["tb_scored"] == 1


def test_no_tie_is_counted_when_the_search_had_no_pairs(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    t = trace([(A, 1.0), (B, 1.0)])
    t.pair_values = None  # the opponent had no replies: every candidate got the same value
    assert a._break_tie(state(), A, t) == A
    stats = a.llm_battle_summary("b1")
    assert llm.calls == [] and (stats["tb_ties"], stats["tb_fallbacks"]) == (0, 0)


def test_calls_past_the_deadline_play_the_heuristics_best(tmp_path, monkeypatch):
    import threading
    release = threading.Event()

    def slow(text):
        release.wait(5)
        return "90"
    monkeypatch.setenv("POKECHAMP_TIE_DEADLINE", "0.05")
    a = agent(FakeLLM(scored({"aqua": "30", "blaze": slow})), tmp_path=tmp_path, monkeypatch=monkeypatch)
    try:
        assert a._break_tie(state(), A, trace([(A, 1.0), (B, 0.9)])) == A
    finally:
        release.set()
    assert a.llm_battle_summary("b1")["tb_fallback_reasons"] == {"deadline": 1}


def test_parse_llm_score_rejects_a_reply_with_no_number():
    assert parse_llm_score("57") == 0.57
    assert parse_llm_score("Score: 71.") == 0.71
    with pytest.raises(ValueError):
        parse_llm_score("even")


# --- no call -------------------------------------------------------------------


def test_no_call_when_one_action_leads_by_more_than_the_margin(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert a._break_tie(state(), A, trace([(A, 3.0), (B, 1.0)])) == A
    assert llm.calls == []
    record = json.loads(a.decision_log.read_text().splitlines()[-1])
    assert record["tie"] is False and record["gap"] == 2.0


def test_no_call_with_one_legal_action_and_the_search_runs_on_real_states(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    a = agent(llm, tmp_path=tmp_path, monkeypatch=monkeypatch)
    a._engine = DeterministicEngine()
    only = side("Solo")
    only.moves = [move("tackle", "normal")]
    foe = side("Foe")
    lone = BattleState("b1", 1, only, [only], foe, [foe], BattleField())
    legal = lone.get_legal_actions()
    assert len(legal) == 1
    assert a.choose_action(lone) == legal[0]
    assert llm.calls == []


def test_near_identical_moves_tie_in_a_real_search_and_the_llm_is_asked_once_per_candidate(tmp_path, monkeypatch):
    llm = FakeLLM(lambda m: "50")
    a = agent(llm, margin=5.0, calls=1, tmp_path=tmp_path, monkeypatch=monkeypatch)
    a._engine = DeterministicEngine()
    ours = mon("Gengar", ("ghost",), spe=300, spa=350, moves=[move("shadowball", "ghost", 40), move("nightshade", "ghost", 40)])
    foe = mon("Alakazam", ("psychic",), hp=600, spe=250, moves=[move("psychic", "psychic", 40)])
    ours.max_hp = ours.current_hp = 600
    s = BattleState("b1", 1, ours, [ours], foe, [foe], BattleField())
    assert a.choose_action(s) in s.get_legal_actions()
    assert len(llm.calls) == 2
    stats = a.llm_battle_summary("b1")
    assert (stats["tb_ties"], stats["tb_scored"], stats["tb_fallbacks"]) == (1, 1, 0)
