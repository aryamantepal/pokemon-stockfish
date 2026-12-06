"""TinyPolicy (#171): plays the legal action the tiny policy network scores highest, one forward pass a decision.

The checkpoint comes from ``TINYPOLICY_CHECKPOINT`` (default ``checkpoints/tinypolicy/best.pt`` in the repo), as
``python -m agents.tinypolicy.train`` writes it. With no usable checkpoint the agent logs a warning once and plays a
random legal action, so a run never stops for want of one. The network runs on one CPU thread, so several local-runner
workers don't fight over cores.

    TINYPOLICY_CHECKPOINT=checkpoints/tinypolicy/best.pt \\
        python -m arena.run --challenger agents/tinypolicy/agent.py --benchmark v1-search --engine local --matches 100
"""

from __future__ import annotations

import logging
import os
import random
from pathlib import Path
from typing import List, Optional

import torch

from agents.tinypolicy.encoder import Encoder
from agents.tinypolicy.model import TinyPolicyNet, load_checkpoint
from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.state import BattleState

logger = logging.getLogger(__name__)

CHECKPOINT_ENV = "TINYPOLICY_CHECKPOINT"
DEFAULT_CHECKPOINT = Path(__file__).resolve().parents[2] / "checkpoints" / "tinypolicy" / "best.pt"


class TinyPolicy(BaseAgent):
    def __init__(self, name: str = "TinyPolicy"):
        super().__init__(name=name)
        self.rng = random.Random()
        self.net: Optional[TinyPolicyNet] = None
        self.encoder: Optional[Encoder] = None
        self.checkpoint = Path(os.environ.get(CHECKPOINT_ENV) or DEFAULT_CHECKPOINT)
        torch.set_num_threads(1)
        try:
            self.net, vocabs, _ = load_checkpoint(self.checkpoint)
            self.encoder = Encoder(vocabs)
        except FileNotFoundError:
            logger.warning("%s: no checkpoint at %s (set %s); playing random legal actions",
                           name, self.checkpoint, CHECKPOINT_ENV)
        except Exception as e:  # a corrupt file, or one built for another encoder
            logger.warning("%s: cannot use the checkpoint %s (%s); playing random legal actions", name, self.checkpoint, e)

    def choose_action(self, state: BattleState) -> Action:
        legal = state.get_legal_actions()
        if not legal:
            return Action.create_move("struggle")
        if self.net is None or self.encoder is None:
            return self.rng.choice(legal)
        x, space = self.encoder.encode_with_slots(state)
        with torch.inference_mode():
            logits, _ = self.net(torch.from_numpy(x).unsqueeze(0))
        ranked: List[int] = torch.argsort(logits[0], descending=True).tolist()
        for slot in ranked:
            action = space.actions[slot]
            if space.mask[slot] and action is not None:
                return action
        return self.rng.choice(legal)  # no legal slot: cannot happen in a Showdown position
