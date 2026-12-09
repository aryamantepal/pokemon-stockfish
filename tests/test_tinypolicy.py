"""The tiny policy pipeline (#171): decision log, state encoder, action space, model, training and agent.

``tests/fixtures/tinypolicy_decisions.jsonl.gz`` is the decision log of three local-runner battles, Mewtwo
(``v1-search``) against Alakazam (``v0-heuristic``) with both sides logged:

    python -m arena.run --challenger v1-search --benchmark v0-heuristic --matches 3 --engine local --workers 1 \\
        --seed 7 --log-decisions <dir> --log-sides both
"""

import copy
import gzip
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from agents.tinypolicy import encoder as enc  # noqa: E402
from agents.tinypolicy.actions import N_SLOTS, SWITCH, action_to_slot, legal_mask, slot_to_action, slots  # noqa: E402
from agents.tinypolicy.agent import CHECKPOINT_ENV, TinyPolicy  # noqa: E402
from agents.tinypolicy.data import Examples, examples_from_rows, fallback_sides, load_examples, split_by_battle  # noqa: E402
from agents.tinypolicy.model import (  # noqa: E402
    MASKED, ModelConfig, TinyPolicyNet, count_params, load_checkpoint, save_checkpoint, size_mb,
)
from agents.tinypolicy.train import evaluate, fit, main as train_main  # noqa: E402
from agents.tinypolicy.vocab import NO_ITEM_ID, NONE_ID, UNKNOWN_ID, Vocabs  # noqa: E402
from arena.decision_log import (  # noqa: E402
    DecisionLog, action_from_json, decision_row, read_decisions, state_from_dict, state_to_dict,
)
from pkmn_engine.action import Action  # noqa: E402
from pkmn_engine.showdown_sim import available  # noqa: E402
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"
SMALL = dict(d_model=48, n_layers=2, n_heads=4, d_ff=96, d_embed=16)

needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


@pytest.fixture(scope="module")
def rows():
    return list(read_decisions([FIXTURE]))


@pytest.fixture(scope="module")
def states(rows):
    return [state_from_dict(r["state"]) for r in rows]


@pytest.fixture(scope="module")
def vocabs():
    return Vocabs.load()


@pytest.fixture(scope="module")
def encoder(vocabs):
    return enc.Encoder(vocabs)


def move(mid, mtype="normal", bp=80, category="physical", pp=10):
    return MoveInfo(id=mid, name=mid, type=mtype, base_power=bp, accuracy=1.0, category=category, current_pp=pp, max_pp=16)


def mon(species, types=("normal",), moves=(), hp=100, **kw):
    return PokemonState(species=species, types=tuple(types), current_hp=hp, max_hp=100, moves=list(moves), **kw)


def hand_state(**kw):
    """Our Garchomp (active, four moves) with two on the bench, against a revealed Gholdengo of three."""
    team = [
        mon("garchomp", ("dragon", "ground"), [move("earthquake", "ground", 100), move("dragonclaw", "dragon"),
            move("swordsdance", "normal", 0, "status"), move("stoneedge", "rock", 100)], item="lifeorb",
            ability="roughskin", tera_type="steel"),
        mon("rotomwash", ("electric", "water"), [move("hydropump", "water", 110, "special")], item=None),
        mon("corviknight", ("flying", "steel"), [move("bravebird", "flying", 120)], hp=0, item="leftovers"),
    ]
    opp = mon("gholdengo", ("steel", "ghost"), [move("makeitrain", "steel", 120, "special")], item="unknown_item")
    state = BattleState(
        battle_id="battle-test-1", turn_number=4, active_pokemon=team[0], team=team, opponent_active=opp,
        opponent_revealed_team=[opp], field=BattleField(weather="sandstorm", side_conditions={"stealthrock": 2},
        opponent_side_conditions={"spikes": 2, "reflect": 3}), can_terastallize=True, opponent_team_size=3,
        last_turn_moves=(("us", "garchomp", "earthquake"),), trick_room=True,
    )
    for key, value in kw.items():
        setattr(state, key, value)
    return state


