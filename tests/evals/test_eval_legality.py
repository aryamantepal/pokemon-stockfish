"""legality: the output parses and every action is legal. Ground truth: ``state.get_legal_actions()``.

A forced switch (our active fainted) only runs the propose role, as ``PokeChampAgent`` does. For a model, "legal"
also means every line of the reply names a legal action: ``parse_actions`` silently drops the rest, so the shipped
list can look fine while the reply was not."""

import math

import pytest

from eval_backends import reply_is_bare_number, reply_is_clean_actions
from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_legal

pytestmark = [pytest.mark.eval, pytest.mark.legality]


def action_role(recorder, kind, case_id, state, role):
    out = recorder.call("legality", kind, case_id, role)
    if out is None:
        return

    def assertion():
        assert_legal(out.value, state.get_legal_actions(), "candidates" if "propose" in kind else "replies")
        if out.raw:
            ok, why = getattr(recorder.backend, "reply_check", reply_is_clean_actions)(out.raw[-1], state)
            assert ok, why

    recorder.check("legality", kind, case_id, assertion, outs=[out], size=len(out.value))


@pytest.mark.parametrize("case_id", case_ids("legality"))
def test_outputs_are_legal(case_id, fx, recorder):
    pos = fx.position(case_id)
    b = recorder.backend
    action_role(recorder, "propose legal", case_id, pos.state, lambda: b.propose(pos.state, pos.opp_state))
    if not hasattr(b, "predict"):
        return  # Porimon has no predict or evaluate role
    if TRUTH[case_id]["forced_switch"] or not pos.opp_state.get_legal_actions():
        return  # nothing to predict: the opponent's only revealed Pokemon fainted, and the search scores such a node directly
    action_role(recorder, "predict legal", case_id, pos.opp_state, lambda: b.predict(pos.state, pos.opp_state))
    out = recorder.call("legality", "evaluate parses", case_id, lambda: b.evaluate(pos.state, pos.opp_state))
    if out is None:
        return

    def assertion():
        assert isinstance(out.value, float) and math.isfinite(out.value), f"score {out.value!r} is not a finite number"
        if out.raw:
            assert reply_is_bare_number(out.raw[-1]), f"reply is not a bare number: {out.raw[-1][:60]!r}"

    recorder.check("legality", "evaluate parses", case_id, assertion, outs=[out])
