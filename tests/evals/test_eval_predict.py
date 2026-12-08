"""predict: is the opponent's actual move among the predicted replies? Ground truth: what the opponent (a SearchBot)
played in a recorded battle, from the position the role is shown."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_predicted, chance_recall

pytestmark = [pytest.mark.eval, pytest.mark.predict]


@pytest.mark.parametrize("case_id", case_ids("predict"))
def test_actual_move_is_among_predicted_replies(case_id, fx, recorder):
    if not hasattr(recorder.backend, "predict"):
        pytest.skip("this backend has no predict role")
    truth, pos = TRUTH[case_id], fx.position(case_id)
    out = recorder.call("predict", "recall", case_id, lambda: recorder.backend.predict(pos.state, pos.opp_state))
    if out is None:
        return
    n = len(out.value)
    recorder.check("predict", "recall", case_id, lambda: assert_predicted(out.value, truth["actual"]),
                   outs=[out], chance=chance_recall(truth["n_opp_actions"], n), size=n)
    if out.llm_only is not None:
        recorder.check("predict", "recall (model's own list)", case_id,
                       lambda: assert_predicted(out.llm_only, truth["actual"]),
                       chance=chance_recall(truth["n_opp_actions"], max(1, len(out.llm_only))), size=len(out.llm_only))
