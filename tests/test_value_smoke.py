"""The Modal value-net smoke test (#197), run here on the CPU with no Modal: ``infra/value_smoke.py``."""

import json
import shutil
from pathlib import Path

import pytest
import torch

from agents.tinypolicy import encoder as enc
from agents.tinypolicy.vocab import Vocabs
from agents.tinypolicy.value_net import ValueNet
from infra.value_smoke import MAX_POSITIONS, run_smoke, synthetic_batch

FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"


def check_report(report, data_dir):
    out = data_dir / "checkpoints" / "smoke" / report["run_id"]
    assert json.loads((out / "report.json").read_text()) == report
    assert report["checkpoint"] == f"checkpoints/smoke/{report['run_id']}/value_net.pt"
    saved = torch.load(out / "value_net.pt", weights_only=True)
    assert saved["encoder"] == enc.layout()
    assert report["loss_after"] < report["loss_before"]


def test_empty_data_dir_trains_on_a_synthetic_batch(tmp_path):
    report = run_smoke(tmp_path, steps=40, max_positions=64, device="cpu")
    assert report["data_source"] == "synthetic"
    assert report["positions"] == 64
    assert report["shards_found"] == 0
    check_report(report, tmp_path)


def test_decision_logs_in_nested_run_directories_are_read(tmp_path):
    run = tmp_path / "decisions" / "some-run"
    run.mkdir(parents=True)
    shutil.copy(FIXTURE, run / FIXTURE.name)
    report = run_smoke(tmp_path, steps=40, max_positions=100, device="cpu")
    assert report["data_source"] == "decisions"
    assert report["shards_found"] == 1
    assert 0 < report["positions"] <= 100
    assert report["battles"] >= 1
    check_report(report, tmp_path)


def test_synthetic_ids_stay_inside_their_tables():
    sizes = Vocabs.load().sizes()
    x, y = synthetic_batch(32, sizes, seed=3)
    assert x.shape == (32, enc.INPUT_DIM)
    assert set(y.tolist()) <= {0.0, 1.0}
    ValueNet(sizes)(x)  # an id past its table would raise here


@pytest.mark.parametrize("kwargs", [{"max_positions": 0}, {"max_positions": MAX_POSITIONS + 1}, {"steps": 0}])
def test_rejects_sizes_outside_the_smoke_test(tmp_path, kwargs):
    with pytest.raises(ValueError):
        run_smoke(tmp_path, device="cpu", **kwargs)
