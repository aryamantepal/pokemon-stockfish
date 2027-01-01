"""PPO self-play for the tiny policy (#178, part of #171): fine-tune a behaviour-cloned checkpoint with online RL.

Each iteration plays a batch of battles on the local runner (``arena/local.py``): the policy samples its own actions
against an opponent drawn from a population (fixed bots, the BC start point and frozen snapshots of the policy),
the rollout agent records (encoded state, slot, log-prob, value) at decision time, and the battle's outcome is the
only reward. Then PPO updates the network: clipped objective, GAE, and the value head as the critic, with a KL
penalty toward the frozen start policy and a small entropy bonus.

The value head is the logit of the probability of winning (it was trained that way, see ``model.py``), so the critic
works on that probability scale: ``V = sigmoid(value)``, the terminal reward is 1 for a win, 0 for a loss and 0.5 for
a draw, there is no discounting, and the critic's target is the GAE return clipped to [0, 1], fitted with binary
cross-entropy as in behaviour cloning.

    python -m agents.tinypolicy.ppo --init checkpoints/tinypolicy-reg-d03-wd03/best.pt \\
        --out checkpoints/tinypolicy-ppo --iterations 20 --battles 64 --workers 2

    python -m agents.tinypolicy.ppo --init ... --out ... --bench 8   # battles a minute against each opponent, no update

The rollout agent runs in the worker process that plays the battle, so log-probs and values come out of the very
forward pass that chose the action, with no second pass. Opponents that are checkpoints sample from their policy
too. The saved checkpoints load in ``agents/tinypolicy/agent.py`` (``TINYPOLICY_CHECKPOINT``), which plays the
highest-scoring slot rather than sampling.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import math
import os
import random
import time
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import numpy.typing as npt
import torch
import torch.nn.functional as F
from torch import Tensor

from agents.tinypolicy.encoder import Encoder
from agents.tinypolicy.model import ModelConfig, TinyPolicyNet, load_checkpoint, save_checkpoint
from agents.tinypolicy.vocab import Vocabs
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float32]
OUTCOME_REWARD = {"win": 1.0, "draw": 0.5, "loss": 0.0}
SIGNED_OUTCOME = {"win": 1.0, "draw": 0.0, "loss": -1.0}
MAJOR_STATUSES = {"brn", "par", "slp", "frz", "psn", "tox"}
REWARD_MODES = ("outcome-bce", "sparse", "shaped")

# The fixed bots (keywords ``arena.runner.load_agent_from_path`` takes) and the share of battles each plays;
# what is left over goes to the population of checkpoints.
DEFAULT_BOT_MIX: Dict[str, float] = {"v1-search": 0.30, "v0-heuristic": 0.15, "max-power": 0.10}


def battle_potential(state: BattleState) -> float:
    """Visible-state potential in [-1, 1] for potential-based reward shaping (Ng, Harada & Russell 1999).

    Uses only information visible to the agent in ``BattleState`` (unseen opponent Pokémon are assumed alive at
    full HP with no status), normalized by team size:
        0.60 * (own_hp - opp_hp) / N + 0.30 * (own_alive - opp_alive) / N + 0.05 * (opp_status - own_status) / N
    With terminal potential defined as 0.0, the discounted sum of shaping rewards telescopes to -Phi(s_0) = 0 at
    battle start, preserving optimal policy invariance while supplying per-turn credit assignment.
    """
    own_team = state.team
    opp_seen = state.opponent_revealed_team
    own_total = len(own_team)
    opp_total = (
        state.opponent_team_size
        if state.opponent_team_size is not None
        else max(own_total, len(opp_seen))
    )
    denom = float(max(1, own_total, opp_total))
    opp_unseen = max(0, opp_total - len(opp_seen))

    own_hp = sum(m.hp_fraction for m in own_team)
    own_alive = sum(0 if m.is_fainted else 1 for m in own_team)
    own_status = sum(1 for m in own_team if not m.is_fainted and m.status in MAJOR_STATUSES)

    opp_hp = sum(m.hp_fraction for m in opp_seen) + float(opp_unseen)
    opp_alive = sum(0 if m.is_fainted else 1 for m in opp_seen) + opp_unseen
    opp_status = sum(1 for m in opp_seen if not m.is_fainted and m.status in MAJOR_STATUSES)

    return (
        0.60 * (own_hp - opp_hp) / denom
        + 0.30 * (own_alive - opp_alive) / denom
        + 0.05 * (opp_status - own_status) / denom
    )


def resolve_device(name: str) -> torch.device:
    if name == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    return torch.device(name)


def parse_bot_mix(spec: str) -> Dict[str, float]:
    """Parses ``random:0.15,max-power:0.25,v0-heuristic:0.30`` into a bot-share mapping."""
    out: Dict[str, float] = {}
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            raise ValueError(f"bot-mix entry {item!r} must be NAME:SHARE")
        name, raw = item.split(":", 1)
        share = float(raw)
        if share < 0:
            raise ValueError(f"bot-mix share for {name!r} must be non-negative")
        out[name.strip()] = share
    if sum(out.values()) > 1.0 + 1e-6:
        raise ValueError(f"bot-mix shares sum to {sum(out.values()):.3f} > 1.0")
    return out


# --- rollouts ---------------------------------------------------------------------------------------------


@dataclass
class Step:
    """One decision of the policy being trained."""

    x: FloatArray  # the encoded state
    slot: int  # the slot played
    logp: float  # its log-probability under the policy that played it
    value: float  # the critic's output at that state (win logit in outcome-bce; scalar value in sparse/shaped)
    potential: float = 0.0  # visible battle potential Phi(s_t) for potential-based reward shaping


class PolicyAgent(BaseAgent):
    """The tiny policy as a self-play agent: samples a legal slot from its softmax (or plays the best one when
    ``sample`` is false) and, with ``record`` on, keeps each decision's ``Step`` for the current battle."""

    def __init__(self, net: TinyPolicyNet, encoder: Encoder, *, critic: Optional[TinyPolicyNet] = None,
                 name: str = "PPOPolicy", sample: bool = True, record: bool = False, seed: Optional[int] = None):
        super().__init__(name=name)
        self.net = net.eval()
        self.critic = critic.eval() if critic is not None else None
        self.encoder = encoder
        self.sample = sample
        self.record = record
        self.rng = np.random.default_rng(seed)
        self.steps: List[Step] = []

    @classmethod
    def from_checkpoint(cls, path: Path, *, critic_path: Optional[Path] = None, **kwargs: Any) -> "PolicyAgent":
        net, vocabs, _ = load_checkpoint(path)
        critic = load_checkpoint(critic_path)[0] if critic_path is not None else None
        return cls(net, Encoder(vocabs), critic=critic, **kwargs)

    def load_weights(self, path: Path, *, critic_path: Optional[Path] = None) -> None:
        net, _, _ = load_checkpoint(path)
        self.net.load_state_dict(net.state_dict())
        self.net.eval()
        if critic_path is not None:
            cnet, _, _ = load_checkpoint(critic_path)
            if self.critic is None:
                self.critic = cnet.eval()
            else:
                self.critic.load_state_dict(cnet.state_dict())
                self.critic.eval()

    def reset(self, battle_id: str) -> None:
        self.steps = []

    def drain(self) -> List[Step]:
        steps, self.steps = self.steps, []
        return steps

    def choose_action(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if not legal:
            return Action.create_move("struggle")
        x, space = self.encoder.encode_with_slots(state)
        inp = torch.from_numpy(x).unsqueeze(0)
        with torch.inference_mode():
            logits, value = self.net(inp)
            if self.critic is not None and self.record:
                _, value = self.critic(inp)
            logp = torch.log_softmax(logits[0].double(), dim=-1).numpy()
        usable = [k for k in range(len(space.actions)) if space.mask[k] and space.actions[k] is not None]
        if not usable:
            return random.choice(legal)  # cannot happen in a Showdown position
        if self.sample:
            p = np.exp(logp[usable])
            slot = usable[int(self.rng.choice(len(usable), p=p / p.sum()))]
        else:
            slot = max(usable, key=lambda k: logp[k])
        action = space.actions[slot]
        assert action is not None
        if self.record:
            self.steps.append(Step(
                x=np.array(x, dtype=np.float32),
                slot=slot,
                logp=float(logp[slot]),
                value=float(value[0]),
                potential=battle_potential(state),
            ))
        return action


@dataclass
class Trajectory:
    """A finished battle of the policy being trained."""

    opponent: str
    outcome: str
    turns: int
    steps: List[Step]
    index: int = 0
    seconds: float = 0.0


@dataclass
class Task:
    index: int
    seed: int
    opponent: str  # a bot keyword, or "ckpt:<path>"
    weights: str  # the current policy's checkpoint
    version: int  # changes when ``weights`` does
    critic_weights: Optional[str] = None  # optional separate critic checkpoint


_worker: Dict[str, Any] = {}


def _init_worker(torch_threads: int, battle_timeout: float) -> None:
    from arena.local import BattleHost

    os.environ.setdefault("LANGFUSE_HOST", "")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    torch.set_num_threads(torch_threads)
    _worker.update(host=BattleHost(), pool=ThreadPoolExecutor(max_workers=2), opponents={}, policy=None, version=-1,
                   battle_timeout=battle_timeout)


def _wrapped(agent: BaseAgent, seed: int) -> Any:
    from arena.runner import TimedAgentWrapper

    return TimedAgentWrapper(agent, 0.500, reset_timeout_seconds=10.0, seed=seed)


def _opponent(spec: str) -> Any:
    cache: Dict[str, Any] = _worker["opponents"]
    if spec not in cache:
        if spec.startswith("ckpt:"):
            agent: BaseAgent = PolicyAgent.from_checkpoint(Path(spec[5:]), name=f"Pop-{Path(spec[5:]).stem}")
        else:
            from arena.runner import load_agent_from_path

            agent = load_agent_from_path(spec)
        if len(cache) >= 12:  # keep a few checkpoints in memory, not the whole population
            cache.pop(next(k for k in cache if k.startswith("ckpt:")), None)
        cache[spec] = _wrapped(agent, 1)
    return cache[spec]


def _rollout(task: Task) -> Optional[Trajectory]:
    from arena.local import play_battle

    w = _worker
    critic_path = Path(task.critic_weights) if task.critic_weights else None
    if w["policy"] is None:
        w["policy"] = _wrapped(
            PolicyAgent.from_checkpoint(Path(task.weights), critic_path=critic_path, record=True, seed=task.seed), 0
        )
        w["version"] = task.version
    elif w["version"] != task.version:
        w["policy"].agent.load_weights(Path(task.weights), critic_path=critic_path)
        w["version"] = task.version
    policy: Any = w["policy"]
    started = time.perf_counter()
    try:
        result = play_battle(
            w["host"], policy, _opponent(task.opponent), index=task.index, seed=task.seed,
            battle_timeout_seconds=w["battle_timeout"], pool=w["pool"],
        )
    except Exception:
        logger.exception("battle %d failed in the runner and was dropped", task.index + 1)
        policy.pop_battle_clock(f"battle-gen9randombattle-{task.index + 1}")
        w["host"].restart()
        policy.agent.drain()
        return None
    steps = policy.agent.drain()
    if result.stalled:
        return None
    return Trajectory(task.opponent, result.record["outcome"], result.record["turns"], steps, task.index,
                      time.perf_counter() - started)


# --- the PPO update ---------------------------------------------------------------------------------------


@dataclass
class PPOConfig:
    lr: float = 1e-4
    clip: float = 0.2
    epochs: int = 4
    minibatch: int = 256
    gamma: float = 0.99
    gae_lambda: float = 0.95
    value_coef: float = 0.5
    policy_coef: float = 1.0  # 0 fits only the critic (and keeps the KL penalty): a warm-up for a mismatched value head
    entropy_coef: float = 0.003
    kl_coef: float = 0.05  # toward the frozen start policy
    max_grad_norm: float = 0.5
    target_kl: float = 0.03  # stop an update's epochs early once the policy has moved this far (mean approx KL)
    reward_mode: str = "outcome-bce"  # "outcome-bce" (legacy), "sparse" (+1/0/-1 MSE), or "shaped" (PBRS + MSE)
    shaping_coef: float = 1.0
    separate_critic: bool = False
    critic_lr: Optional[float] = None


@dataclass
class Batch:
    x: Tensor
    slot: Tensor
    logp: Tensor
    adv: Tensor
    target: Tensor  # critic target (probability in [0, 1] for outcome-bce; discounted return for sparse/shaped)
    old_value: Optional[Tensor] = None


def gae(values: Sequence[float], outcome: str, lam: float) -> Tuple[List[float], List[float]]:
    """(advantages, critic targets) for one battle. ``values`` are the value head's logits, in decision order.

    With a probability scale and no discounting, the reward is the outcome at the end only, so each step's TD error
    is the change in the win probability to the next step (the outcome after the last one) and the advantage is the
    lambda-discounted sum of those. The target is advantage plus the step's own value, clipped to [0, 1]."""
    v = [1.0 / (1.0 + math.exp(-x)) for x in values]
    nxt = [*v[1:], OUTCOME_REWARD[outcome]]
    deltas = [n - c for n, c in zip(nxt, v)]
    adv = [0.0] * len(v)
    run = 0.0
    for t in range(len(v) - 1, -1, -1):
        run = deltas[t] + lam * run
        adv[t] = run
    return adv, [min(1.0, max(0.0, a + c)) for a, c in zip(adv, v)]


def step_rewards(potentials: Sequence[float], outcome: str, *, gamma: float = 0.99, reward_mode: str = "shaped",
                 shaping_coef: float = 1.0) -> List[float]:
    """Per-decision rewards for one battle in ``sparse`` or ``shaped`` mode.

    In ``shaped`` mode, potential-based shaping uses ``F(s_t, s_{t+1}) = gamma * Phi(s_{t+1}) - Phi(s_t)`` with
    terminal potential ``Phi(s_T) = 0``, so the discounted sum of rewards equals ``gamma^(T-1) * R_outcome - c * Phi(s_0)``.
    """
    n = len(potentials)
    if n == 0:
        return []
    terminal = SIGNED_OUTCOME[outcome]
    if reward_mode == "sparse":
        out = [0.0] * n
        out[-1] = terminal
        return out
    if reward_mode == "shaped":
        out = []
        for t in range(n - 1):
            out.append(shaping_coef * (gamma * potentials[t + 1] - potentials[t]))
        out.append(terminal + shaping_coef * (0.0 - potentials[-1]))
        return out
    raise ValueError(f"unsupported reward_mode for step_rewards: {reward_mode!r}")


def gae_shaped(values: Sequence[float], potentials: Sequence[float], outcome: str, *, gamma: float = 0.99,
               lam: float = 0.95, reward_mode: str = "shaped",
               shaping_coef: float = 1.0) -> Tuple[List[float], List[float]]:
    """Standard GAE(gamma, lambda) on scalar critic values for ``sparse`` or ``shaped`` rewards."""
    rewards = step_rewards(potentials, outcome, gamma=gamma, reward_mode=reward_mode, shaping_coef=shaping_coef)
    n = len(values)
    adv = [0.0] * n
    run = 0.0
    for t in range(n - 1, -1, -1):
        next_v = values[t + 1] if t + 1 < n else 0.0
        delta = rewards[t] + gamma * next_v - values[t]
        run = delta + gamma * lam * run
        adv[t] = run
    return adv, [a + v for a, v in zip(adv, values)]


def build_batch(trajectories: Sequence[Trajectory], lam: float, *, gamma: float = 0.99,
                reward_mode: str = "outcome-bce", shaping_coef: float = 1.0) -> Optional[Batch]:
    xs: List[FloatArray] = []
    slots: List[int] = []
    logps: List[float] = []
    advs: List[float] = []
    targets: List[float] = []
    old_values: List[float] = []
    for tr in trajectories:
        if not tr.steps:
            continue
        vals = [s.value for s in tr.steps]
        if reward_mode == "outcome-bce":
            adv, target = gae(vals, tr.outcome, lam)
            old_v = [1.0 / (1.0 + math.exp(-v)) for v in vals]
        elif reward_mode in ("sparse", "shaped"):
            pots = [s.potential for s in tr.steps]
            adv, target = gae_shaped(vals, pots, tr.outcome, gamma=gamma, lam=lam,
                                     reward_mode=reward_mode, shaping_coef=shaping_coef)
            old_v = vals
        else:
            raise ValueError(f"unknown reward_mode: {reward_mode!r}")
        xs.extend(s.x for s in tr.steps)
        slots.extend(s.slot for s in tr.steps)
        logps.extend(s.logp for s in tr.steps)
        advs.extend(adv)
        targets.extend(target)
        old_values.extend(old_v)
    if not xs:
        return None
    a = torch.tensor(advs, dtype=torch.float32)
    if len(advs) > 1:
        a = (a - a.mean()) / (a.std() + 1e-8)
    return Batch(
        torch.from_numpy(np.stack(xs)),
        torch.tensor(slots, dtype=torch.long),
        torch.tensor(logps, dtype=torch.float32),
        a,
        torch.tensor(targets, dtype=torch.float32),
        torch.tensor(old_values, dtype=torch.float32),
    )


def _explained_variance(pred: Optional[Tensor], target: Tensor) -> float:
    if pred is None or target.numel() < 2:
        return 0.0
    var_y = float(target.var(unbiased=False))
    if var_y < 1e-8:
        return 0.0
    return float(1.0 - float((target - pred).var(unbiased=False)) / var_y)


def ppo_update(net: TinyPolicyNet, ref: Optional[TinyPolicyNet], opt: torch.optim.Optimizer, batch: Batch,
               cfg: PPOConfig, device: torch.device, seed: int = 0, *, critic: Optional[TinyPolicyNet] = None,
               critic_opt: Optional[torch.optim.Optimizer] = None) -> Dict[str, float]:
    """Several epochs of clipped-objective minibatch updates on one batch. Returns the mean of each diagnostic."""
    net.eval()  # no dropout: the log-probs must match the ones the rollout recorded (the BC checkpoint used 0.3)
    if critic is not None:
        critic.eval()
        if critic_opt is None:
            raise ValueError("separate critic requires critic_opt")
    n = batch.x.shape[0]
    x, slot, old_logp = batch.x.to(device), batch.slot.to(device), batch.logp.to(device)
    adv, target = batch.adv.to(device), batch.target.to(device)
    ev = _explained_variance(batch.old_value, batch.target)
    use_ref = ref is not None
    ref_logp_all: Optional[Tensor] = None
    if use_ref:
        assert ref is not None
        with torch.no_grad():
            ref_logp_all = torch.log_softmax(ref(x)[0], dim=-1)
    gen = torch.Generator().manual_seed(seed)
    totals: Dict[str, Tensor] = {
        k: torch.zeros((), device=device) for k in ("pg", "value", "entropy", "kl_ref", "approx_kl", "clipfrac")
    }
    count = 0
    stop = False
    update_policy = cfg.policy_coef > 0.0 or cfg.entropy_coef > 0.0 or cfg.kl_coef > 0.0
    for _ in range(cfg.epochs):
        order = torch.randperm(n, generator=gen).to(device)
        epoch_kl = torch.zeros((), device=device)
        epoch_steps = 0
        for start in range(0, n, cfg.minibatch):
            idx = order[start:start + cfg.minibatch]
            bx = x[idx]
            logits, shared_value = net(bx)
            logp_all = torch.log_softmax(logits, dim=-1)
            logp = logp_all.gather(1, slot[idx, None]).squeeze(1)
            log_ratio = logp - old_logp[idx]
            ratio = log_ratio.exp()
            pg = -torch.min(ratio * adv[idx], ratio.clamp(1 - cfg.clip, 1 + cfg.clip) * adv[idx]).mean()
            p = logp_all.exp()
            zeros = torch.zeros_like(p)
            entropy = -torch.where(p > 0, p * logp_all, zeros).sum(dim=-1).mean()
            if ref_logp_all is not None:
                kl_ref = torch.where(p > 0, p * (logp_all - ref_logp_all[idx]), zeros).sum(dim=-1).mean()
            else:
                kl_ref = torch.zeros((), device=device)

            if critic is not None:
                assert critic_opt is not None
                _, value = critic(bx)
                vloss = (
                    F.binary_cross_entropy_with_logits(value, target[idx])
                    if cfg.reward_mode == "outcome-bce"
                    else F.mse_loss(value, target[idx])
                )
                critic_opt.zero_grad(set_to_none=True)
                torch.autograd.backward(vloss)
                torch.nn.utils.clip_grad_norm_(critic.parameters(), cfg.max_grad_norm)
                critic_opt.step()
                if update_policy:
                    ploss = cfg.policy_coef * pg - cfg.entropy_coef * entropy + cfg.kl_coef * kl_ref
                    opt.zero_grad(set_to_none=True)
                    torch.autograd.backward(ploss)
                    torch.nn.utils.clip_grad_norm_(net.parameters(), cfg.max_grad_norm)
                    opt.step()
            else:
                vloss = (
                    F.binary_cross_entropy_with_logits(shared_value, target[idx])
                    if cfg.reward_mode == "outcome-bce"
                    else F.mse_loss(shared_value, target[idx])
                )
                loss = cfg.policy_coef * pg + cfg.value_coef * vloss - cfg.entropy_coef * entropy + cfg.kl_coef * kl_ref
                opt.zero_grad(set_to_none=True)
                torch.autograd.backward(loss)
                torch.nn.utils.clip_grad_norm_(net.parameters(), cfg.max_grad_norm)
                opt.step()

            with torch.no_grad():
                mb_kl = ((ratio - 1) - log_ratio).mean()
                totals["pg"] += pg.detach()
                totals["value"] += vloss.detach()
                totals["entropy"] += entropy.detach()
                totals["kl_ref"] += kl_ref.detach()
                totals["approx_kl"] += mb_kl
                totals["clipfrac"] += ((ratio - 1).abs() > cfg.clip).float().mean()
                epoch_kl += mb_kl
                epoch_steps += 1
                count += 1
        if update_policy and epoch_steps > 0 and float(epoch_kl / epoch_steps) > cfg.target_kl:
            stop = True
        if stop:
            break
    return (
        {k: float(v) / max(1, count) for k, v in totals.items()}
        | {"minibatches": float(count), "samples": float(n), "explained_var": ev}
    )


# --- the population and the loop ---------------------------------------------------------------------------


@dataclass
class Population:
    """The opponents: fixed bots with fixed shares, and the checkpoints that share the rest, equally."""

    bots: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_BOT_MIX))
    checkpoints: List[Path] = field(default_factory=list)

    def sample(self, rng: random.Random) -> str:
        total_bots = sum(self.bots.values())
        if not self.checkpoints:  # nothing else to play: only the bots
            names, weights = list(self.bots), list(self.bots.values())
            return rng.choices(names, weights)[0]
        r = rng.random()
        if r < total_bots:
            acc = 0.0
            for name, share in self.bots.items():
                acc += share
                if r < acc:
                    return name
        return "ckpt:" + str(rng.choice(self.checkpoints))


