"""propose: is a good action among the candidates? Ground truth: the actions whose Showdown playout win rate is within
10 points of the best from this position (``fixtures/ground_truth.json`` keeps every action's rate)."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_recall_at_k, chance_recall_set

pytestmark = [pytest.mark.eval, pytest.mark.propose]


@pytest.mark.parametrize("case_id", case_ids("propose"))
def test_best_action_is_among_candidates(case_id, fx, recorder):
    truth, pos = TRUTH[case_id], fx.position(case_id)
    out = recorder.call("propose", "recall (as shipped)", case_id, lambda: recorder.backend.propose(pos.state, pos.opp_state))
    if out is None:
        return
    n = len(out.value)
    chance = chance_recall_set(truth["n_actions"], len(truth["good"]), n)
    recorder.check("propose", "recall (as shipped)", case_id, lambda: assert_recall_at_k(out.value, truth["good"]),
                   outs=[out], chance=chance, size=n)
    # The first candidate alone: what an agent that plays one action (Porimon) is scored on, so the rows compare
    recorder.check("propose", "recall (first candidate only)", case_id, lambda: assert_recall_at_k(out.value[:1], truth["good"]),
                   chance=chance_recall_set(truth["n_actions"], len(truth["good"]), 1), size=1)
    if out.llm_only is not None:
        # PokeChamp adds HeuristicBot's pick to the model's list; this scores the model's own list
        recorder.check("propose", "recall (model's own list)", case_id,
                       lambda: assert_recall_at_k(out.llm_only, truth["good"]),
                       chance=chance_recall_set(truth["n_actions"], len(truth["good"]), max(1, len(out.llm_only))),
                       size=len(out.llm_only))
