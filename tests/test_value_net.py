"""Value net v0 (#198): tags, the split, the metrics and a tiny end-to-end run on the CPU."""

import json

import numpy as np
import pytest
import torch

from agents.tinypolicy.value_data import ValueDataset, heldout_battles, is_kept, tag_battle
from agents.tinypolicy import encoder as enc
from agents.tinypolicy.value_net import (ID_SEGMENTS, SWEEP, Config, RunOptions, ValueNet, battle_bootstrap_weights,
                                         fit_logistic, rescore, run, score, validation_rows)
from agents.tinypolicy.vocab import UNKNOWN_ID, Vocabs
from infra.value_smoke import synthetic_batch


def record(c=0, b=0, challenger="Arceus", benchmark="SearchBot-v1", outcome="win", reasons=False):
    r = {"challenger": challenger, "benchmark": benchmark, "outcome": outcome, "challenger_fallbacks": c,
         "benchmark_fallbacks": b}
    if reasons:
        r["challenger_fallback_reasons"] = {}
    return r


def test_tags_and_kept_battles():
    assert tag_battle(None) == ("unknown", -1)
    assert tag_battle({"challenger": "A", "benchmark": "B", "outcome": "win"}) == ("unknown", -1)
    assert tag_battle(record()) == ("clean", 0)
    assert tag_battle(record(0, 3)) == ("fallback", 3)
    # before the audit a mirror match's two fields both held the total
    assert tag_battle(record(4, 4, "SearchBot-v1", "SearchBot-v1")) == ("fallback", 4)
    assert tag_battle(record(1, 3, "SearchBot-v1", "SearchBot-v1", reasons=True)) == ("fallback", 4)
    assert is_kept(record())
    assert not is_kept(record(0, 1))
    assert not is_kept(record(outcome="draw"))
    assert not is_kept(record(challenger="SearchBot-v1"))  # a clean mirror match is left out too
    assert not is_kept(None)


def test_split_is_by_battle_per_matchup_and_frozen():
    keys = {f"run/b{i}": ("A v B" if i % 3 else "A v C") for i in range(300)}
    held = heldout_battles(keys)
    assert held == heldout_battles(keys)
    assert len(held["A v B"]) == 20 and len(held["A v C"]) == 10
    assert set(held["A v C"]) <= {k for k, m in keys.items() if m == "A v C"}


def test_sweep_stays_under_five_million_parameters():
    sizes = Vocabs.load().sizes()
    assert sum(p.numel() for p in ValueNet(sizes).parameters()) == 554_001  # the smoke test's net
    for cfg in SWEEP:
        net = ValueNet(sizes, d_embed=cfg.d_embed, hidden=cfg.hidden, dropout=cfg.dropout)
        assert sum(p.numel() for p in net.parameters()) <= 5_000_000, cfg.name


def test_id_dropout_only_in_training_and_numeric_net():
    sizes = Vocabs.load().sizes()
    x, _ = synthetic_batch(64, sizes, seed=3)
    torch.manual_seed(0)
    net = ValueNet(sizes, id_dropout=1.0)
    net.eval()
    a = net(x)
    plain = ValueNet(sizes)
    plain.load_state_dict(net.state_dict())
    plain.eval()
    assert torch.equal(a, plain(x))  # no dropout at evaluation
    net.train()
    b = net(x)
    x_unknown = x.clone()
    for name, _ in ID_SEGMENTS:
        lo, hi = enc.OFFSETS[name]
        x_unknown[:, lo:hi] = torch.where(x[:, lo:hi] > UNKNOWN_ID, float(UNKNOWN_ID), x[:, lo:hi])
    assert torch.allclose(b, plain(x_unknown))  # every known id became <unknown>
    numeric = ValueNet(sizes, d_embed=0, hidden=(8,))
    assert not list(numeric.embed.parameters()) and numeric(x).shape == (64,)


def test_fit_logistic_recovers_the_slope():
    rng = np.random.default_rng(0)
    s = rng.normal(0, 3, 50_000)
    y = (rng.random(len(s)) < 1 / (1 + np.exp(-(0.7 * s - 0.4)))).astype(float)
    a, b = fit_logistic(s, y)
    assert a == pytest.approx(0.7, abs=0.03) and b == pytest.approx(-0.4, abs=0.05)


