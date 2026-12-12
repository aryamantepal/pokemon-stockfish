"""Value net v0 (#198) as a search leaf score: ``ValueLeaf.scores`` fits ``search.Roles.evaluate_many``.

The net predicts P(win) from a position as the agent logs it. A search leaf from ``ShowdownSimEngine`` also holds the
opponent moves a sampled random-battle set filled in, which a logged position never does, so ``agent_view`` removes
them (the encoder already hides sampled items, abilities and Tera types). P(win) goes into the units of Arceus's leaf
score (``SearchBot.evaluate_state``) through the logistic fit of that score on the training battles,
``P(win) = sigmoid(a * score + b)``: a leaf is worth ``(logit p - b) / a``. A finished battle in the search is
+-1000 whatever the leaf score (``search._terminal_value``), so this keeps it weighed the same against the leaves.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Dict, List, Sequence, Tuple, Union

import numpy as np
import numpy.typing as npt

from pkmn_engine.state import BattleState, PokemonState

# results/value-net-v0-2026-12-11/report.json, heuristic_fits.heuristic: Arceus's leaf score on the training battles
LEAF_FIT = (0.1950994406933612, -0.9263539670429038)

FloatArray = npt.NDArray[np.float64]
Position = Tuple[BattleState, BattleState]


def agent_view(state: BattleState) -> BattleState:
    """``state`` without the opponent moves a sampled set filled in, as a logged state would hold it. A shallow copy;
    ``state`` is not changed."""
    theirs = list(state.opponent_revealed_team)
    if state.opponent_active is not None and all(p is not state.opponent_active for p in theirs):
        theirs.append(state.opponent_active)
    if not any(m.sampled for p in theirs for m in p.moves):
        return state
    copies: Dict[int, PokemonState] = {}
    for p in theirs:
        c = copy.copy(p)
        c.moves = [m for m in p.moves if not m.sampled]
        copies[id(p)] = c
    view = copy.copy(state)
    view.opponent_revealed_team = [copies[id(p)] for p in state.opponent_revealed_team]
    view.opponent_active = None if state.opponent_active is None else copies[id(state.opponent_active)]
    return view


class ValueLeaf:
    """A value net checkpoint (``value_net.py``'s ``value_net.pt``) on the CPU, one thread, in eval mode."""

    def __init__(self, checkpoint: Union[str, Path], fit: Tuple[float, float] = LEAF_FIT):
        import torch

        from agents.tinypolicy import encoder as enc
        from agents.tinypolicy.encoder import Encoder
        from agents.tinypolicy.value_net import ValueNet
        from agents.tinypolicy.vocab import Vocabs

        torch.set_num_threads(1)
        ckpt = torch.load(str(checkpoint), map_location="cpu")
        if ckpt["encoder"] != enc.layout():
            raise ValueError(f"{checkpoint} was trained on another encoder layout")
        cfg = ckpt["config"]
        self.net = ValueNet(ckpt["vocab_sizes"], d_embed=cfg["d_embed"], hidden=tuple(cfg["hidden"]),
                            dropout=cfg["dropout"])
        self.net.load_state_dict(ckpt["state_dict"])
        self.net.eval()
        self.encoder = Encoder(Vocabs.load())
        self.a, self.b = fit

    def encode(self, states: Sequence[BattleState]) -> FloatArray:
        """The net's inputs; no rows for no states (a sample round whose every sim ended the battle)."""
        from agents.tinypolicy.encoder import INPUT_DIM

        if not states:
            return np.zeros((0, INPUT_DIM))
        return np.stack([self.encode_one(s) for s in states])

    def encode_one(self, state: BattleState) -> FloatArray:
        out: FloatArray = self.encoder.encode(agent_view(state)).astype(np.float64)
        return out

    def logits(self, x: FloatArray) -> FloatArray:
        import torch

        if not len(x):
            return np.zeros(0)
        with torch.no_grad():
            out: FloatArray = self.net(torch.from_numpy(x).float()).double().numpy()
        return out

    def scores(self, positions: List[Position]) -> List[float]:
        """Each position's value in the leaf score's units, from our side (the first view of each pair)."""
        logits = self.logits(self.encode([s for s, _ in positions]))
        return [float(v) for v in (logits - self.b) / self.a]

    def score(self, state: BattleState, opp_state: BattleState) -> float:
        return self.scores([(state, opp_state)])[0]
