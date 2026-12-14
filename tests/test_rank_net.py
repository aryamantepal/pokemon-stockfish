"""Value net v1 (#198): Arceus's root search in the decision log, the self-play generator, the move-ranking dataset,
and the ranking losses and net."""

import gzip
import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from agents.arceus.agent import Arceus  # noqa: E402
from agents.arceus_traced.agent import ArceusTraced  # noqa: E402
from agents.pokechamp import search  # noqa: E402
from agents.pokechamp_nollm.agent import search_record  # noqa: E402
from agents.random.agent import RandomBot  # noqa: E402
from agents.tinypolicy import rank_selfplay  # noqa: E402
from agents.tinypolicy.actions import N_SLOTS, slots  # noqa: E402
from agents.tinypolicy.encoder import INPUT_DIM, MASK_START  # noqa: E402
from agents.tinypolicy.rank_data import RankDataset, build, drop_reason, is_heldout, slot_values  # noqa: E402
from agents.tinypolicy.rank_net import (  # noqa: E402
    MASKED, RankNet, TrainOptions, listwise_loss, pair_terms, pairwise_loss, rank_metrics, run as train_run,
    target_distribution,
)
from agents.tinypolicy.vocab import Vocabs  # noqa: E402
from arena.decision_log import action_to_json, decision_row, read_decisions, state_from_dict  # noqa: E402
from pkmn_engine.action import Action  # noqa: E402
from pkmn_engine.deterministic import DeterministicEngine  # noqa: E402
from pkmn_engine.showdown_sim import available  # noqa: E402
from tests.test_pokechamp import lethal_position  # noqa: E402
from tests.test_pokechamp_depth2 import PathEngine, path_roles  # noqa: E402

FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"
NAN = float("nan")
needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def row_of(values, legal=None):
    """A [1, 13] values tensor with NaN outside ``values`` (a dict slot -> value), and scores of 0 on legal slots."""
    v = torch.full((1, N_SLOTS), NAN)
    for k, x in values.items():
        v[0, k] = x
    scores = torch.full((1, N_SLOTS), MASKED)
    for k in legal if legal is not None else values:
        scores[0, k] = 0.0
    return v, scores


# --- Losses on hand cases ----------------------------------------------------------------------------------------


def test_listwise_target_is_a_softmax_of_the_clipped_values_over_siblings_only():
    v, scores = row_of({0: 0.0, 3: 5.0 * math.log(3)}, legal=[0, 3, 8])
    target = target_distribution(v, ~torch.isnan(v), clip=50, temperature=5.0)
    assert target[0, 0].item() == pytest.approx(0.25) and target[0, 3].item() == pytest.approx(0.75)
    assert target[0, 8].item() == 0.0 and target.sum().item() == pytest.approx(1.0)
    # A battle end (+1000) is clipped: 50 / 5 = 10 logits over the other sibling
    v, _ = row_of({0: 1000.0, 1: 0.0})
    target = target_distribution(v, ~torch.isnan(v), clip=50, temperature=5.0)
    assert target[0, 0].item() == pytest.approx(1 / (1 + math.exp(-10)))


def test_listwise_loss_on_hand_cases():
    v, scores = row_of({0: 0.0, 3: 5.0 * math.log(3)}, legal=[0, 3, 8])  # slot 8 is legal but not searched
    assert listwise_loss(scores, v, temperature=5.0).item() == pytest.approx(math.log(2))  # uniform over 2 siblings
    scores[0, 0], scores[0, 3] = 0.0, math.log(3)  # the target itself: the loss is its entropy
    entropy = -(0.25 * math.log(0.25) + 0.75 * math.log(0.75))
    assert listwise_loss(scores, v, temperature=5.0).item() == pytest.approx(entropy)
    scores[0, 8] = 100.0  # a non-sibling's score changes nothing
    assert listwise_loss(scores, v, temperature=5.0).item() == pytest.approx(entropy)