# --- decision log -----------------------------------------------------------------------------------


def test_state_round_trip_keeps_fields_and_aliasing():
    state = hand_state()
    state.available_actions = [Action.create_move("earthquake"), Action.create_switch("rotomwash")]
    state.available_actions_key = state._request_key()
    back = state_from_dict(state_to_dict(state))
    assert back == state
    assert back.active_pokemon is back.team[0] and back.opponent_active is back.opponent_revealed_team[0]
    assert back.get_legal_actions() == state.get_legal_actions() == state.available_actions


def test_decision_log_write_and_read_back(tmp_path):
    state = hand_state()
    log = DecisionLog(tmp_path / "log", run="run-1", sides=("benchmark",))
    assert log.logs("benchmark") and not log.logs("challenger")
    chosen = Action.create_move("earthquake", terastallize=True)
    log.write_battle([decision_row(state, chosen, own=True), decision_row(state, None, own=False)],
                     {"battle_id": "battle-x-1", "side": "benchmark", "outcome": "win", "turns": 9})
    log.write_battle([decision_row(state, chosen, own=True)], {"battle_id": "battle-x-2", "side": "benchmark",
                                                               "outcome": "loss", "turns": 3})
    got = list(read_decisions([tmp_path / "log"]))
    assert [(r["battle_id"], r["outcome"], r["own"]) for r in got] == [
        ("battle-x-1", "win", True), ("battle-x-1", "win", False), ("battle-x-2", "loss", True)]
    assert got[0]["schema"] == 1 and got[0]["run"] == "run-1" and got[0]["turn"] == 4
    assert state_from_dict(got[0]["state"]) == state
    assert action_from_json(got[0]["chosen"]) == chosen and got[1]["chosen"] is None
    assert [action_from_json(a) for a in got[0]["legal"]] == state.get_legal_actions()


def test_read_decisions_keeps_what_precedes_a_cut(tmp_path, caplog):
    log = DecisionLog(tmp_path, run="r", sides=("challenger",))
    for i in range(2):
        log.write_battle([decision_row(hand_state(), None, own=True)] * 3, {"battle_id": f"b{i}", "outcome": "win"})
    data = log.path.read_bytes()
    log.path.write_bytes(data[:-25])  # the second battle's gzip member loses its end
    with caplog.at_level(logging.WARNING):
        got = list(read_decisions([tmp_path]))
    assert [r["battle_id"] for r in got[:3]] == ["b0"] * 3 and len(got) < 6
    assert "ends early" in caplog.text


def test_fixture_rows_rebuild_their_legal_actions(rows):
    assert len({r["battle_id"] for r in rows}) == 3 and {r["side"] for r in rows} == {"challenger", "benchmark"}
    for r in rows:
        state = state_from_dict(r["state"])
        assert [action_from_json(a) for a in r["legal"]] == state.get_legal_actions()
        assert state_to_dict(state) == r["state"]
        assert r["outcome"] in ("win", "loss") and r["own"]


def test_local_runner_does_not_import_the_log_when_off():
    code = "import sys, arena.local, arena.run; assert 'arena.decision_log' not in sys.modules"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT)


