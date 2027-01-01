"""PPO self-play for the tiny policy (#178): GAE, the update, the rollout agent and the population."""

import math
import random
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")

from agents.tinypolicy import encoder as enc  # noqa: E402
from agents.tinypolicy.model import ModelConfig, TinyPolicyNet, save_checkpoint  # noqa: E402
from agents.tinypolicy.ppo import (  # noqa: E402
    OUTCOME_REWARD, SIGNED_OUTCOME, Population, PolicyAgent, PPOConfig, Trajectory,
    battle_potential, build_batch, gae, gae_shaped, parse_bot_mix, ppo_update, resolve_device, step_rewards,
)
from agents.tinypolicy.vocab import Vocabs  # noqa: E402
from arena.decision_log import read_decisions, state_from_dict  # noqa: E402
from pkmn_engine.showdown_sim import available  # noqa: E402

FIXTURE = Path(__file__).with_name("fixtures") / "tinypolicy_decisions.jsonl.gz"
SMALL = dict(d_model=48, n_layers=2, n_heads=4, d_ff=96, d_embed=16)


@pytest.fixture(scope="module")
def vocabs():
    return Vocabs.load()


@pytest.fixture(scope="module")
def states():
    return [state_from_dict(r["state"]) for r in read_decisions([FIXTURE])]


def small_net(vocabs, seed=0):
    torch.manual_seed(seed)
    return TinyPolicyNet(ModelConfig.for_vocabs(vocabs, **SMALL)).eval()


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def test_gae_with_lambda_one_is_outcome_minus_value():
    values = [0.3, -0.2, 1.1]
    adv, target = gae(values, "win", 1.0)
    for a, v in zip(adv, values):
        assert a == pytest.approx(1.0 - sigmoid(v))
    assert target == pytest.approx([1.0, 1.0, 1.0])
    adv, target = gae(values, "loss", 1.0)
    assert target == pytest.approx([0.0, 0.0, 0.0])
    assert all(a < 0 for a in adv)


def test_gae_with_lambda_zero_is_the_one_step_td_error():
    values = [0.0, 2.0]
    adv, _ = gae(values, "draw", 0.0)
    assert adv[0] == pytest.approx(sigmoid(2.0) - 0.5)
    assert adv[1] == pytest.approx(OUTCOME_REWARD["draw"] - sigmoid(2.0))


def test_a_perfect_critic_has_no_advantage():
    adv, target = gae([0.0] * 3, "draw", 0.95)  # p = 0.5 everywhere, then a draw
    assert adv == pytest.approx([0.0, 0.0, 0.0]) and target == pytest.approx([0.5] * 3)


def test_agent_samples_legal_slots_and_records_log_probs(vocabs, states):
    net = small_net(vocabs)
    encoder = enc.Encoder(vocabs)
    agent = PolicyAgent(net, encoder, record=True, seed=1)
    agent.reset("b")
    for state in states[:40]:
        assert agent.choose_action(state) in state.get_legal_actions()
    steps = agent.drain()
    assert len(steps) == 40 and agent.steps == []
    for state, step in zip(states[:40], steps):
        x, _ = encoder.encode_with_slots(state)
        with torch.no_grad():
            logits, value = net(torch.from_numpy(x).unsqueeze(0))
        assert step.logp == pytest.approx(float(torch.log_softmax(logits[0], -1)[step.slot]), abs=1e-4)
        assert step.value == pytest.approx(float(value[0]), abs=1e-4)
        assert step.x.shape == x.shape and step.logp <= 0


def test_greedy_agent_plays_the_best_slot_and_records_nothing(vocabs, states):
    net = small_net(vocabs)
    encoder = enc.Encoder(vocabs)
    agent = PolicyAgent(net, encoder, sample=False)
    for state in states[:20]:
        x, space = encoder.encode_with_slots(state)
        with torch.no_grad():
            best = int(net(torch.from_numpy(x).unsqueeze(0))[0].argmax())
        assert agent.choose_action(state) == space.actions[best]
    assert agent.steps == []