def test_pairwise_loss_on_hand_cases():
    v, scores = row_of({0: 1.0, 1: 0.0})
    assert pairwise_loss(scores, v, temperature=1.0, margin=0.5).item() == pytest.approx(math.log(2))
    scores[0, 0] = 2.0
    assert pairwise_loss(scores, v, temperature=1.0, margin=0.5, hard=True).item() == pytest.approx(
        math.log(1 + math.exp(-2)))
    y = 1 / (1 + math.exp(-1))
    soft = -(y * math.log(1 / (1 + math.exp(-2))) + (1 - y) * math.log(1 - 1 / (1 + math.exp(-2))))
    assert pairwise_loss(scores, v, temperature=1.0, margin=0.5).item() == pytest.approx(soft)
    # Siblings closer than the margin make no pair, and a row with no pair contributes nothing
    v, scores = row_of({0: 0.2, 1: 0.0})
    assert pairwise_loss(scores, v, margin=0.5).item() == 0.0


def test_pairs_are_counted_once_and_only_between_siblings():
    v, _ = row_of({0: 3.0, 2: 1.0, 5: 0.0})
    diff, pairs = pair_terms(v, ~torch.isnan(v), margin=0.5)
    assert int(pairs.sum()) == 3 and bool(pairs[0, 0, 2]) and not bool(pairs[0, 2, 0])
    assert diff[0, 0, 5].item() == 3.0


@pytest.mark.parametrize("loss", ["listwise", "pairwise"])
def test_minimising_either_loss_orders_the_siblings_as_the_search_does(loss):
    values = {0: 4.0, 1: -2.0, 4: 9.0, 8: 0.5, 9: -20.0}
    v, base = row_of(values, legal=[0, 1, 4, 8, 9, 10])
    free = torch.zeros(1, N_SLOTS, requires_grad=True)
    opt = torch.optim.Adam([free], lr=0.1)
    for _ in range(500):
        scores = torch.where(base > MASKED / 2, free, base)
        out = listwise_loss(scores, v) if loss == "listwise" else pairwise_loss(scores, v, hard=True)
        opt.zero_grad()
        out.backward()
        opt.step()
    learned = free.detach()[0]
    order = sorted(values, key=lambda k: -values[k])
    assert sorted(values, key=lambda k: -learned[k].item()) == order


def test_rank_metrics_on_a_hand_case():
    v, scores = row_of({0: 3.0, 1: 1.0, 2: 0.0})
    scores[0, 0], scores[0, 1], scores[0, 2] = 0.0, 2.0, 1.0  # picks slot 1; orders (1, 2, 0)
    m = rank_metrics(scores, v, torch.tensor([1]), margin=0.5)
    assert m["top1_best"] == 0.0 and m["top1_chance"] == pytest.approx(1 / 3)
    assert m["pairs"] == 3 and m["pair_accuracy"] == pytest.approx(1 / 3)  # only (1, 2) is in the search's order
    assert m["played_agreement"] == 1.0


def test_rank_net_scores_every_slot_and_masks_the_illegal_ones():
    net = RankNet(Vocabs.load().sizes(), d_embed=4, hidden=(16,))
    x = torch.zeros(3, INPUT_DIM)
    x[:, MASK_START + 0] = 1.0
    x[:, MASK_START + 9] = 1.0
    out = net(x)
    assert out.shape == (3, N_SLOTS)
    assert (out[:, [0, 9]] > MASKED / 2).all() and (out[:, [1, 2, 8, 12]] == MASKED).all()


# --- The search's root values ------------------------------------------------------------------------------------


def test_the_trace_keeps_every_root_value_once_the_deeper_turn_replaces_them():
    first_turn = {"a": {"x": 5, "y": 2}, "b": {"x": 4, "y": 3}, "c": {"x": 0, "y": 0}}
    roles = path_roles(lambda path: first_turn[path[0][0]][path[0][1]] if len(path) == 1 else 7)
    roles.trace = search.DecisionTrace()
    deep = search._pruned_values(PathEngine(), (), (), roles, min, 1, top_k=2, samples2=1)
    trace = roles.trace
    assert [(a.choice, v) for a, v in trace.root_values] == [("a", 2.0), ("b", 3.0), ("c", 0.0)]
    assert trace.values == deep and trace.depth2_completed is True
    assert trace.pair_values == [[5.0, 2.0], [4.0, 3.0], [0.0, 0.0]]
    assert [a.choice for a in trace.root_replies] == ["x", "y"]
    rec = search_record(trace, Action.create_move("a"), "showdown", {"depth": 2, "top_k": 2})
    assert rec["candidates"] == [["move", "a", False], ["move", "b", False], ["move", "c", False]]
    assert rec["values"] == [2.0, 3.0, 0.0] and rec["deep_values"] == [7.0, 7.0, None]
    assert rec["root_depth"] == 1 and rec["best"] == ["move", "a", False] and rec["engine"] == "showdown"
    json.dumps(rec)