def save_policy(path: Path, net: TinyPolicyNet, vocabs: Any, **extra: Any) -> None:
    """Writes atomically, so a worker never reads half a file."""
    tmp = path.with_suffix(".tmp")
    save_checkpoint(tmp, net, vocabs, **extra)
    os.replace(tmp, path)


def summarize(trajectories: Sequence[Trajectory]) -> Dict[str, Any]:
    by: Dict[str, List[float]] = {}
    for tr in trajectories:
        label = "ckpt" if tr.opponent.startswith("ckpt:") else tr.opponent
        by.setdefault(label, []).append(OUTCOME_REWARD[tr.outcome])
    return {k: {"n": len(v), "score": sum(v) / len(v)} for k, v in sorted(by.items())}


def collect(executor: ProcessPoolExecutor, tasks: Sequence[Task]) -> List[Trajectory]:
    futures: List[Future[Optional[Trajectory]]] = [executor.submit(_rollout, t) for t in tasks]
    out = []
    for f in as_completed(futures):
        tr = f.result()
        if tr is not None:
            out.append(tr)
    return out


def make_executor(workers: int, torch_threads: int, battle_timeout: float) -> ProcessPoolExecutor:
    import multiprocessing

    return ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                               initializer=_init_worker, initargs=(torch_threads, battle_timeout))


