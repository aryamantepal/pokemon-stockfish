"""tera: Terastallization.

* propose-tera (hand-built, ``eval_tera_cases.py``): the first candidate is the agreed move and does or does not
  Terastallize as the agreed answer says. The answers follow from the damage calculator (``validate()``).
* predict-tera (from replays): the opponent's real move and its Tera choice is among the predicted replies. The
  opponent's view in these positions has Tera available, which the shipped search's view never does."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_first_with_tera, assert_predicted_with_tera

pytestmark = [pytest.mark.eval, pytest.mark.tera]


@pytest.mark.parametrize("case_id", case_ids("tera", role="propose-tera"))
def test_tera_decision(case_id, fx, recorder):
    truth, pos = TRUTH[case_id], fx.position(case_id)
    kind = f"propose: {truth['failure']}"
    out = recorder.call("tera", kind, case_id, lambda: recorder.backend.propose(pos.state, pos.opp_state))
    if out is not None:
        recorder.check("tera", kind, case_id, lambda: assert_first_with_tera(out.value, truth["right"], truth["right_tera"]),
                       outs=[out], size=len(out.value))


@pytest.mark.parametrize("case_id", case_ids("tera", role="predict-tera"))
def test_predict_tera(case_id, fx, recorder):
    if not hasattr(recorder.backend, "predict"):
        pytest.skip("this backend has no predict role")
    truth, pos = TRUTH[case_id], fx.position(case_id)
    kind = "predict: opponent Terastallizes" if truth["actual_tera"] else "predict: opponent holds Tera"
    out = recorder.call("tera", kind, case_id, lambda: recorder.backend.predict(pos.state, pos.opp_state))
    if out is not None:
        recorder.check("tera", kind, case_id, lambda: assert_predicted_with_tera(out.value, truth["actual"], truth["actual_tera"]),
                       outs=[out], size=len(out.value))