def test_a_traced_arceus_keeps_its_search_and_plays_the_same_move_as_arceus():
    state = lethal_position()
    plain, traced = Arceus(), ArceusTraced()
    for agent in (plain, traced):
        agent._engine = DeterministicEngine(seed=0)
    assert traced.name == "Arceus" and traced.record_search and not plain.record_search
    action = traced.choose_action(state)
    assert action == plain.choose_action(lethal_position()) and plain.last_search is None
    rec = traced.last_search
    assert rec is not None and rec["engine"] == "fast" and rec["answer"] == "depth2"
    assert [tuple(c) for c in rec["candidates"]] == [tuple(action_to_json(a)) for a in state.get_legal_actions()]
    assert rec["best"] == action_to_json(action)
    assert len(rec["values"]) == len(rec["candidates"]) == len(rec["pair_values"])
    assert all(len(r) == len(rec["replies"]) for r in rec["pair_values"])
    assert sum(v is not None for v in rec["deep_values"]) == min(2, len(rec["candidates"]))


def test_last_search_is_cleared_when_a_decision_needs_no_search():
    agent = ArceusTraced()
    agent.last_search = {"stale": True}
    state = lethal_position()
    state.opponent_active = None  # no search without an opponent
    agent.choose_action(state)
    assert agent.last_search is None


def test_a_decision_row_carries_the_search_only_when_given():
    state = lethal_position()
    assert "search" not in decision_row(state, state.get_legal_actions()[0], own=True)
    assert decision_row(state, None, own=True, search={"values": [1.0]})["search"] == {"values": [1.0]}


class Recorder(RandomBot):
    """A random player that leaves a search record for each move, the way ArceusTraced does."""

    def choose_action(self, state):
        self.last_search = {"turn": state.turn_number}
        return super().choose_action(state)


RECORDER_FILE = """from agents.random.agent import RandomBot


class Recorder(RandomBot):
    def choose_action(self, state):
        self.last_search = {"turn": state.turn_number}
        return super().choose_action(state)
"""


@needs_showdown
@pytest.mark.parametrize("clocked", ["in_process", "agent_process"])
def test_the_local_runner_logs_the_search_and_both_seats_fallbacks(tmp_path, clocked):
    """In this process and through #206's AgentProcess, which runs each agent in a child and sends its
    ``last_search`` back with the move."""
    from arena.agent_process import AgentProcess
    from arena.decision_log import DecisionLog
    from arena.local import BattleHost, play_battle
    from arena.runner import TimedAgentWrapper

    log = DecisionLog(tmp_path / "log", run="live", sides=("challenger", "benchmark"))
    if clocked == "in_process":
        a, b = TimedAgentWrapper(Recorder("A"), 2.0, seed=1), TimedAgentWrapper(RandomBot("B"), 2.0, seed=2)
    else:
        path = tmp_path / "recorder_agent.py"
        path.write_text(RECORDER_FILE)
        a = AgentProcess(str(path), timeout_seconds=2.0, seed=1, seat="challenger")
        b = AgentProcess("random", timeout_seconds=2.0, seed=2, seat="benchmark")
    try:
        with BattleHost() as host:
            play_battle(host, a, b, index=0, seed=11, decision_log=log)
    finally:
        for proxy in (a, b):
            if isinstance(proxy, AgentProcess):
                proxy.close()
    got = list(read_decisions([tmp_path / "log"]))
    assert got
    assert {r["side"] for r in got} == {"challenger", "benchmark"}
    for r in got:
        assert r["fallbacks"] == {"challenger": {}, "benchmark": {}}
        if r["side"] == "challenger":
            assert r["search"] == {"turn": r["turn"]}
        else:
            assert "search" not in r


# --- The generator -----------------------------------------------------------------------------------------------


def record(bid, c=None, b=None, outcome="win"):
    c, b = c or {}, b or {}
    return {"battle_id": bid, "outcome": outcome, "turns": 20, "challenger": "Arceus", "benchmark": "Arceus",
            "timeouts": 0, "random_moves": 0, "agent_exceptions": 0,
            "challenger_fallbacks": sum(c.values()), "benchmark_fallbacks": sum(b.values()),
            "challenger_fallback_reasons": c, "benchmark_fallback_reasons": b}


