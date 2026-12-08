"""The eval suite's own tests. They always run, call no model and need no simulator, so CI keeps the fixtures,
the metrics, the report and the spend guard honest. The evals themselves are in the other ``test_eval_*`` files."""

import json
import math

import pytest

import eval_known_failures as kf
from eval_recorder import EvalRecorder
from agents.pokechamp.fake_llm import FakeLLM
from arena.llm import ChatResult, LLMError
from eval_backends import (EvalConfigError, LLMBackend, make_backend, parse_spec, reply_is_bare_number,
                           reply_is_clean_actions)
from eval_fixtures import TAGS, TRUTH, Fixtures, case_ids, estimate_calls
from eval_metrics import (action_key, assert_first_is, assert_legal, assert_ordered, assert_predicted,
                          assert_recall_at_k, assert_repeatable, chance_recall, chance_recall_set, collapse_keys, wilson)
from eval_report import Record, render_compare, render_markdown, summarize
from pkmn_engine.action import Action


@pytest.fixture(scope="module")
def fixtures():
    return Fixtures()


# --- metrics ---


def test_wilson_interval_matches_known_values():
    lo, hi = wilson(8, 10)
    assert (round(lo, 3), round(hi, 3)) == (0.490, 0.943)
    assert wilson(0, 0) == (0.0, 1.0)
    lo, hi = wilson(30, 30)
    assert hi == pytest.approx(1.0) and lo > 0.88


def test_chance_recall():
    assert chance_recall(8, 3) == 3 / 8
    assert chance_recall_set(10, 1, 3) == pytest.approx(0.3)
    assert chance_recall_set(10, 2, 3) == pytest.approx(1 - (8 / 10) * (7 / 9) * (6 / 8))
    assert chance_recall_set(4, 3, 3) == 1.0


def test_assertions_raise_with_a_reason():
    move, other = Action.create_move("earthquake"), Action.create_move("outrage")
    assert_recall_at_k([move, other], ["move:outrage"])
    with pytest.raises(AssertionError, match="none of"):
        assert_recall_at_k([move], ["move:outrage"])
    with pytest.raises(AssertionError):
        assert_recall_at_k([move, other], ["move:outrage"], k=1)
    assert_first_is([move, other], ["move:earthquake"])
    with pytest.raises(AssertionError):
        assert_first_is([other, move], ["move:earthquake"])
    assert_predicted([Action.create_move("earthquake", terastallize=True)], "move:earthquake")  # Tera shares the key
    with pytest.raises(AssertionError):
        assert_predicted([move], "switch:garchomp")
    assert_ordered(0.6, 0.4)
    with pytest.raises(AssertionError):
        assert_ordered(0.5, 0.5)  # a tie does not order
    assert_repeatable([0.50, 0.53], 0.05)
    with pytest.raises(AssertionError):
        assert_repeatable([0.40, 0.60], 0.05)
    with pytest.raises(AssertionError, match="empty"):
        assert_legal([], [move])
    with pytest.raises(AssertionError, match="illegal"):
        assert_legal([other], [move])
    assert collapse_keys([move, Action.create_move("earthquake", terastallize=True), other]) == ["move:earthquake", "move:outrage"]


# --- fixtures ---


def test_every_tag_has_cases():
    counts = {tag: len(case_ids(tag)) for tag in TAGS}
    assert all(counts.values()), counts
    assert sum(counts.values()) >= 50, counts


def test_fixtures_unpickle_and_match_their_ground_truth(fixtures):
    for cid, t in TRUTH.items():
        tag = t["tag"]
        if tag == "propose" or (tag == "known-failures" and t["role"] == "propose"):
            pos = fixtures.position(cid)
            keys = set(collapse_keys(pos.state.get_legal_actions()))
            wanted = t["good"] if tag == "propose" else t["right"]
            assert set(wanted) <= keys, (cid, wanted, keys)
        elif tag == "predict":
            pos = fixtures.position(cid)
            assert t["actual"] in collapse_keys(pos.opp_state.get_legal_actions()), cid
        elif tag == "evaluate" or (tag == "known-failures" and t["role"] == "evaluate"):
            assert t["better"] in fixtures and t["worse"] in fixtures, cid
        elif tag == "legality":
            assert cid in fixtures
        if tag == "propose":
            assert 1 <= len(t["good"]) <= 3 and t["n_actions"] >= 4