def test_bootstrap_resamples_whole_battles():
    battle = np.repeat(np.arange(50), 7)
    inverse, counts = battle_bootstrap_weights(battle, 200, seed=1)
    assert counts.shape == (200, 50) and (counts.sum(axis=1) == 50).all()
    assert (np.bincount(inverse) == 7).all()


def test_score_intervals_and_paired_difference():
    rng = np.random.default_rng(0)
    battle = np.repeat(np.arange(200), 10)
    y = np.repeat(rng.integers(0, 2, 200), 10).astype(float)
    good = np.where(y == 1, 0.8, 0.2)
    flat = np.full(len(y), 0.5)
    out = score({"value_net": good, "flat": flat}, y, battle, ("flat",), n_boot=300)
    g = out["models"]["value_net"]
    assert g["accuracy"]["value"] == 1.0
    assert g["log_loss"]["ci95"][0] <= g["log_loss"]["value"] <= g["log_loss"]["ci95"][1]
    diff = g["minus_flat"]["log_loss"]
    assert diff["value"] == pytest.approx(-np.log(0.8) - np.log(2))
    assert diff["ci95"][1] < 0
    assert out["battles"] == 200 and out["positions"] == 2000


def tiny_dataset(n_battles=60, per_battle=8, seed=0):
    sizes = Vocabs.load().sizes()
    n = n_battles * per_battle
    x, _ = synthetic_batch(n, sizes, seed)
    battle = np.repeat(np.arange(n_battles), per_battle).astype(np.int32)
    rng = np.random.default_rng(seed)
    won = rng.integers(0, 2, n_battles)
    y = won[battle].astype(np.float32)
    heuristic = (2 * y - 1 + rng.normal(0, 1.5, n)).astype(np.float32)
    x[:, 0] = torch.from_numpy(y)  # a feature that gives the outcome away, so the net can learn something
    return ValueDataset(
        x=x.numpy().astype(np.float16), y=y, heuristic=heuristic, heuristic_adj=heuristic - 1,
        turn=np.tile(np.arange(1, per_battle + 1), n_battles).astype(np.int16), battle_idx=battle,
        agent_idx=np.zeros(n, dtype=np.int8), opponent_idx=(battle % 2).astype(np.int8), own=np.ones(n, dtype=bool),
        names=["Arceus", "SearchBot-v1"], battle_keys=[f"r/b{i}" for i in range(n_battles)],
        battle_source=["r"] * n_battles, battle_matchup=["Arceus v Mewtwo"] * n_battles,
        battle_heldout=np.arange(n_battles) % 5 == 0,
    )


def test_validation_rows_never_split_a_battle():
    ds = tiny_dataset()
    fit, val = validation_rows(ds)
    held = np.flatnonzero(ds.heldout)
    assert len(fit) + len(val) + len(held) == len(ds)
    assert not set(ds.battle_idx[fit]) & set(ds.battle_idx[val])
    assert not set(ds.battle_idx[val]) & set(ds.battle_idx[held])


def test_run_end_to_end_on_cpu(tmp_path):
    ds = tiny_dataset()
    ds.save(tmp_path / "ds.npz")
    configs = (Config("tiny", (16,), eval_every=1), Config("tiny-numeric", (16,), d_embed=0, eval_every=50))
    report = run(tmp_path / "ds.npz", tmp_path / "out", RunOptions(configs=configs, max_epochs=3, patience=2,
                                                                   n_boot=50, device="cpu"), log=lambda _: None)
    assert report["chosen"] in {"tiny", "tiny-numeric"}
    assert [len(s["history"]) for s in report["sweep"]] == [3, 1]  # one check a step; one at the end
    assert {"value_net", "heuristic", "heuristic_adj", "base_rate"} <= set(report["overall"]["models"])
    assert report["overall"]["battles"] == 12
    assert set(report["by_turn"]) == {"1-5", "6-15"}
    assert set(report["by_opponent"]) == {"Arceus", "Mewtwo"}
    assert json.loads((tmp_path / "out" / "report.json").read_text())["run_id"] == "out"
    assert (tmp_path / "out" / "value_net.pt").exists()
    preds = np.load(tmp_path / "out" / "heldout_predictions.npz")
    assert len(preds["value_net"]) == int(ds.heldout.sum())
    assert set(report["overall"]["models"]["value_net"]) >= {"minus_heuristic", "minus_heuristic_adj"}
    again = rescore(tmp_path / "ds.npz", tmp_path / "out", n_boot=50)
    assert again["overall"] == json.loads(json.dumps(report["overall"]))