def _init_models(args: argparse.Namespace) -> Tuple[TinyPolicyNet, Optional[TinyPolicyNet], Optional[TinyPolicyNet], Vocabs]:
    """Builds actor, optional frozen KL reference, and optional separate critic."""
    if args.from_scratch:
        vocabs = Vocabs.load()
        mcfg = ModelConfig.for_vocabs(
            vocabs, d_model=args.d_model, n_layers=args.layers, n_heads=args.heads,
            d_ff=args.d_ff, d_embed=args.d_embed, dropout=0.0,
        )
        torch.manual_seed(args.seed)
        net = TinyPolicyNet(mcfg).eval()
        ref: Optional[TinyPolicyNet] = None
        if args.kl_coef > 0.0:
            torch.manual_seed(args.seed)
            ref = TinyPolicyNet(mcfg).eval()
            for p in ref.parameters():
                p.requires_grad_(False)
        critic: Optional[TinyPolicyNet] = None
        if args.separate_critic:
            torch.manual_seed(args.seed + 100_003)
            critic = TinyPolicyNet(mcfg).eval()
        return net, ref, critic, vocabs

    if args.init is None:
        raise ValueError("either --init CHECKPOINT or --from-scratch is required")
    net, vocabs, _ = load_checkpoint(args.init)
    ref = None
    if args.kl_coef > 0.0:
        ref, _, _ = load_checkpoint(args.init)
        for p in ref.parameters():
            p.requires_grad_(False)
    critic = None
    if args.separate_critic:
        critic, _, _ = load_checkpoint(args.init)
        if getattr(args, "reset_critic_head", False):
            torch.manual_seed(args.seed + 100_003)
            for layer in critic.value_head.modules():
                if isinstance(layer, torch.nn.Linear):
                    layer.reset_parameters()
    return net, ref, critic, vocabs


