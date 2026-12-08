"""Tests for scripts/leaf_failure_figures.py: table builder on a tiny fixture, determinism, and doc checks."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import pytest

from scripts import leaf_failure_figures as lff


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_build_diagnostic_table_on_tiny_fixture(tmp_path: Path) -> None:
    positions = [
        {"id": "s0", "kind": "single", "group": None, "decision": None},
        {"id": "s1", "kind": "single", "group": None, "decision": None},
        {"id": "s2", "kind": "single", "group": None, "decision": None},
        {"id": "p0", "kind": "pair", "group": "d0/g0", "decision": "d0"},
        {"id": "p1", "kind": "pair", "group": "d0/g0", "decision": "d0"},
        {"id": "p2", "kind": "pair", "group": "d0/g1", "decision": "d0"},
        {"id": "p3", "kind": "pair", "group": "d0/g1", "decision": "d0"},
    ]
    _write_jsonl(tmp_path / "positions.jsonl", positions)

    # Filled truth: group d0/g0 mean = 0.70, group d0/g1 mean = 0.60 -> best-two gap = 10.0 pts
    truth = [
        {"id": "s0", "truth": 0.20, "truth_filled": 0.20},
        {"id": "s1", "truth": 0.50, "truth_filled": 0.50},
        {"id": "s2", "truth": 0.80, "truth_filled": 0.80},
        {"id": "p0", "truth": None, "truth_filled": 0.60},
        {"id": "p1", "truth": None, "truth_filled": 0.80},
        {"id": "p2", "truth": None, "truth_filled": 0.55},
        {"id": "p3", "truth": None, "truth_filled": 0.65},
    ]
    _write_jsonl(tmp_path / "ground_truth.jsonl", truth)

    # Heuristic strictly increases with truth_filled across all 7 positions and within each pair
    heur = [
        {"id": "s0", "heuristic": -1.0},
        {"id": "s1", "heuristic": 2.0},
        {"id": "s2", "heuristic": 6.0},
        {"id": "p0", "heuristic": 3.0},
        {"id": "p1", "heuristic": 5.0},
        {"id": "p2", "heuristic": 2.5},
        {"id": "p3", "heuristic": 4.0},
    ]
    _write_jsonl(tmp_path / "heuristic.jsonl", heur)

    # Tiny fake model: singles repeated 3 times with known SD, 1 parse failure, known costs
    model_rows = [
        {"id": "s0", "rep": 0, "model": "fake-model", "score": 0.30, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s0", "rep": 1, "model": "fake-model", "score": 0.40, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s0", "rep": 2, "model": "fake-model", "score": 0.50, "parse_failed": True, "error": None, "cost_usd": 0.01},
        {"id": "s1", "rep": 0, "model": "fake-model", "score": 0.50, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s1", "rep": 1, "model": "fake-model", "score": 0.50, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s1", "rep": 2, "model": "fake-model", "score": 0.50, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s2", "rep": 0, "model": "fake-model", "score": 0.70, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s2", "rep": 1, "model": "fake-model", "score": 0.80, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "s2", "rep": 2, "model": "fake-model", "score": 0.90, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "p0", "rep": 0, "model": "fake-model", "score": 0.65, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "p1", "rep": 0, "model": "fake-model", "score": 0.55, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "p2", "rep": 0, "model": "fake-model", "score": 0.60, "parse_failed": False, "error": None, "cost_usd": 0.01},
        {"id": "p3", "rep": 0, "model": "fake-model", "score": 0.50, "parse_failed": False, "error": None, "cost_usd": 0.01},
    ]
    _write_jsonl(tmp_path / "scores-fake-model.jsonl", model_rows)

    table = lff.build_diagnostic_table(tmp_path)
    assert table["n_positions"] == 7
    assert table["n_singles"] == 3
    assert table["n_decisions"] == 1
    assert table["median_best_two_gap"] == pytest.approx(10.0)
    assert table["mean_best_two_gap"] == pytest.approx(10.0)

    by_name = {r["scorer"]: r for r in table["scorers"]}
    assert set(by_name) == {"heuristic", "fake-model"}

    h = by_name["heuristic"]
    assert h["repeat_sd"] == 0.0
    assert h["rho_filled"] > 0.9
    assert h["within_pair_corr"] > 0.9

    m = by_name["fake-model"]
    expected_repeat_sd = statistics.mean([10.0, 0.0, 10.0])
    assert m["repeat_sd"] == pytest.approx(expected_repeat_sd)
    assert m["parse_failures"] == 1
    assert m["diag_cost_usd"] == pytest.approx(0.13)
    assert m["within_pair_corr"] < 0.0

    # Renderers work on the tiny fixture and return valid deterministic SVG
    svg1 = lff.render_noise_vs_gap_svg(table)
    assert svg1.startswith("<svg ") and svg1.strip().endswith("</svg>")
    assert "fake-model" in svg1
    assert svg1 == lff.render_noise_vs_gap_svg(table)


def test_real_doc_citations_and_deterministic_svgs() -> None:
    diag = lff.build_diagnostic_table(lff.DIAG_DIR)
    battle = lff.collect_battle_stats(lff.REPO_ROOT)

    svg_a = lff.render_noise_vs_gap_svg(diag)
    svg_b = lff.render_score_distribution_svg(diag, battle["parse_audit"])
    assert svg_a == (lff.DEFAULT_FIG_DIR / "leaf_noise_vs_gap.svg").read_text(encoding="utf-8")
    assert svg_b == (lff.DEFAULT_FIG_DIR / "leaf_score_distribution.svg").read_text(encoding="utf-8")

    results = lff.verify_markdown_doc(lff.DEFAULT_DOC, lff.REPO_ROOT, diag, battle)
    failed = [(lbl, detail) for lbl, ok, detail in results if not ok]
    assert not failed, f"Failed doc checks: {failed}"
