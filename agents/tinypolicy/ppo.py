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
from agents.tinypolicy.model import TinyPolicyNet, load_checkpoint, save_checkpoint
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

FloatArray = npt.NDArray[np.float32]
OUTCOME_REWARD = {"win": 1.0, "draw": 0.5, "loss": 0.0}

# The fixed bots (keywords ``arena.runner.load_agent_from_path`` takes) and the share of battles each plays;
# what is left over goes to the population of checkpoints.
DEFAULT_BOT_MIX: Dict[str, float] = {"v1-search": 0.30, "v0-heuristic": 0.15, "max-power": 0.10}


# --- rollouts ---------------------------------------------------------------------------------------------


@dataclass
class Step:
    """One decision of the policy being trained."""

    x: FloatArray  # the encoded state
    slot: int  # the slot played
    logp: float  # its log-probability under the policy that played it
    value: float  # the value head's logit at that state


class PolicyAgent(BaseAgent):
    """The tiny policy as a self-play agent: samples a legal slot from its softmax (or plays the best one when
    ``sample`` is false) and, with ``record`` on, keeps each decision's ``Step`` for the current battle."""

    def __init__(self, net: TinyPolicyNet, encoder: Encoder, *, name: str = "PPOPolicy", sample: bool = True,
                 record: bool = False, seed: Optional[int] = None):
        super().__init__(name=name)
        self.net = net.eval()
        self.encoder = encoder
        self.sample = sample
        self.record = record
        self.rng = np.random.default_rng(seed)
        self.steps: List[Step] = []

    @classmethod
    def from_checkpoint(cls, path: Path, **kwargs: Any) -> "PolicyAgent":
        net, vocabs, _ = load_checkpoint(path)
        return cls(net, Encoder(vocabs), **kwargs)

    def load_weights(self, path: Path) -> None:
        net, _, _ = load_checkpoint(path)
        self.net.load_state_dict(net.state_dict())
        self.net.eval()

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
        with torch.inference_mode():
            logits, value = self.net(torch.from_numpy(x).unsqueeze(0))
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
            self.steps.append(Step(x=np.array(x, dtype=np.float32), slot=slot, logp=float(logp[slot]),
                                   value=float(value[0])))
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
    if w["policy"] is None:
        w["policy"] = _wrapped(PolicyAgent.from_checkpoint(Path(task.weights), record=True, seed=task.seed), 0)
        w["version"] = task.version
    elif w["version"] != task.version:
        w["policy"].agent.load_weights(Path(task.weights))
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
    gae_lambda: float = 0.95
    value_coef: float = 0.5
    policy_coef: float = 1.0  # 0 fits only the critic (and keeps the KL penalty): a warm-up for a mismatched value head
    entropy_coef: float = 0.003
    kl_coef: float = 0.05  # toward the frozen start policy
    max_grad_norm: float = 0.5
    target_kl: float = 0.03  # stop an update's epochs early once the policy has moved this far (mean approx KL)


@dataclass
class Batch:
    x: Tensor
    slot: Tensor
    logp: Tensor
    adv: Tensor
    target: Tensor  # the critic's target probability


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


def build_batch(trajectories: Sequence[Trajectory], lam: float) -> Optional[Batch]:
    xs: List[FloatArray] = []
    slots: List[int] = []
    logps: List[float] = []
    advs: List[float] = []
    targets: List[float] = []
    for tr in trajectories:
        if not tr.steps:
            continue
        adv, target = gae([s.value for s in tr.steps], tr.outcome, lam)
        xs.extend(s.x for s in tr.steps)
        slots.extend(s.slot for s in tr.steps)
        logps.extend(s.logp for s in tr.steps)
        advs.extend(adv)
        targets.extend(target)
    if not xs:
        return None
    a = torch.tensor(advs, dtype=torch.float32)
    if len(advs) > 1:
        a = (a - a.mean()) / (a.std() + 1e-8)
    return Batch(torch.from_numpy(np.stack(xs)), torch.tensor(slots, dtype=torch.long),
                 torch.tensor(logps, dtype=torch.float32), a, torch.tensor(targets, dtype=torch.float32))