def benchmark(args: argparse.Namespace) -> int:
    """Battles a minute and decisions a second against each opponent kind, on the start checkpoint, with no update."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    net, _, critic, vocabs = _init_models(args)
    save_policy(out / "current.pt", net, vocabs)
    critic_file = out / "critic.pt"
    critic_arg: Optional[str] = None
    if critic is not None:
        save_policy(critic_file, critic, vocabs)
        critic_arg = str(critic_file)
    bots = parse_bot_mix(args.bot_mix) if args.bot_mix else dict(DEFAULT_BOT_MIX)
    specs = [*bots, f"ckpt:{(out / 'current.pt').resolve()}"]
    with make_executor(args.workers, args.worker_threads, 600.0) as ex:
        collect(ex, [Task(10_000 + i, args.seed, "v0-heuristic", str(out / "current.pt"), 0, critic_arg)
                     for i in range(args.workers)])
        for spec in specs:
            t0 = time.perf_counter()
            trs = collect(ex, [Task(i, args.seed, spec, str(out / "current.pt"), 0, critic_arg)
                               for i in range(args.bench)])
            dt = time.perf_counter() - t0
            steps = sum(len(t.steps) for t in trs)
            print(f"{spec[:40]:40s} {len(trs)} battles in {dt:.1f}s: {60 * len(trs) / dt:.1f} battles/min, "
                  f"{steps / max(1, len(trs)):.1f} decisions a battle, score {summarize(trs)}", flush=True)
    return 0


def train(args: argparse.Namespace) -> int:
    torch.set_num_threads(args.torch_threads)
    device = resolve_device(args.device)
    out = Path(args.out)
    (out / "pop").mkdir(parents=True, exist_ok=True)
    net, ref, critic, vocabs = _init_models(args)
    net.to(device)
    if ref is not None:
        ref.to(device)
    if critic is not None:
        critic.to(device)
    cfg = PPOConfig(
        lr=args.lr,
        epochs=args.epochs,
        minibatch=args.minibatch,
        gamma=args.gamma,
        kl_coef=args.kl_coef,
        entropy_coef=args.entropy_coef,
        target_kl=args.target_kl,
        reward_mode=args.reward_mode,
        shaping_coef=args.shaping_coef,
        separate_critic=args.separate_critic,
        critic_lr=args.critic_lr,
    )
    opt = torch.optim.AdamW(net.parameters(), lr=cfg.lr, weight_decay=0.0)
    critic_opt = (
        torch.optim.AdamW(critic.parameters(), lr=cfg.critic_lr or cfg.lr, weight_decay=0.0)
        if critic is not None
        else None
    )
    start = out / "pop" / ("init-start.pt" if args.from_scratch else "bc-start.pt")
    save_policy(start, net, vocabs)
    bots = parse_bot_mix(args.bot_mix) if args.bot_mix else dict(DEFAULT_BOT_MIX)
    pop = Population(bots=bots, checkpoints=[start])
    rng = random.Random(args.seed)
    current = out / "current.pt"
    critic_file = out / "critic.pt"
    index = 0
    t_start = time.perf_counter()
    print(f"PPO train: device={device} reward_mode={cfg.reward_mode} separate_critic={cfg.separate_critic} "
          f"from_scratch={args.from_scratch} seed={args.seed} bots={bots} workers={args.workers}", flush=True)
    metrics = open(out / "metrics.jsonl", "a", encoding="utf-8")
    with make_executor(args.workers, args.worker_threads, 600.0) as ex:
        for it in range(1, args.iterations + 1):
            save_policy(current, net, vocabs)
            critic_arg: Optional[str] = None
            if critic is not None:
                save_policy(critic_file, critic, vocabs)
                critic_arg = str(critic_file)
            t0 = time.perf_counter()
            tasks = []
            for _ in range(args.battles):
                tasks.append(Task(index, args.seed, pop.sample(rng), str(current), it, critic_arg))
                index += 1
            trs = collect(ex, tasks)
            t_collect = time.perf_counter() - t0
            t_upd0 = time.perf_counter()
            batch = build_batch(trs, cfg.gae_lambda, gamma=cfg.gamma, reward_mode=cfg.reward_mode,
                                shaping_coef=cfg.shaping_coef)
            diag: Dict[str, float] = {}
            if batch is not None:
                warm = it <= args.critic_warmup
                step_cfg = dataclasses.replace(cfg, policy_coef=0.0, entropy_coef=0.0) if warm else cfg
                diag = ppo_update(net, ref, opt, batch, step_cfg, device, seed=it, critic=critic, critic_opt=critic_opt)
            t_update = time.perf_counter() - t_upd0
            by_opponent = summarize(trs)
            mean_turns = sum(t.turns for t in trs) / max(1, len(trs))
            row: Dict[str, Any] = {
                "iteration": it,
                "battles": len(trs),
                "seconds": time.perf_counter() - t_start,
                "collect_seconds": t_collect,
                "update_seconds": t_update,
                "battles_per_min": 60 * len(trs) / max(1e-9, t_collect),
                "mean_turns": mean_turns,
                "score": sum(OUTCOME_REWARD[t.outcome] for t in trs) / max(1, len(trs)),
                "by_opponent": by_opponent,
                "population": len(pop.checkpoints),
                "device": str(device),
                "reward_mode": cfg.reward_mode,
                "separate_critic": cfg.separate_critic,
                **diag,
            }
            metrics.write(json.dumps(row) + "\n")
            metrics.flush()
            print(f"it {it:3d}: {len(trs)} battles in {t_collect:.1f}s (upd {t_update:.2f}s), "
                  f"score {row['score']:.3f}, { {k: round(v['score'], 2) for k, v in by_opponent.items()} }, "
                  f"ev {diag.get('explained_var', 0):+.3f} approx_kl {diag.get('approx_kl', 0):.4f} "
                  f"ent {diag.get('entropy', 0):.3f} vloss {diag.get('value', 0):.4f}", flush=True)
            save_policy(out / "last.pt", net, vocabs, iteration=it)
            if critic is not None:
                save_policy(out / "last-critic.pt", critic, vocabs, iteration=it)
            if it % args.snapshot_every == 0:
                snap = out / "pop" / f"iter-{it:04d}.pt"
                save_policy(snap, net, vocabs, iteration=it)
                pop.checkpoints.append(snap)
    metrics.close()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="PPO self-play for the tiny policy (#178).")
    p.add_argument("--init", type=Path, default=None, help="the checkpoint to start from (and the KL anchor)")
    p.add_argument("--from-scratch", action="store_true", help="initialize TinyPolicyNet from scratch instead of --init")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--iterations", type=int, default=20)
    p.add_argument("--battles", type=int, default=64, help="battles an iteration")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--worker-threads", type=int, default=1, help="torch threads in each rollout worker")
    p.add_argument("--torch-threads", type=int, default=2, help="torch threads in the updating process")
    p.add_argument("--device", default="auto", help="torch device: auto, mps, cuda, or cpu")
    p.add_argument("--seed", type=int, default=181000)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--critic-lr", type=float, default=None, help="separate critic learning rate (defaults to --lr)")
    p.add_argument("--critic-warmup", type=int, default=2, help="first iterations that fit only the value head")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--minibatch", type=int, default=256)
    p.add_argument("--gamma", type=float, default=0.99, help="discount factor for sparse/shaped reward modes")
    p.add_argument("--reward-mode", choices=REWARD_MODES, default="outcome-bce",
                   help="outcome-bce (legacy #178), sparse (+1/0/-1 MSE), or shaped (potential-based shaping + MSE)")
    p.add_argument("--shaping-coef", type=float, default=1.0, help="scale on potential-based shaping reward")
    p.add_argument("--separate-critic", action="store_true", help="use a decoupled critic network for value estimation")
    p.add_argument("--reset-critic-head", action="store_true",
                   help="reinitialize the separate critic value_head when fine-tuning a BCE BC checkpoint with MSE shaping")
    p.add_argument("--kl-coef", type=float, default=0.05)
    p.add_argument("--entropy-coef", type=float, default=0.003)
    p.add_argument("--target-kl", type=float, default=0.03)
    p.add_argument("--bot-mix", type=str, default="", help="override bot shares, e.g. random:0.15,max-power:0.25,v0-heuristic:0.30")
    p.add_argument("--snapshot-every", type=int, default=4, help="iterations between frozen copies joining the population")
    p.add_argument("--d-model", type=int, default=192)
    p.add_argument("--layers", type=int, default=4)
    p.add_argument("--heads", type=int, default=4)
    p.add_argument("--d-ff", type=int, default=768)
    p.add_argument("--d-embed", type=int, default=64)
    p.add_argument("--bench", type=int, default=0, help="only measure throughput: this many battles per opponent kind")
    args = p.parse_args(argv)
    return benchmark(args) if args.bench else train(args)


if __name__ == "__main__":
    raise SystemExit(main())
