"""arena/paired.py: the paired comparison of two runs played with the same seeds."""

import json

import pytest

from arena.paired import compare, main, mcnemar_p


def test_compare_pairs_by_battle_and_counts_discordant_battles():
    a = {f"b{i}": 1.0 for i in range(10)}
    b = {f"b{i}": 1.0 if i < 2 else 0.0 for i in range(10)}
    b["b9"] = 1.0
    a["b9"] = 0.0
    a["only-a"] = 1.0
    r = compare(a, b)
    assert (r.n, r.score_a, r.score_b, r.a_only, r.b_only) == (10, 9.0, 3.0, 7, 1)
    assert r.difference == pytest.approx(0.6) and r.low < 0.6 < r.high
    assert r.p_value == pytest.approx(mcnemar_p(7, 1)) and r.p_value < 0.1


def test_mcnemar_exact_values():
    assert mcnemar_p(0, 0) == 1.0
    assert mcnemar_p(8, 1) == pytest.approx(2 * 10 / 512)
    assert mcnemar_p(5, 5) == 1.0


def test_compare_needs_shared_battles():
    with pytest.raises(ValueError, match="same --seed"):
        compare({"x": 1.0}, {"y": 0.0})


def test_main_reads_results_files(tmp_path, capsys):
    for name, outcomes in (("a", ["win", "win", "draw"]), ("b", ["loss", "win", "loss"])):
        lines = [json.dumps({"battle_id": f"battle-{i}", "outcome": o}) for i, o in enumerate(outcomes)]
        (tmp_path / f"{name}.jsonl").write_text("\n".join(lines) + "\n")
    assert main([str(tmp_path / "a.jsonl"), str(tmp_path / "b.jsonl")]) == 0
    out = capsys.readouterr().out
    assert "3 paired battles" in out and "A minus B: +50.0 points" in out