def ppo_update(net: TinyPolicyNet, ref: TinyPolicyNet, opt: torch.optim.Optimizer, batch: Batch, cfg: PPOConfig,
               device: torch.device, seed: int = 0) -> Dict[str, float]:
    """Several epochs of clipped-objective minibatch updates on one batch. Returns the mean of each diagnostic."""
    net.eval()  # no dropout: the log-probs must match the ones the rollout recorded (the BC checkpoint used 0.3)
    n = batch.x.shape[0]
    x, slot, old_logp = batch.x.to(device), batch.slot.to(device), batch.logp.to(device)
    adv, target = batch.adv.to(device), batch.target.to(device)
    with torch.no_grad():
        ref_logp_all = torch.log_softmax(ref(x)[0], dim=-1)
    gen = torch.Generator().manual_seed(seed)
    totals: Dict[str, float] = {"pg": 0.0, "value": 0.0, "entropy": 0.0, "kl_ref": 0.0, "approx_kl": 0.0,
                                "clipfrac": 0.0}
    count = 0
    stop = False
    for _ in range(cfg.epochs):
        order = torch.randperm(n, generator=gen)
        for start in range(0, n, cfg.minibatch):
            idx = order[start:start + cfg.minibatch].to(device)
            logits, value = net(x[idx])
            logp_all = torch.log_softmax(logits, dim=-1)
            logp = logp_all.gather(1, slot[idx, None]).squeeze(1)
            log_ratio = logp - old_logp[idx]
            ratio = log_ratio.exp()
            pg = -torch.min(ratio * adv[idx], ratio.clamp(1 - cfg.clip, 1 + cfg.clip) * adv[idx]).mean()
            vloss = F.binary_cross_entropy_with_logits(value, target[idx])
            p = logp_all.exp()
            entropy = -(p * logp_all).sum(dim=-1).mean()
            kl_ref = (p * (logp_all - ref_logp_all[idx])).sum(dim=-1).mean()
            loss = cfg.policy_coef * pg + cfg.value_coef * vloss - cfg.entropy_coef * entropy + cfg.kl_coef * kl_ref
            opt.zero_grad(set_to_none=True)
            torch.autograd.backward(loss)
            torch.nn.utils.clip_grad_norm_(net.parameters(), cfg.max_grad_norm)
            opt.step()
            with torch.no_grad():
                approx_kl = float(((ratio - 1) - log_ratio).mean())
                totals["pg"] += float(pg)
                totals["value"] += float(vloss)
                totals["entropy"] += float(entropy)
                totals["kl_ref"] += float(kl_ref)
                totals["approx_kl"] += approx_kl
                totals["clipfrac"] += float(((ratio - 1).abs() > cfg.clip).float().mean())
                count += 1
            if approx_kl > cfg.target_kl:
                stop = True
                break
        if stop:
            break
    return {k: v / max(1, count) for k, v in totals.items()} | {"minibatches": float(count), "samples": float(n)}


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


