"""known-failures: hand-built positions for the weaknesses AGENTS.md lists, each with an agreed right answer and a
stated confidence (``eval_known_failures.py``, ``fixtures/ground_truth.json``).

* propose: the first candidate must be an agreed action (a model lists its best first; the heuristic ranks by lookahead).
* evaluate: of two positions that differ in one thing, the one that is worse for us must score lower."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_first_is, assert_ordered

pytestmark = [pytest.mark.eval, pytest.mark.known_failures]


@pytest.mark.parametrize("case_id", case_ids("known-failures", role="propose"))
def test_propose_known_failure(case_id, fx, recorder):
    truth, pos = TRUTH[case_id], fx.position(case_id)
    kind = f"propose: {truth['failure']}"
    out = recorder.call("known-failures", kind, case_id, lambda: recorder.backend.propose(pos.state, pos.opp_state))
    if out is not None:
        recorder.check("known-failures", kind, case_id, lambda: assert_first_is(out.value, truth["right"]),
                       outs=[out], size=len(out.value))


@pytest.mark.parametrize("case_id", case_ids("known-failures", role="evaluate"))
def test_evaluate_known_failure(case_id, fx, recorder):
    if not hasattr(recorder.backend, "evaluate"):
        pytest.skip("this backend has no evaluate role")
    truth = TRUTH[case_id]
    kind = f"evaluate: {truth['failure']}"
    scores, outs = {}, []
    for side in ("better", "worse"):
        pos = fx.position(truth[side])
        out = recorder.call("known-failures", kind, case_id, lambda: recorder.backend.evaluate(pos.state, pos.opp_state))
        if out is None:
            return
        outs.append(out)
        scores[side] = out.value
    recorder.check("known-failures", kind, case_id, lambda: assert_ordered(scores["better"], scores["worse"]),
                   outs=outs, chance=0.5)