def test_forced_switches_are_in_the_legality_set(fixtures):
    forced = [cid for cid in case_ids("legality") if TRUTH[cid]["forced_switch"]]
    assert forced and all(fixtures.position(c).state.force_switch for c in forced)


def test_known_failure_answers_follow_from_the_calculator():
    lines = kf.validate()
    assert set(lines) == {c["id"] for c in kf.propose_cases()}


def test_known_failures_in_the_fixtures_are_the_ones_in_the_module():
    module = {c["id"]: c["truth"]["right"] for c in kf.propose_cases()}
    saved = {cid: t["right"] for cid, t in TRUTH.items() if t["tag"] == "known-failures" and t["role"] == "propose"}
    assert saved == module, "run build_fixtures.py assemble again"


def test_a_position_is_a_copy(fixtures):
    cid = case_ids("legality")[0]
    first = fixtures.position(cid)
    first.state.turn_number = 999
    assert fixtures.position(cid).state.turn_number != 999


# --- the LLM backend, over a fake client (no network) ---


def fake_backend(replies):
    return LLMBackend(FakeLLM(replies), name="fake")


def a_position(fixtures):
    cid = next(c for c in case_ids("legality") if not TRUTH[c]["forced_switch"])
    return fixtures.position(cid)


def test_llm_backend_counts_calls_and_keeps_the_models_own_list(fixtures):
    pos = a_position(fixtures)
    legal = pos.state.get_legal_actions()
    names = [a.choice for a in legal if a.is_move][:2]
    backend = fake_backend(["\n".join(f"{i + 1}. {n}" for i, n in enumerate(names))])
    out = backend.propose(pos.state, pos.opp_state)
    assert out.usage.calls == 1
    assert [a.choice for a in out.llm_only] == names
    assert len(out.value) >= len(out.llm_only)  # the shipped list adds HeuristicBot's pick
    assert out.raw == ["\n".join(f"{i + 1}. {n}" for i, n in enumerate(names))]


def test_llm_backend_scores_and_flags_a_prose_reply(fixtures):
    pos = a_position(fixtures)
    backend = fake_backend(["57", "I think it is about even"])
    assert backend.evaluate(pos.state, pos.opp_state).value == pytest.approx(0.57)
    out = backend.evaluate(pos.state, pos.opp_state)
    assert not reply_is_bare_number(out.raw[0])
    assert reply_is_bare_number("57") and reply_is_bare_number(" 57.5% ") and not reply_is_bare_number("score: 57")


def test_clean_action_replies(fixtures):
    pos = a_position(fixtures)
    move = next(a for a in pos.state.get_legal_actions() if a.is_move)
    assert reply_is_clean_actions(f"1. {move.choice}", pos.state)[0]
    ok, why = reply_is_clean_actions(f"1. {move.choice}\n2. splash", pos.state)
    assert not ok and "1 of 2" in why
    assert not reply_is_clean_actions("", pos.state)[0]


def test_a_failed_model_call_is_an_error_not_a_miss(fixtures):

    pos = a_position(fixtures)
    recorder = EvalRecorder(fake_backend([LLMError("boom")]), strict=False, repeats=1)
    assert recorder.call("propose", "recall", "x", lambda: recorder.backend.propose(pos.state, pos.opp_state)) is None
    assert recorder.records[0].error and not recorder.records[0].passed


def porimon_backend(replies, tmp_path):
    from eval_backends import PorimonBackend

    return PorimonBackend(FakeLLM(replies), "porimon:fake", tools=False, memory_dir=str(tmp_path))


def test_porimon_backend_plays_the_numbered_action_and_keeps_the_reply(fixtures, tmp_path):
    pos = a_position(fixtures)
    backend = porimon_backend(['{"action": 1}'], tmp_path)
    out = backend.propose(pos.state, pos.opp_state)
    assert out.value == [pos.state.get_legal_actions()[0]] and out.usage.calls == 1 and not out.fallback
    assert backend.reply_check(out.raw[-1], pos.state)[0]
    assert not hasattr(backend, "predict") and not hasattr(backend, "evaluate")