def benchmark(args: argparse.Namespace) -> int:
    """Battles a minute and decisions a second against each opponent kind, on the start checkpoint, with no update."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    net, vocabs, _ = load_checkpoint(args.init)
    save_policy(out / "current.pt", net, vocabs)
    specs = [*DEFAULT_BOT_MIX, f"ckpt:{Path(args.init).resolve()}"]
    with make_executor(args.workers, args.worker_threads, 600.0) as ex:
        collect(ex, [Task(10_000 + i, args.seed, "v0-heuristic", str(out / "current.pt"), 0) for i in range(args.workers)])
        for spec in specs:
            t0 = time.perf_counter()
            trs = collect(ex, [Task(i, args.seed, spec, str(out / "current.pt"), 0) for i in range(args.bench)])
            dt = time.perf_counter() - t0
            steps = sum(len(t.steps) for t in trs)
            print(f"{spec[:40]:40s} {len(trs)} battles in {dt:.0f}s: {60 * len(trs) / dt:.1f} battles/min, "
                  f"{steps / max(1, len(trs)):.1f} decisions a battle, score {summarize(trs)}", flush=True)
    return 0


def train(args: argparse.Namespace) -> int:
    torch.set_num_threads(args.torch_threads)
    device = torch.device(args.device)
    out = Path(args.out)
    (out / "pop").mkdir(parents=True, exist_ok=True)
    net, vocabs, _ = load_checkpoint(args.init)
    ref, _, _ = load_checkpoint(args.init)
    for p in ref.parameters():
        p.requires_grad_(False)
    net.to(device)
    ref.to(device)
    cfg = PPOConfig(lr=args.lr, kl_coef=args.kl_coef, epochs=args.epochs, entropy_coef=args.entropy_coef)
    opt = torch.optim.AdamW(net.parameters(), lr=cfg.lr, weight_decay=0.0)
    start = (out / "pop" / "bc-start.pt")
    save_policy(start, net.cpu(), vocabs)
    net.to(device)
    pop = Population(checkpoints=[start])
    rng = random.Random(args.seed)
    current = out / "current.pt"
    index = 0
    t_start = time.perf_counter()
    metrics = open(out / "metrics.jsonl", "a", encoding="utf-8")
    with make_executor(args.workers, args.worker_threads, 600.0) as ex:
        for it in range(1, args.iterations + 1):
            save_policy(current, net.cpu(), vocabs)
            net.to(device)
            t0 = time.perf_counter()
            tasks = []
            for _ in range(args.battles):
                tasks.append(Task(index, args.seed, pop.sample(rng), str(current), it))
                index += 1
            trs = collect(ex, tasks)
            t_collect = time.perf_counter() - t0
            batch = build_batch(trs, cfg.gae_lambda)
            diag: Dict[str, float] = {}
            if batch is not None:
                warm = it <= args.critic_warmup
                step_cfg = dataclasses.replace(cfg, policy_coef=0.0, entropy_coef=0.0) if warm else cfg
                diag = ppo_update(net, ref, opt, batch, step_cfg, device, seed=it)
            by_opponent = summarize(trs)
            row: Dict[str, Any] = {"iteration": it, "battles": len(trs), "seconds": time.perf_counter() - t_start,
                   "collect_seconds": t_collect, "battles_per_min": 60 * len(trs) / max(1e-9, t_collect),
                   "score": sum(OUTCOME_REWARD[t.outcome] for t in trs) / max(1, len(trs)),
                   "by_opponent": by_opponent, "population": len(pop.checkpoints), **diag}
            metrics.write(json.dumps(row) + "\n")
            metrics.flush()
            print(f"it {it}: {len(trs)} battles in {t_collect:.0f}s, score {row['score']:.3f}, "
                  f"{ {k: round(v['score'], 2) for k, v in by_opponent.items()} }, "
                  f"kl_ref {diag.get('kl_ref', 0):.4f} approx_kl {diag.get('approx_kl', 0):.4f} "
                  f"entropy {diag.get('entropy', 0):.3f} value {diag.get('value', 0):.3f}", flush=True)
            save_policy(out / "last.pt", net.cpu(), vocabs, iteration=it)
            net.to(device)
            if it % args.snapshot_every == 0:
                snap = out / "pop" / f"iter-{it:04d}.pt"
                save_policy(snap, net.cpu(), vocabs, iteration=it)
                net.to(device)
                pop.checkpoints.append(snap)
    metrics.close()
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="PPO self-play for the tiny policy (#178).")
    p.add_argument("--init", type=Path, required=True, help="the checkpoint to start from (and the KL anchor)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--iterations", type=int, default=20)
    p.add_argument("--battles", type=int, default=64, help="battles an iteration")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--worker-threads", type=int, default=1, help="torch threads in each rollout worker")
    p.add_argument("--torch-threads", type=int, default=2, help="torch threads in the updating process")
    p.add_argument("--device", default="cpu")
    p.add_argument("--seed", type=int, default=181000)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--critic-warmup", type=int, default=2, help="first iterations that fit only the value head")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--kl-coef", type=float, default=0.05)
    p.add_argument("--entropy-coef", type=float, default=0.003)
    p.add_argument("--snapshot-every", type=int, default=4, help="iterations between frozen copies joining the population")
    p.add_argument("--bench", type=int, default=0, help="only measure throughput: this many battles per opponent kind")
    args = p.parse_args(argv)
    return benchmark(args) if args.bench else train(args)


if __name__ == "__main__":
    raise SystemExit(main())
