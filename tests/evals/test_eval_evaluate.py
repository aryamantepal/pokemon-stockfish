"""evaluate: does the score order two sibling positions the way their playout win rates do, and give the same answer
twice? Pairs come from one search decision's leaves (the leaf diagnostic), kept only where the playout win rates differ
by 15 points (20 for single leaves, which have fewer playouts behind them)."""

import pytest

from eval_fixtures import TRUTH, case_ids
from eval_metrics import assert_ordered, assert_repeatable

pytestmark = [pytest.mark.eval, pytest.mark.evaluate]
REPEAT_TOLERANCE = 0.05  # of the score's range: 5 points on a 0-1 score


@pytest.mark.parametrize("case_id", case_ids("evaluate"))
def test_orders_siblings_and_repeats(case_id, fx, recorder):
    if not hasattr(recorder.backend, "evaluate"):
        pytest.skip("this backend has no evaluate role")
    truth = TRUTH[case_id]
    scores, outs = {}, []
    for side in ("better", "worse"):
        pos = fx.position(truth[side])
        values = []
        for _ in range(recorder.repeats):
            out = recorder.call("evaluate", "within-pair order", case_id,
                                lambda: recorder.backend.evaluate(pos.state, pos.opp_state))
            if out is None:
                return
            outs.append(out)
            values.append(out.value)
        scores[side] = values
    mean = {k: sum(v) / len(v) for k, v in scores.items()}
    recorder.check("evaluate", "within-pair order", case_id, lambda: assert_ordered(mean["better"], mean["worse"]),
                   outs=outs, chance=0.5)
    tolerance = REPEAT_TOLERANCE * recorder.backend.score_range

    def repeatable():
        for values in scores.values():
            assert_repeatable(values, tolerance)

    recorder.check("evaluate", "repeat noise", case_id, repeatable)
