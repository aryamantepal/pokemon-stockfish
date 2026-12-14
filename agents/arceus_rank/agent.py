"""ArceusRank: Arceus whose choice of the moves it searches a second turn deep also weighs value net v1's ranking (#198).

Arceus (``agents/arceus``; PokéChamp's depth-2 minimax with no LLM, see that file for the credit and licence terms)
searches every action one turn deep, keeps the 2 with the best one-turn (root) value, and searches those a turn deeper.
ArceusRank keeps the 2 with the best ``root value + LAMBDA * (rank-net score - mean score over the candidates)``
instead. Everything else is Arceus at its fixed setting: the same sims, the same deeper search, the same final pick
among the kept actions. With ``LAMBDA`` 0 it keeps, and plays, what Arceus does.

The rank net is ``agents.tinypolicy.rank_net.RankNet``, trained to order the sibling root moves the way Arceus's search
orders them (``results/rank-v1/``). ``LAMBDA`` was picked on the validation battles only
(``agents/arceus_rank/select_lambda.py``). ``ARCEUS_RANK_CHECKPOINT`` overrides the checkpoint's path and
``ARCEUS_RANK_LAMBDA`` the weight. A missing or unusable checkpoint is an error, not a silent fall back to Arceus.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Callable, List, Optional, Tuple

import numpy as np
import torch

from agents.arceus.agent import Arceus
from agents.pokechamp.search import Engine, heuristic_roles
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

if TYPE_CHECKING:
    from agents.pokechamp.search import Budget
    from agents.tinypolicy.encoder import Encoder
    from agents.tinypolicy.rank_net import RankNet

CHECKPOINT_ENV = "ARCEUS_RANK_CHECKPOINT"
LAMBDA_ENV = "ARCEUS_RANK_LAMBDA"
DEFAULT_CHECKPOINT = Path(__file__).resolve().parents[2] / "checkpoints" / "rank-v1" / "pairwise" / "rank_net.pt"
LAMBDA = 0.05  # the validation pick of select_lambda.py (results/rank-v1/lambda.json)


def load_rank_net(path: Path) -> "Tuple[RankNet, Encoder]":
    """(net in eval mode, encoder) from a ``rank_net.run`` checkpoint."""
    from agents.tinypolicy.encoder import Encoder, layout
    from agents.tinypolicy.rank_net import RankNet
    from agents.tinypolicy.vocab import Vocabs

    ckpt = torch.load(str(path), map_location="cpu", weights_only=False)
    if ckpt.get("kind") != "rank_net_v1":
        raise ValueError(f"{path} is not a rank net checkpoint (kind {ckpt.get('kind')!r})")
    if ckpt["encoder"] != layout():
        raise ValueError(f"{path} was built for another encoder layout")
    opts = ckpt["options"]
    net = RankNet(ckpt["vocab_sizes"], d_embed=opts["d_embed"], hidden=tuple(opts["hidden"]),
                  dropout=opts.get("dropout", 0.0), id_dropout=opts.get("id_dropout", 0.0))  # dropout sets the layout
    net.load_state_dict(ckpt["state_dict"])
    net.eval()
    return net, Encoder(Vocabs.load())


def centered_scores(scores: np.ndarray, slots: List[Optional[int]]) -> List[float]:
    """Each candidate's score less the mean over the candidates with a slot; 0 for a candidate with none."""
    known = [float(scores[s]) for s in slots if s is not None]
    mean = sum(known) / len(known) if known else 0.0
    return [0.0 if s is None else float(scores[s]) - mean for s in slots]


class ArceusRank(Arceus):
    def __init__(self, name: str = "ArceusRank", checkpoint: Optional[Path] = None, lam: Optional[float] = None):
        super().__init__(name=name)
        torch.set_num_threads(1)
        self.checkpoint = Path(checkpoint or os.environ.get(CHECKPOINT_ENV) or DEFAULT_CHECKPOINT)
        env_lam = os.environ.get(LAMBDA_ENV, "").strip()
        self.lam = float(lam if lam is not None else (env_lam or LAMBDA))
        self.net, self.encoder = load_rank_net(self.checkpoint)

    def scores(self, state: BattleState, actions: List[Action]) -> List[float]:
        """The rank net's centred score for each candidate (``centered_scores``)."""
        x, space = self.encoder.encode_with_slots(state)
        with torch.inference_mode():
            out = self.net(torch.from_numpy(x).float().unsqueeze(0))[0].numpy()
        slots = []
        for a in actions:
            s = space.slot_of(a)
            slots.append(s if s is not None and space.mask[s] else None)
        return centered_scores(out, slots)

    def rank_bonus(self) -> Optional[Callable[[BattleState, List[Action]], List[float]]]:
        if self.lam == 0.0:
            return None
        return lambda state, actions: [self.lam * s for s in self.scores(state, actions)]

    def _search(self, state: BattleState, engine: Engine, budget: "Optional[Budget]") -> Action:
        roles = heuristic_roles(engine, self.sweep_value, self.monotone_eval)
        roles.budget = budget
        roles.rank_bonus = self.rank_bonus()
        return self._minimax(state, roles, engine)