def test_battles_are_tagged_by_either_seats_fallbacks():
    assert rank_selfplay.tag_record(record("b1"))["tag"] == "clean"
    tagged = rank_selfplay.tag_record(record("b2", b={"too_slow": 2, "no_known_opponent": 1}))
    assert tagged["tag"] == "fallback" and tagged["fallbacks"] == {"challenger": 0, "benchmark": 3}
    assert tagged["fallback_reasons"]["benchmark"] == {"too_slow": 2, "no_known_opponent": 1}
    with pytest.raises(ValueError, match="fallback_reasons"):
        rank_selfplay.tag_record({"battle_id": "old", "challenger_fallbacks": 0, "benchmark_fallbacks": 0})


def test_the_estimate_scales_the_measured_rate_per_worker():
    est = rank_selfplay.estimate(battles=10, wall_s=1800, workers=1, decisions=400, searched=300, shard_bytes=10_000_000,
                                 hours=(1, 8), worker_counts=(1, 4))
    assert est["battles_per_hour_per_worker"] == 20.0
    by = {(r["workers"], r["hours"]): r for r in est["table"]}
    assert by[1, 1]["battles"] == 20 and by[1, 1]["measured"] and not by[4, 8]["measured"]
    assert by[4, 8]["battles"] == 640 and by[4, 8]["searched_decisions"] == 640 * 30
    assert by[1, 8]["disk_mb"] == 160.0


