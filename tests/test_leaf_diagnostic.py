"""The leaf diagnostic's paid scorer and analysis (results/pokechamp-leaf-diagnostic-2026-11-20), with no network."""

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

DIAG = Path(__file__).resolve().parent.parent / "results" / "pokechamp-leaf-diagnostic-2026-11-20"


def _load_scripts(*names):
    """Imports the run folder's scripts, then moves them and their ``common`` to ``leaf_diag_*`` names in
    ``sys.modules`` and takes the folder off ``sys.path``, so these generic names can't clash with other tests."""
    clashes = {name: sys.modules.pop(name) for name in ("common", *names) if name in sys.modules}
    sys.path.insert(0, str(DIAG))
    try:
        modules = [importlib.import_module(name) for name in names]
    finally:
        sys.path.remove(str(DIAG))
        for name in ("common", *names):
            if name in sys.modules:
                sys.modules[f"leaf_diag_{name}"] = sys.modules.pop(name)
        sys.modules.update(clashes)
    return modules


analyze, score_models = _load_scripts("analyze", "score_models")


def messages(text):
    return [{"role": "system", "content": "sys"}, {"role": "user", "content": text}]


def write_positions(path):
    rows = [{"id": f"p{i}", "kind": "single", "group": None, "prompt": messages("x" * 400)} for i in range(2)]
    rows += [{"id": f"p{i}", "kind": "pair", "group": "d0/p0", "prompt": messages("y" * 400)} for i in range(2, 5)]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def base_args(tmp_path, *extra):
    positions = tmp_path / "positions.jsonl"
    write_positions(positions)
    return ["--model", "claude-haiku-5-5", "--provider", "anthropic", "--price-in", "1", "--price-out", "2",
            "--positions", str(positions), "--out", str(tmp_path), *extra]


class FakeChat:
    def __init__(self, text="57", fail_after=None):
        self.text, self.calls = text, 0

    def __call__(self, msgs):
        self.calls += 1
        return SimpleNamespace(text=self.text, prompt_tokens=100, completion_tokens=2, cost_usd=100e-6 + 4e-6, latency_ms=5.0)


def fake_tokens(model, sample):
    return [100] * len(sample)


def never_chat(args):
    raise AssertionError("a dry run must not build a paid client")


def test_a_run_refuses_without_prices_or_a_cap(tmp_path):
    with pytest.raises(SystemExit):
        score_models.main(["--model", "m", "--provider", "deepseek", "--dry-run"])
    with pytest.raises(SystemExit):  # real run, prices but no cap
        score_models.main(base_args(tmp_path), make_chat_fn=never_chat, count_tokens=fake_tokens)


def test_a_dry_run_counts_calls_and_projects_cost_without_calling(tmp_path, capsys):
    score_models.main(base_args(tmp_path, "--dry-run"), make_chat_fn=never_chat, count_tokens=fake_tokens)
    summary = json.loads(capsys.readouterr().out.split("\n}", 1)[0] + "\n}")
    assert summary["calls"] == 2 * 3 + 3  # singles three times, pair sims once
    assert summary["projected_usd"] == pytest.approx(9 * (100 * 1 + 3 * 2) / 1e6)
    assert not (tmp_path / "scores-claude-haiku-5-5.jsonl").exists()


def test_a_run_logs_every_call_and_a_rerun_skips_them(tmp_path):
    chat = FakeChat()
    score_models.main(base_args(tmp_path, "--cap-usd", "1"), make_chat_fn=lambda a: chat, count_tokens=fake_tokens)
    rows = [json.loads(line) for line in (tmp_path / "scores-claude-haiku-5-5.jsonl").read_text().splitlines()]
    assert len(rows) == chat.calls == 9
    assert all(r["score"] == 0.57 and r["raw"] == "57" and r["parse_failed"] is False for r in rows)
    score_models.main(base_args(tmp_path, "--cap-usd", "1"), make_chat_fn=lambda a: chat, count_tokens=fake_tokens)
    assert chat.calls == 9


def test_the_cap_stops_the_run_before_it_is_passed(tmp_path):
    chat = FakeChat()
    # worst case per call: (100 * 1.25 + 1) * 1 / 1e6 + 256 * 2 / 1e6 = 638e-6; calls are allowed while spent + 638e-6 fits, so four of the nine run
    score_models.main(base_args(tmp_path, "--cap-usd", "0.001", "--workers", "1"), make_chat_fn=lambda a: chat, count_tokens=fake_tokens)
    rows = [json.loads(line) for line in (tmp_path / "scores-claude-haiku-5-5.jsonl").read_text().splitlines()]
    assert len(rows) == 4
    assert sum(r["cost_usd"] for r in rows) <= 0.001


def test_a_reply_with_no_number_is_flagged_not_silent(tmp_path):
    score_models.main(base_args(tmp_path, "--cap-usd", "1"), make_chat_fn=lambda a: FakeChat("I can't say"), count_tokens=fake_tokens)
    rows = [json.loads(line) for line in (tmp_path / "scores-claude-haiku-5-5.jsonl").read_text().splitlines()]
    assert all(r["score"] == 0.5 and r["parse_failed"] for r in rows)


def test_thinking_is_turned_off_where_the_model_allows_it():
    assert score_models.THINKING_OFF["claude-haiku-5-5"] == {"thinking": {"type": "disabled"}}
    assert score_models.THINKING_OFF["claude-sonnet-5-5"] == {"thinking": {"type": "between_tools"}}
    assert "claude-opus-5-5" not in score_models.THINKING_OFF


def test_spearman_handles_ties_and_constant_input():
    assert analyze.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert analyze.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert analyze.spearman([1, 1, 2, 2], [1, 2, 1, 2]) == pytest.approx(0.0)
    assert analyze.spearman([5, 5, 5], [1, 2, 3]) is None