def test_cli_rejects_the_log_off_the_local_engine():
    result = subprocess.run(
        [sys.executable, "-m", "arena.run", "--challenger", "random", "--log-decisions", "x"],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert result.returncode == 2 and "only supported with --engine local" in result.stderr


@needs_showdown
def test_local_battle_logs_each_side_with_its_outcome(tmp_path):
    from agents.random.agent import RandomBot
    from arena.local import BattleHost, play_battle
    from arena.runner import TimedAgentWrapper

    log = DecisionLog(tmp_path, run="live", sides=("challenger", "benchmark"))
    a, b = TimedAgentWrapper(RandomBot("A"), 2.0, seed=1), TimedAgentWrapper(RandomBot("B"), 2.0, seed=2)
    with BattleHost() as host:
        result = play_battle(host, a, b, index=1, seed=11, decision_log=log)
    got = list(read_decisions([tmp_path]))
    sides = {r["side"]: r for r in got}
    assert set(sides) == {"challenger", "benchmark"}
    assert sides["challenger"]["outcome"] == result.record["outcome"]
    assert {sides["challenger"]["outcome"], sides["benchmark"]["outcome"]} in ({"win", "loss"}, {"draw"})
    assert sides["challenger"]["role"] == "p2" and sides["challenger"]["agent"] == "A"  # odd index: challenger is p2
    for r in got:
        state = state_from_dict(r["state"])
        assert [action_from_json(x) for x in r["legal"]] == state.get_legal_actions()
        assert action_from_json(r["chosen"]) in state.get_legal_actions() and r["own"]
        assert r["seed"] == 11 and len(r["sim_seed"]) == 4 and r["turns"] == result.record["turns"]


@needs_showdown
def test_local_tournament_writes_a_shard_per_worker(tmp_path):
    from arena.local import run_local_tournament

    stats = run_local_tournament("random", "random", matches=1, workers=1, seed=3, decision_log=str(tmp_path))
    got = list(read_decisions([tmp_path]))
    assert stats.total_matches == 1 and got and {r["side"] for r in got} == {"challenger"}
    assert len(list(tmp_path.iterdir())) == 1 and len({r["run"] for r in got}) == 1


# --- action space -----------------------------------------------------------------------------------


def test_legal_mask_round_trip_on_real_positions(states):
    assert any(s.force_switch for s in states) and any(s.can_terastallize for s in states)
    for state in states:
        legal = state.get_legal_actions()
        space = slots(state)
        assert not space.unmapped
        assert int(space.mask.sum()) == len(legal)
        assert set(space.legal_actions()) == set(legal)
        assert (legal_mask(state) == space.mask).all()
        for action in legal:
            assert slot_to_action(state, action_to_slot(state, action)) == action


def test_bench_follows_team_order_and_keeps_fainted_slots():
    state = hand_state()
    space = slots(state)
    assert [m.species if m else None for m in space.bench] == ["rotomwash", "corviknight", None, None, None]
    assert space.mask[SWITCH] and not space.mask[SWITCH + 1]  # Corviknight has fainted
    assert space.moves == ["earthquake", "dragonclaw", "swordsdance", "stoneedge"]
    assert space.mask[:8].all()  # four moves, each with and without Tera


def test_struggle_and_recharge_take_a_move_slot():
    for forced in ("struggle", "recharge"):
        state = hand_state()
        state.available_actions = [Action.create_move(forced)]
        state.available_actions_key = state._request_key()
        space = slots(state)
        assert space.moves[0] == forced and space.mask.tolist() == [True] + [False] * (N_SLOTS - 1)
        assert action_to_slot(state, Action.create_move(forced)) == 0


# --- encoder ----------------------------------------------------------------------------------------


def test_encoder_shape_and_determinism(states, encoder):
    xs = [encoder.encode(s) for s in states]
    for state, x in zip(states, xs):
        assert x.shape == (enc.INPUT_DIM,) and x.dtype == np.float32 and np.isfinite(x).all()
        assert np.array_equal(x, encoder.encode(state))
        assert np.array_equal(x, encoder.encode(copy.deepcopy(state)))
        assert np.array_equal(x, enc.Encoder(Vocabs.load()).encode(state_from_dict(state_to_dict(state))))
    assert len({x.tobytes() for x in xs}) > 0.9 * len(xs)


def test_encoder_layout_matches_the_state(states, encoder, vocabs):
    assert sum(int(np.prod(s)) for s in enc.SEGMENTS.values()) == enc.INPUT_DIM
    for state in states:
        x = encoder.encode(state)
        seg = enc.split(x)
        assert (x[enc.MASK_START:enc.MASK_START + N_SLOTS] == legal_mask(state)).all()
        assert seg["mon_ids"][0, 0] == vocabs.species.id(state.active_pokemon.species)
        assert seg["mon_feats"][0, 2] == 1.0  # our active token is flagged active
        assert seg["mon_ids"][6, 0] == vocabs.species.id(state.opponent_active.species)
        for j, m in enumerate(slots(state).bench):  # switch slot j is our Pokémon 1 + j (token 2 + j)
            assert seg["mon_ids"][1 + j, 0] == (vocabs.species.id(m.species) if m else NONE_ID)
        unseen = (state.opponent_team_size or 0) - len(state.opponent_revealed_team)
        assert int(seg["mon_feats"][6:, 1].sum()) == max(unseen, 0)
        for name, size in (("species", 0), ("items", 1), ("abilities", 2), ("types", 3)):
            assert seg["mon_ids"][:, size].max() < len(getattr(vocabs, name))


def test_encoder_uses_explicit_unknown_tokens(encoder, vocabs):
    state = hand_state()
    state.team[1].species = "notapokemon"
    seg = enc.split(encoder.encode(state))
    assert seg["mon_ids"][0, 1] == vocabs.items.id("lifeorb") and seg["mon_ids"][0, 3] == vocabs.types.id("steel")
    assert seg["mon_ids"][1, 0] == UNKNOWN_ID  # a species missing from the table
    assert seg["mon_ids"][1, 1] == NO_ITEM_ID  # known to hold nothing
    assert seg["mon_ids"][6, 1] == UNKNOWN_ID and seg["mon_ids"][6, 3] == UNKNOWN_ID  # unrevealed item, Tera type
    assert (seg["mon_ids"][7:9] == UNKNOWN_ID).all() and seg["mon_feats"][7:9, 1].tolist() == [1.0, 1.0]  # unseen
    assert (seg["mon_ids"][9:] == NONE_ID).all() and (seg["mon_feats"][9:] == 0).all()  # no such Pokémon
    g = seg["global"]
    assert g[3] == 1.0 and g[4 + 3] == 1.0  # Trick Room; sandstorm is the third weather
    eq = seg["move_feats"][0, 0]
    assert eq[9] == 1.0 and eq[10] == pytest.approx(0.5)  # Earthquake: STAB, super effective on Gholdengo


# --- model, checkpoints and training ----------------------------------------------------------------


def test_default_model_is_about_two_million_parameters(states, encoder, vocabs):
    model = TinyPolicyNet(ModelConfig.for_vocabs(vocabs)).eval()
    assert 1_500_000 < count_params(model) < 3_000_000 and size_mb(model) < 150
    x = torch.from_numpy(np.stack([encoder.encode(s) for s in states[:20]]))
    with torch.no_grad():
        logits, value = model(x)
    assert logits.shape == (20, N_SLOTS) and value.shape == (20,)
    masks = torch.from_numpy(np.stack([legal_mask(s) for s in states[:20]]))
    assert (logits[~masks] == MASKED).all() and (logits[masks] > MASKED).all()


def test_checkpoint_round_trip_and_layout_check(tmp_path, states, encoder, vocabs):
    torch.manual_seed(0)
    model = TinyPolicyNet(ModelConfig.for_vocabs(vocabs, **SMALL)).eval()
    save_checkpoint(tmp_path / "m.pt", model, vocabs, train={"note": "test"})
    loaded, loaded_vocabs, data = load_checkpoint(tmp_path / "m.pt")
    x = torch.from_numpy(np.stack([encoder.encode(s) for s in states[:8]]))
    with torch.no_grad():
        assert torch.equal(model(x)[0], loaded(x)[0])
    assert loaded_vocabs.to_dict() == vocabs.to_dict() and data["train"] == {"note": "test"}
    data["encoder"] = {**data["encoder"], "input_dim": 1}
    torch.save(data, tmp_path / "old.pt")
    with pytest.raises(ValueError, match="encoder"):
        load_checkpoint(tmp_path / "old.pt")


def test_split_by_battle_never_splits_a_battle(rows, encoder):
    ex, counts = examples_from_rows(rows, encoder)
    assert len(ex) == len(rows) and counts["examples"] == len(rows)
    battles = ex.battle
    train, val = split_by_battle(battles, 0.5, seed=1)
    assert len(train) and len(val) and len(train) + len(val) == len(ex)
    assert not {battles[i] for i in train} & {battles[i] for i in val}
    assert (split_by_battle(battles, 0.5, seed=1)[1] == val).all()
    only, counts = examples_from_rows(rows, encoder, agents=["SearchBot-v1"])
    assert set(only.agent) == {"SearchBot-v1"} and counts["other agent"] > 0
    flagged = [dict(r, own=False) if i % 2 else r for i, r in enumerate(rows)]
    assert len(examples_from_rows(flagged, encoder)[0]) == (len(rows) + 1) // 2


def test_drop_fallbacks_leaves_out_one_side_of_a_battle(rows, encoder, tmp_path):
    shard = tmp_path / "log"
    shard.mkdir()
    with gzip.open(shard / "a.jsonl.gz", "wt") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    first = rows[0]
    side = first["side"]
    results = tmp_path / "results.jsonl"
    results.write_text(json.dumps({"battle_id": first["battle_id"], f"{side}_fallbacks": 3,
                                   "challenger_fallbacks" if side == "benchmark" else "benchmark_fallbacks": 0}) + "\n")
    assert fallback_sides(results) == {(first["battle_id"], side)}
    gone = sum(1 for r in rows if r["battle_id"] == first["battle_id"] and r["side"] == side)
    kept, counts = load_examples([shard], encoder, drop_fallbacks={shard: results})
    base, _ = load_examples([shard], encoder)
    assert gone > 0 and counts["fallback"] == gone and len(kept) == len(base) - gone


def test_overfits_fifty_decisions(rows, encoder, vocabs):
    ex, _ = examples_from_rows(rows, encoder, limit=50)
    idx = np.arange(len(ex))
    torch.manual_seed(0)
    model = TinyPolicyNet(ModelConfig.for_vocabs(vocabs, **SMALL))
    before = evaluate(model, ex, idx, torch.device("cpu"))["top1"]
    fit(model, ex, idx, idx[:0], epochs=300, batch_size=10, lr=3e-3, weight_decay=0.0, seed=0)
    after = evaluate(model, ex, idx, torch.device("cpu"))
    assert len(ex) == 50 and after["top1"] >= 0.98 > before
    assert after["value_loss"] < 0.2  # the outcomes are memorised too


def test_train_cli_writes_loadable_checkpoints(tmp_path, capsys):
    out = tmp_path / "ckpt"
    code = train_main(["--data", str(FIXTURE), "--out", str(out), "--epochs", "2", "--device", "cpu",
                       "--val-frac", "0.45", "--d-model", "32", "--layers", "1", "--heads", "2", "--d-ff", "64",
                       "--d-embed", "8", "--cache", str(tmp_path / "cache.npz")])
    assert code == 0
    text = capsys.readouterr().out
    assert "held-out top-1" in text and "parameters" in text
    for name in ("best.pt", "last.pt"):
        model, _, data = load_checkpoint(out / name)
        assert data["train"]["battles"] == 3 and data["train"]["val_examples"] > 0
    assert len((out / "metrics.jsonl").read_text().splitlines()) == 2
    cached = Examples.load(tmp_path / "cache.npz")
    assert len(cached) > 100 and cached.x.dtype == np.float16


# --- agent ------------------------------------------------------------------------------------------


def test_agent_without_a_checkpoint_warns_and_plays_legal(monkeypatch, caplog, states, tmp_path):
    monkeypatch.setenv(CHECKPOINT_ENV, str(tmp_path / "missing.pt"))
    with caplog.at_level(logging.WARNING):
        agent = TinyPolicy()
    assert "no checkpoint" in caplog.text and agent.net is None
    for state in states[:30]:
        assert agent.choose_action(state) in state.get_legal_actions()


def test_agent_plays_the_best_legal_slot(monkeypatch, tmp_path, states, encoder, vocabs):
    torch.manual_seed(1)
    model = TinyPolicyNet(ModelConfig.for_vocabs(vocabs)).eval()
    save_checkpoint(tmp_path / "best.pt", model, vocabs)
    monkeypatch.setenv(CHECKPOINT_ENV, str(tmp_path / "best.pt"))
    from arena.runner import load_agent_from_path

    agent = load_agent_from_path(str(ROOT / "agents" / "tinypolicy" / "agent.py"))
    assert type(agent).__name__ == "TinyPolicy" and agent.net is not None
    agent.choose_action(states[0])  # warm up
    start = time.perf_counter()
    actions = [agent.choose_action(s) for s in states]
    ms = (time.perf_counter() - start) * 1000 / len(states)
    for state, action in zip(states, actions):
        assert action in state.get_legal_actions()
        x = torch.from_numpy(encoder.encode(state)).unsqueeze(0)
        with torch.no_grad():
            best = int(model(x)[0].argmax())
        assert action == slot_to_action(state, best)
    assert ms < 100, f"{ms:.1f} ms a decision"


# --- offline RL (#176) ------------------------------------------------------------------------------


def test_examples_keep_turns_and_returns_discount(rows, encoder):
    from agents.tinypolicy.offline_rl import returns

    ex, _ = examples_from_rows(rows, encoder)
    assert ex.turn is not None and ex.length is not None and (ex.length >= ex.turn).all()
    flat = returns(ex)
    assert set(np.unique(flat)) <= {-1.0, 0.0, 1.0} and (np.sign(flat) == np.sign(2 * ex.value - 1)).all()
    disc = returns(ex, 0.9)
    assert (np.abs(disc) <= np.abs(flat) + 1e-6).all() and np.abs(disc).min() < 1.0
    last = ex.turn == ex.length
    assert last.any() and np.allclose(np.abs(disc[last]), 1.0)  # nothing left to discount on the last turn


def test_old_cache_without_turns_loads_but_cannot_discount(rows, encoder, tmp_path):
    from agents.tinypolicy.offline_rl import returns

    ex, _ = examples_from_rows(rows, encoder, limit=20)
    ex.save(tmp_path / "new.npz")
    assert Examples.load(tmp_path / "new.npz").turn is not None
    ex.turn = ex.length = None
    ex.save(tmp_path / "old.npz")
    old = Examples.load(tmp_path / "old.npz")
    assert old.turn is None and len(returns(old)) == 20
    with pytest.raises(ValueError, match="turn numbers"):
        returns(old, 0.9)


def test_make_weights_modes(rows, encoder):
    from agents.tinypolicy.offline_rl import make_weights, returns

    ex, _ = examples_from_rows(rows, encoder)
    train, _ = split_by_battle(ex.battle, 0.0)
    ret = returns(ex)
    flt = make_weights(ex, train, "filter", ret=ret)
    assert flt[ex.value < 0.5].max() == 0 and np.isclose(flt[train].mean(), 1.0)
    no_baseline = make_weights(ex, train, "return", ret=ret, beta=1.0)
    assert np.isclose(no_baseline[train].mean(), 1.0) and no_baseline[ex.value > 0.5].min() > no_baseline[ex.value < 0.5].max()
    # a value estimate that already expects the outcome leaves no advantage: the weights go flat
    sure = (0.5 + 0.5 * ret).astype(np.float32)
    assert np.allclose(make_weights(ex, train, "awbc", ret=ret, v=sure), 1.0, atol=1e-5)
    # a value estimate that expects the opposite doubles the advantage of a decision, so it weighs more
    wrong = (1.0 - sure).astype(np.float32)
    assert np.isclose(make_weights(ex, train, "awbc", ret=ret, v=wrong, max_weight=1e9, beta=1.0)[train].mean(), 1.0)
    with pytest.raises(ValueError):
        make_weights(ex, train, "awbc", ret=ret)
    with pytest.raises(ValueError):
        make_weights(ex, train, "nope", ret=ret)


def test_weighted_fit_follows_the_weights(rows, encoder, vocabs):
    """The same positions twice, the second copy with a wrong label and no weight: the model learns the first."""
    ex, _ = examples_from_rows(rows, encoder, limit=60)
    first_of = {}
    for i in range(len(ex)):  # one copy per position, so no two labels contradict each other
        first_of.setdefault(ex.x[i].tobytes(), i)
    ex = ex.subset(sorted(first_of.values()))
    n = len(ex)
    both = Examples(np.concatenate([ex.x, ex.x]), np.concatenate([ex.slot, (ex.slot + 1) % N_SLOTS]),
                    np.concatenate([ex.value, ex.value]), np.concatenate([ex.n_legal, ex.n_legal]),
                    ex.battle + ex.battle, ex.agent + ex.agent)
    w = np.concatenate([np.full(n, 2.0), np.zeros(n)]).astype(np.float32)
    torch.manual_seed(0)
    model = TinyPolicyNet(ModelConfig.for_vocabs(vocabs, **SMALL))
    all_idx = np.arange(2 * n)
    fit(model, both, all_idx, all_idx[:0], epochs=200, batch_size=20, lr=3e-3, weight_decay=0.0, seed=0, weights=w)
    cpu = torch.device("cpu")
    assert evaluate(model, both, np.arange(n), cpu)["top1"] >= 0.98
    assert evaluate(model, both, np.arange(n, 2 * n), cpu, weights=w)["top1"] < 0.2


def test_cross_fit_values_are_held_out(rows, encoder, vocabs):
    from agents.tinypolicy.offline_rl import cross_fit_values, returns

    ex, _ = examples_from_rows(rows, encoder)
    train, val = split_by_battle(ex.battle, 0.0)
    target = (0.5 + 0.5 * returns(ex)).astype(np.float32)
    v, report = cross_fit_values(ex, train, val, target, ModelConfig.for_vocabs(vocabs, **SMALL), folds=3, epochs=2)
    assert len(report["folds"]) == 3 and np.isfinite(v[train]).all() and ((v[train] > 0) & (v[train] < 1)).all()
    assert report["oof_bce"] > 0 and "base_rate_bce" in report


def test_train_cli_offline_rl_modes(tmp_path, capsys):
    base = ["--data", str(FIXTURE), "--epochs", "2", "--device", "cpu", "--val-frac", "0.45", "--d-model", "32",
            "--layers", "1", "--heads", "2", "--d-ff", "64", "--d-embed", "8", "--cache", str(tmp_path / "c.npz")]
    for mode, extra in (("awbc", ["--value-epochs", "1", "--gamma", "0.97", "--value-cache", str(tmp_path / "v.npz")]),
                        ("return", []), ("filter", [])):
        out = tmp_path / mode
        assert train_main(base + ["--out", str(out), "--offline-rl", mode, *extra]) == 0
        text = capsys.readouterr().out
        assert f"{mode} weights" in text
        _, _, data = load_checkpoint(out / "best.pt")
        assert data["train"]["offline_rl"]["weights"]["effective_share"] <= 1.0 + 1e-6
        assert "policy_loss_w" in data["train"]["metrics"]["val"]
    assert (tmp_path / "v.npz").exists()
    # the value cache is reused instead of refitting
    assert train_main(base + ["--out", str(tmp_path / "again"), "--offline-rl", "awbc", "--gamma", "0.97",
                              "--value-cache", str(tmp_path / "v.npz")]) == 0
    assert "Read cross-fitted values" in capsys.readouterr().out