def make_trajectories(vocabs, states, outcome, n=3):
    agent = PolicyAgent(small_net(vocabs), enc.Encoder(vocabs), record=True, seed=2)
    out = []
    for i in range(n):
        agent.reset(str(i))
        for state in states[i * 10:(i + 1) * 10]:
            agent.choose_action(state)
        out.append(Trajectory("v0-heuristic", outcome, 10, agent.drain()))
    return out


def test_build_batch_shapes_and_normalised_advantages(vocabs, states):
    batch = build_batch(make_trajectories(vocabs, states, "win"), 0.95)
    assert batch.x.shape[0] == 30 and batch.slot.shape == batch.adv.shape == (30,)
    assert abs(float(batch.adv.mean())) < 1e-5 and float(batch.adv.std()) == pytest.approx(1.0, abs=1e-3)
    assert float(batch.target.min()) >= 0 and float(batch.target.max()) <= 1
    assert build_batch([], 0.95) is None


def test_update_is_a_no_op_at_zero_learning_rate_and_ratio_is_one(vocabs, states):
    net, ref = small_net(vocabs), small_net(vocabs)
    batch = build_batch(make_trajectories(vocabs, states, "win"), 0.95)
    before = [p.clone() for p in net.parameters()]
    opt = torch.optim.AdamW(net.parameters(), lr=0.0)
    diag = ppo_update(net, ref, opt, batch, PPOConfig(lr=0.0), torch.device("cpu"))
    assert all(torch.equal(a, b) for a, b in zip(before, net.parameters()))
    assert diag["approx_kl"] == pytest.approx(0.0, abs=1e-5)  # new log-probs equal the recorded ones
    assert diag["clipfrac"] == 0.0 and diag["kl_ref"] == pytest.approx(0.0, abs=1e-5)


def test_update_raises_the_probability_of_advantaged_actions(vocabs, states):
    net, ref = small_net(vocabs), small_net(vocabs)
    batch = build_batch(make_trajectories(vocabs, states, "win", n=3), 0.95)
    batch.adv = torch.ones_like(batch.adv)  # every sampled action was better than expected
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3)
    cfg = PPOConfig(lr=1e-3, kl_coef=0.0, entropy_coef=0.0, target_kl=1.0, epochs=2, minibatch=32)

    def logp():
        with torch.no_grad():
            return torch.log_softmax(net(batch.x)[0], -1).gather(1, batch.slot[:, None]).squeeze(1)

    start = logp()
    ppo_update(net, ref, opt, batch, cfg, torch.device("cpu"))
    assert float((logp() - start).mean()) > 0


def test_kl_penalty_pulls_toward_the_reference(vocabs, states):
    batch = build_batch(make_trajectories(vocabs, states, "loss"), 0.95)
    batch.adv = torch.zeros_like(batch.adv)  # no policy gradient: only the penalty moves the net

    def kl_after(coef):
        net, ref = small_net(vocabs, 0), small_net(vocabs, 1)  # different weights: a nonzero starting KL
        opt = torch.optim.AdamW(net.parameters(), lr=1e-3)
        cfg = PPOConfig(lr=1e-3, kl_coef=coef, entropy_coef=0.0, value_coef=0.0, target_kl=10.0, epochs=3,
                        minibatch=32)
        return ppo_update(net, ref, opt, batch, cfg, torch.device("cpu"))["kl_ref"]

    assert kl_after(5.0) < kl_after(0.0)


def test_population_shares_and_bots_only_fallback():
    pop = Population(bots={"v1-search": 0.3, "v0-heuristic": 0.2})
    rng = random.Random(0)
    assert {pop.sample(rng) for _ in range(50)} <= {"v1-search", "v0-heuristic"}
    pop.checkpoints = [Path("a.pt"), Path("b.pt")]
    draws = [pop.sample(rng) for _ in range(4000)]
    assert sum(d == "v1-search" for d in draws) / 4000 == pytest.approx(0.3, abs=0.03)
    assert sum(d.startswith("ckpt:") for d in draws) / 4000 == pytest.approx(0.5, abs=0.03)
    assert {d for d in draws if d.startswith("ckpt:")} == {"ckpt:a.pt", "ckpt:b.pt"}


@pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")
def test_a_rollout_against_a_bot_returns_a_trajectory(tmp_path, vocabs):
    from agents.tinypolicy import ppo

    save_checkpoint(tmp_path / "c.pt", small_net(vocabs), vocabs)
    ppo._init_worker(1, 120.0)
    try:
        tr = ppo._rollout(ppo.Task(0, 5, "random", str(tmp_path / "c.pt"), 0))
        assert tr is not None and tr.outcome in OUTCOME_REWARD and len(tr.steps) > 3
        assert all(s.logp <= 0 for s in tr.steps)
        tr2 = ppo._rollout(ppo.Task(1, 5, f"ckpt:{tmp_path / 'c.pt'}", str(tmp_path / "c.pt"), 0))
        assert tr2 is not None and tr2.steps
    finally:
        ppo._worker["host"].close()
        ppo._worker.clear()


def test_update_ignores_dropout_so_the_ratio_starts_at_one(vocabs, states):
    torch.manual_seed(0)
    net = TinyPolicyNet(ModelConfig.for_vocabs(vocabs, dropout=0.3, **SMALL)).eval()  # as the BC checkpoint was built
    agent = PolicyAgent(net, enc.Encoder(vocabs), record=True, seed=3)
    for state in states[:30]:
        agent.choose_action(state)
    batch = build_batch([Trajectory("v0-heuristic", "win", 30, agent.drain())], 0.95)
    net.train()  # even if the caller left it in train mode
    diag = ppo_update(net, net, torch.optim.AdamW(net.parameters(), lr=0.0), batch, PPOConfig(lr=0.0),
                      torch.device("cpu"))
    assert diag["approx_kl"] == pytest.approx(0.0, abs=1e-5)


def test_pbrs_step_rewards_telescope_exactly():
    potentials = [0.0, 0.12, -0.05, 0.35, 0.62]
    gamma = 0.99
    coef = 1.0
    for outcome, r_term in SIGNED_OUTCOME.items():
        rewards = step_rewards(potentials, outcome, gamma=gamma, reward_mode="shaped", shaping_coef=coef)
        discounted = sum((gamma ** t) * r for t, r in enumerate(rewards))
        expected = (gamma ** (len(potentials) - 1)) * r_term - coef * potentials[0]
        assert discounted == pytest.approx(expected, abs=1e-9)
    # Non-zero initial potential still telescopes identically to gamma^(T-1)*R - c*Phi_0
    potentials_nz = [0.25, -0.1, 0.4]
    rewards_nz = step_rewards(potentials_nz, "loss", gamma=0.95, reward_mode="shaped", shaping_coef=0.5)
    discounted_nz = sum((0.95 ** t) * r for t, r in enumerate(rewards_nz))
    assert discounted_nz == pytest.approx((0.95 ** 2) * (-1.0) - 0.5 * 0.25, abs=1e-9)


def test_gae_shaped_matches_mc_and_one_step_td():
    values = [0.1, -0.2, 0.4]
    potentials = [0.0, 0.2, 0.5]
    gamma = 0.99
    # Sparse mode with lam=1 -> exact discounted return - V(s_t)
    adv_s, tgt_s = gae_shaped(values, potentials, "win", gamma=gamma, lam=1.0, reward_mode="sparse")
    assert tgt_s == pytest.approx([gamma ** 2, gamma, 1.0], abs=1e-9)
    assert adv_s == pytest.approx([t - v for t, v in zip(tgt_s, values)], abs=1e-9)
    # Shaped mode with lam=0 -> exact 1-step TD error
    rewards = step_rewards(potentials, "win", gamma=gamma, reward_mode="shaped", shaping_coef=1.0)
    adv_0, _ = gae_shaped(values, potentials, "win", gamma=gamma, lam=0.0, reward_mode="shaped")
    assert adv_0[0] == pytest.approx(rewards[0] + gamma * values[1] - values[0], abs=1e-9)
    assert adv_0[1] == pytest.approx(rewards[1] + gamma * values[2] - values[1], abs=1e-9)
    assert adv_0[2] == pytest.approx(rewards[2] - values[2], abs=1e-9)