def write_shard(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def fixture_rows(n=None):
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    return rows[:n] if n else rows


def with_search(row, fallbacks=None, engine="showdown", own=True, flat=False):
    """A fixture line made to look like a traced Arceus decision: a search over its legal actions."""
    legal = row["legal"]
    values = [0.0] * len(legal) if flat else [float(3 * i % 7) - 2.0 for i in range(len(legal))]
    out = dict(row, own=own, fallbacks=fallbacks or {"challenger": {}, "benchmark": {}})
    out["search"] = {"kind": "minimax", "engine": engine, "candidates": legal, "values": values,
                     "deep_values": [None] * len(legal), "replies": [["move", "tackle", False]],
                     "pair_values": [[v] for v in values], "best": legal[int(np.argmax(values))]}
    return out


def test_the_generator_writes_tags_counts_and_a_summary(tmp_path):
    rows = fixture_rows()
    battle_ids = sorted({r["battle_id"] for r in rows})

    def fake_tournament(**kw):
        assert kw["challenger"] == rank_selfplay.TRACED and kw["benchmark"] == rank_selfplay.TRACED
        assert kw["timeout_seconds"] == 10.0 and kw["log_sides"] == ("challenger", "benchmark")
        lines = [with_search(r) if r["side"] == "challenger" else r for r in rows]
        write_shard(Path(kw["decision_log"]) / f"{kw['run_id']}-1.jsonl.gz", lines)
        recs = [record(battle_ids[0]), record(battle_ids[1], c={"too_slow": 1})] + [record(b) for b in battle_ids[2:]]
        Path(kw["results_jsonl"]).write_text("".join(json.dumps(r) + "\n" for r in recs))
        return SimpleNamespace(stalled_battles=0, challenger_timeouts=0, benchmark_timeouts=0, challenger_forfeits=0,
                               benchmark_forfeits=0, challenger_errors=0, benchmark_errors=0, challenger_wins=2,
                               draws=0, avg_turns=20.0)

    summary = rank_selfplay.run(battles=len(battle_ids), workers=1, seed=5, out=tmp_path, tournament=fake_tournament,
                                argv=["--battles", "3"])
    run_id = summary["run"]
    battles = [json.loads(l) for l in (tmp_path / f"{run_id}.battles.jsonl").read_text().splitlines()]
    assert [b["tag"] for b in battles] == ["clean", "fallback"] + ["clean"] * (len(battle_ids) - 2)
    assert battles[1]["fallback_reasons"]["challenger"] == {"too_slow": 1}
    assert summary["decisions"] == len(rows)
    assert summary["searched_decisions"] == sum(r["side"] == "challenger" for r in rows)
    assert summary["fallback_reasons"]["challenger"] == {"too_slow": 1} and summary["tags"]["fallback"] == 1
    assert summary["battles_played"] == len(battle_ids) and summary["estimate"]["measured_workers"] == 1
    assert json.loads((tmp_path / f"{run_id}.summary.json").read_text())["run"] == run_id
    assert "battles/hour" in rank_selfplay.markdown(summary)


# --- The dataset -------------------------------------------------------------------------------------------------


def test_drop_reasons():
    base = with_search(fixture_rows(1)[0])
    assert drop_reason(base) is None
    assert drop_reason({k: v for k, v in base.items() if k != "search"}) == "no_search"
    assert drop_reason(dict(base, own=False)) == "not_own"
    assert drop_reason(with_search(base, engine="fast")) == "fast_engine"
    side, other = base["side"], ("benchmark" if base["side"] == "challenger" else "challenger")
    assert drop_reason(dict(base, fallbacks={side: {"too_slow": 1}, other: {}})) == "seat_fallback"
    theirs = dict(base, fallbacks={side: {}, other: {"too_slow": 1}})
    assert drop_reason(theirs) is None and drop_reason(theirs, clean_battles=True) == "other_seat_fallback"
    assert drop_reason({k: v for k, v in base.items() if k != "fallbacks"}) == "seat_fallback"


def test_slot_values_put_each_candidate_in_its_slot():
    row = next(r for r in fixture_rows() if len(r["legal"]) >= 3)
    state = state_from_dict(row["state"])
    space = slots(state)
    search_rec = with_search(row)["search"]
    values, deep, mean_reply, best, unmapped = slot_values(search_rec, space.slot_of, space.mask)
    assert unmapped == 0 and int((~np.isnan(values)).sum()) == len(row["legal"])
    for cand, v in zip(search_rec["candidates"], search_rec["values"]):
        from arena.decision_log import action_from_json
        assert values[space.slot_of(action_from_json(cand))] == v
    assert np.isnan(deep).all() and np.allclose(mean_reply[~np.isnan(values)], values[~np.isnan(values)])
    assert values[best] == np.nanmax(values)


def test_the_dataset_keeps_ranked_decisions_and_splits_by_battle(tmp_path):
    rows = fixture_rows()
    lines = []
    for i, r in enumerate(rows):
        if r["side"] == "benchmark":
            lines.append(r)  # Alakazam: no search
        elif i % 5 == 1:
            lines.append(with_search(r, flat=True))
        else:
            lines.append(with_search(r))
    write_shard(tmp_path / "logs" / "run1" / "run1-1.jsonl.gz", [dict(l, run="run1") for l in lines])
    audit = build(tmp_path / "logs", tmp_path / "ds.npz", tmp_path / "out", workers=1)
    ds = RankDataset.load(tmp_path / "ds.npz")
    assert audit["lines"] == len(rows) and audit["kept"] == len(ds) > 0
    assert audit["dropped"]["no_search"] == sum(r["side"] == "benchmark" for r in rows)
    assert audit["dropped"]["flat_values"] + audit["dropped"]["too_few_slots"] + len(ds) + \
        audit["dropped"]["no_search"] == len(rows)
    assert ds.x.shape == (len(ds), INPUT_DIM) and ds.values.shape == ds.deep.shape == (len(ds), N_SLOTS)
    assert (ds.mask.sum(axis=1) >= 2).all() and (ds.values[np.arange(len(ds)), ds.best] == np.nanmax(ds.values, 1)).all()
    assert ((ds.chosen >= -1) & (ds.chosen < N_SLOTS)).all()
    assert list(ds.battle_heldout) == [is_heldout(k) for k in ds.battle_keys]
    assert json.loads((tmp_path / "out" / "audit.json").read_text())["kept"] == len(ds)


def test_a_few_training_steps_run_and_write_a_report(tmp_path):
    rows = [with_search(r) for r in fixture_rows() if r["side"] == "challenger"]
    write_shard(tmp_path / "logs" / "run1" / "run1-1.jsonl.gz", [dict(l, run="run1") for l in rows])
    build(tmp_path / "logs", tmp_path / "ds.npz", workers=1)
    for loss in ("listwise", "pairwise"):
        opts = TrainOptions(loss=loss, hidden=(32,), max_steps=6, eval_every=3, batch_size=16, seed=1)
        report = train_run(tmp_path / "ds.npz", tmp_path / loss, opts, log=lambda s: None)
        assert report["rows"]["fit"] > 0 and len(report["history"]) == 2
        assert (tmp_path / loss / "rank_net.pt").exists() and (tmp_path / loss / "report.json").exists()