def test_porimon_backend_shows_a_bad_answer_even_though_the_fallback_plays_legally(fixtures, tmp_path):
    pos = a_position(fixtures)
    backend = porimon_backend(["no idea", '{"action": 999}'], tmp_path)
    out = backend.propose(pos.state, pos.opp_state)
    assert out.fallback and out.value[0] in pos.state.get_legal_actions()
    assert not backend.reply_check(out.raw[-1], pos.state)[0]


def test_porimon_spec_is_parsed_and_guarded():
    assert parse_spec("porimon:deepseek/deepseek-chat") == ("porimon", "deepseek", "deepseek-chat")
    assert parse_spec("porimon-tools:codex/gpt-6-luna") == ("porimon-tools", "codex", "gpt-6-luna")
    with pytest.raises(EvalConfigError, match="paid"):
        make_backend("porimon:deepseek/deepseek-chat", engine=None)


# --- spend guard ---


def test_spec_parsing():
    assert parse_spec("heuristic") == ("heuristic", None, None)
    assert parse_spec("llm:ollama/qwen3:8b") == ("llm", "ollama", "qwen3:8b")
    for bad in ("llm", "llm:nomodel", "gpt"):
        with pytest.raises(EvalConfigError):
            parse_spec(bad)


@pytest.mark.parametrize("spec", ["llm:deepseek/deepseek-chat", "llm:mistral/mistral-small-latest",
                                  "llm:anthropic/claude-haiku-5-5", "llm:anthropic/claude-opus-5-5"])
def test_a_paid_model_is_refused_without_the_flag_and_a_cap(spec, monkeypatch):
    for key in ("DEEPSEEK_API_KEY", "MISTRAL_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(EvalConfigError, match="paid"):
        make_backend(spec, engine=None)
    with pytest.raises(EvalConfigError, match="paid"):
        make_backend(spec, engine=None, allow_spend=False, max_usd=5.0)
    with pytest.raises(EvalConfigError, match="max-usd"):
        make_backend(spec, engine=None, allow_spend=True, max_usd=0.0)


def test_the_default_backend_needs_no_model():
    assert make_backend("heuristic", engine=None).name == "heuristic"


def test_estimated_calls_cover_every_tag():
    est = estimate_calls(2)
    assert est["propose"] == len(case_ids("propose")) and est["predict"] == len(case_ids("predict"))
    assert est["evaluate"] == 4 * len(case_ids("evaluate"))
    assert sum(est.values()) > 0


# --- report ---


def records():
    return [
        Record("propose", "recall", "a", True, calls=1, prompt_tokens=800, completion_tokens=20, cost_usd=0.001, latency_s=1.0, chance=0.4),
        Record("propose", "recall", "b", False, calls=1, prompt_tokens=900, completion_tokens=30, cost_usd=0.001, latency_s=3.0, chance=0.4),
        Record("evaluate", "repeat noise", "c", True),
        Record("propose", "recall", "d", False, error=True, message="model call failed"),
    ]


def test_summary_rates_intervals_and_cost():
    s = summarize(records(), {"backend": "fake"})
    row = s["kinds"]["propose/recall"]
    assert (row["n"], row["passed"]) == (3, 1)
    assert row["ci_low"] < 1 / 3 < row["ci_high"]
    assert row["chance"] == pytest.approx(0.4)
    assert row["errors"] == 1
    assert row["calls_per_case"] == pytest.approx(2 / 3)
    assert row["latency_per_correct_s"] == pytest.approx(1.0)  # only the case it got right
    assert row["tokens_per_correct"] == pytest.approx(820)
    assert s["tags"]["evaluate"]["rate"] == 1.0


def test_markdown_and_compare_render():
    base = summarize(records(), {"backend": "heuristic"})
    other = summarize(records(), {"backend": "llm"})
    text = render_markdown(base)
    assert "propose/recall" in text and "95% Wilson" in text
    assert "slowdown" in render_compare(base, other)
    json.dumps(base)
    assert not any(math.isnan(v) for row in base["kinds"].values() for v in row.values() if isinstance(v, float))