def test_battle_potential_bounds_and_sign(states):
    for s in states[:50]:
        p = battle_potential(s)
        assert -1.0 <= p <= 1.0
    # First turn of a battle starts near symmetric full HP
    assert abs(battle_potential(states[0])) < 0.25


def test_separate_critic_isolates_policy_and_critic_updates(vocabs, states):
    actor = small_net(vocabs, seed=10)
    critic = small_net(vocabs, seed=20)
    encoder = enc.Encoder(vocabs)
    agent = PolicyAgent(actor, encoder, critic=critic, record=True, seed=4)
    agent.reset("sep")
    for state in states[:30]:
        agent.choose_action(state)
    steps = agent.drain()
    # Recorded value must match critic, not actor
    x0, _ = encoder.encode_with_slots(states[0])
    with torch.no_grad():
        _, c_val = critic(torch.from_numpy(x0).unsqueeze(0))
    assert steps[0].value == pytest.approx(float(c_val[0]), abs=1e-4)

    batch = build_batch([Trajectory("v0-heuristic", "win", 30, steps)], 0.95, gamma=0.99, reward_mode="shaped")
    assert batch is not None and batch.old_value is not None

    actor_before = [p.clone() for p in actor.parameters()]
    critic_before = [p.clone() for p in critic.parameters()]
    opt = torch.optim.AdamW(actor.parameters(), lr=1e-3)
    copt = torch.optim.AdamW(critic.parameters(), lr=1e-3)
    # Warmup step: only critic should move, actor must stay bit-for-bit identical
    warm_cfg = PPOConfig(lr=1e-3, policy_coef=0.0, entropy_coef=0.0, kl_coef=0.0, reward_mode="shaped",
                         separate_critic=True, epochs=2, minibatch=16)
    diag = ppo_update(actor, None, opt, batch, warm_cfg, torch.device("cpu"), critic=critic, critic_opt=copt)
    assert all(torch.equal(a, b) for a, b in zip(actor_before, actor.parameters()))
    assert any(not torch.equal(a, b) for a, b in zip(critic_before, critic.parameters()))
    assert math.isfinite(diag["value"]) and math.isfinite(diag["explained_var"])

    # Full update on auto device (MPS on Apple Silicon, else CPU)
    device = resolve_device("auto")
    actor.to(device)
    critic.to(device)
    opt = torch.optim.AdamW(actor.parameters(), lr=1e-3)
    copt = torch.optim.AdamW(critic.parameters(), lr=1e-3)
    full_cfg = PPOConfig(lr=1e-3, policy_coef=1.0, entropy_coef=0.01, kl_coef=0.0, reward_mode="shaped",
                         separate_critic=True, target_kl=1.0, epochs=2, minibatch=16)
    diag2 = ppo_update(actor, None, opt, batch, full_cfg, device, critic=critic, critic_opt=copt)
    assert all(math.isfinite(v) for v in diag2.values())


def test_parse_bot_mix():
    assert parse_bot_mix("random:0.15, max-power:0.25, v0-heuristic:0.30") == {
        "random": 0.15, "max-power": 0.25, "v0-heuristic": 0.30,
    }
    with pytest.raises(ValueError):
        parse_bot_mix("random:0.7,max-power:0.5")


def test_reset_critic_head_keeps_trunk_and_resets_value_head(tmp_path, vocabs):
    import argparse
    from agents.tinypolicy import ppo

    init_ckpt = tmp_path / "bc.pt"
    base = small_net(vocabs, seed=7)
    save_checkpoint(init_ckpt, base, vocabs)
    args = argparse.Namespace(
        from_scratch=False, init=init_ckpt, kl_coef=0.02, separate_critic=True,
        reset_critic_head=True, seed=123,
    )
    net, ref, critic, _ = ppo._init_models(args)
    assert ref is not None and critic is not None
    # Trunk weights match BC init; value_head weights were freshly reset
    assert torch.equal(critic.mon_in.weight, net.mon_in.weight)
    assert not torch.equal(critic.value_head[0].weight, net.value_head[0].weight)


