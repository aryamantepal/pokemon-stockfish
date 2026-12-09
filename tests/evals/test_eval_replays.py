"""replays: positions rebuilt from battle replays (``replays_to_fixtures.py``).

* predict: is the opponent's actual move among the predicted replies? Ground truth: what it played in the replay.
* loss-turn: from a turn where our bot lost the most material more than the opponent, is the first candidate
  something other than what the bot played? Unreviewed cases only know the played action was a candidate for a
  mistake. A case with ``right`` set (after a person looked at the replay) is scored as "the first candidate is one of
  ``right``" instead."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_first_is, assert_first_is_not, assert_predicted, chance_recall

pytestmark = [pytest.mark.eval, pytest.mark.replays]


@pytest.mark.parametrize("case_id", case_ids("replays", role="predict"))
def test_replay_actual_move_is_among_predicted_replies(case_id, fx, recorder):
    if not hasattr(recorder.backend, "predict"):
        pytest.skip("this backend has no predict role")
    truth, pos = TRUTH[case_id], fx.position(case_id)
    out = recorder.call("replays", "predict recall", case_id, lambda: recorder.backend.predict(pos.state, pos.opp_state))
    if out is None:
        return
    n = len(out.value)
    recorder.check("replays", "predict recall", case_id, lambda: assert_predicted(out.value, truth["actual"]),
                   outs=[out], chance=chance_recall(truth["n_opp_actions"], n), size=n)


@pytest.mark.parametrize("case_id", case_ids("replays", role="loss-turn"))
def test_loss_turn(case_id, fx, recorder):
    truth, pos = TRUTH[case_id], fx.position(case_id)
    reviewed = bool(truth.get("right"))
    kind = "loss turn: first candidate is a reviewed answer" if reviewed else "loss turn: first candidate is not the played action (unreviewed)"
    out = recorder.call("replays", kind, case_id, lambda: recorder.backend.propose(pos.state, pos.opp_state))
    if out is None:
        return
    if reviewed:
        recorder.check("replays", kind, case_id, lambda: assert_first_is(out.value, truth["right"]), outs=[out],
                       size=len(out.value))
    else:
        recorder.check("replays", kind, case_id, lambda: assert_first_is_not(out.value, truth["played"]), outs=[out],
                       chance=1 - 1 / truth["n_actions"], size=len(out.value))
