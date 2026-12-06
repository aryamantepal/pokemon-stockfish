"""The tiny policy network (#171): a small transformer over the encoder's 17 entity tokens.

Each Pokémon token is the sum of its embeddings (species, item, ability, Tera type, types) and features, projected to
``d_model``, plus a sum over its known moves (each move is its id and type embeddings and features, projected). The
field token is its features projected; the four move-slot tokens are their moves. After a learned position
embedding and ``n_layers`` pre-norm transformer layers:

- the policy reads the move-slot tokens for the 4 move and 4 Tera logits and our bench tokens for the 5 switch logits
  (a slot scores the token it stands for), and sets illegal slots to -1e9 from the mask in the input;
- the value head reads the field token: the logit of the probability that we win, to serve as a leaf value later
  (#140 part 1).

The defaults come to about 2.1M parameters (8 MB in float32).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Tuple, Union

import torch
from torch import Tensor, nn

from agents.tinypolicy import encoder as enc
from agents.tinypolicy.actions import N_MOVES, N_SLOTS, N_SWITCHES
from agents.tinypolicy.vocab import Vocabs

CHECKPOINT_KIND = "tinypolicy"
CHECKPOINT_VERSION = 1
MASKED = -1e9


@dataclass
class ModelConfig:
    d_model: int = 192
    n_layers: int = 4
    n_heads: int = 4
    d_ff: int = 768
    d_embed: int = 64
    dropout: float = 0.0
    n_species: int = 0
    n_moves: int = 0
    n_items: int = 0
    n_abilities: int = 0
    n_types: int = 0

    @classmethod
    def for_vocabs(cls, vocabs: Vocabs, **sizes: Any) -> ModelConfig:
        n = vocabs.sizes()
        return cls(n_species=n["species"], n_moves=n["moves"], n_items=n["items"], n_abilities=n["abilities"],
                   n_types=n["types"], **sizes)


class TinyPolicyNet(nn.Module):
    """``forward(x)`` takes encoded states ``[batch, INPUT_DIM]`` and returns (masked policy logits ``[batch, 13]``,
    win logits ``[batch]``)."""

    def __init__(self, config: ModelConfig):
        super().__init__()
        self.config = config
        d, e = config.d_model, config.d_embed
        self.species = nn.Embedding(config.n_species, e)
        self.moves = nn.Embedding(config.n_moves, e)
        self.items = nn.Embedding(config.n_items, e)
        self.abilities = nn.Embedding(config.n_abilities, e)
        self.types = nn.Embedding(config.n_types, e)
        self.move_in = nn.Linear(2 * e + enc.MOVE_FEATS, d)
        self.mon_in = nn.Linear(5 * e + enc.MON_FEATS, d)
        self.pool_in = nn.Linear(d, d)
        self.global_in = nn.Linear(enc.GLOBAL_FEATS, d)
        self.position = nn.Parameter(torch.randn(1, enc.N_TOKENS, d) * 0.02)
        layer = nn.TransformerEncoderLayer(
            d, config.n_heads, config.d_ff, config.dropout, activation="gelu", batch_first=True, norm_first=True,
        )
        self.layers = nn.TransformerEncoder(layer, config.n_layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.move_head = nn.Linear(d, 2)  # plain, Tera
        self.switch_head = nn.Linear(d, 1)
        self.value_head = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, 1))

    def _segment(self, x: Tensor, name: str) -> Tensor:
        a, b = enc.OFFSETS[name]
        return x[:, a:b].reshape(x.shape[0], *enc.SEGMENTS[name])

    def _move_tokens(self, ids: Tensor, feats: Tensor) -> Tensor:
        parts = [self.moves(ids[..., 0]), self.types(ids[..., 1]), feats]
        out: Tensor = self.move_in(torch.cat(parts, dim=-1))
        return out

    def forward(self, x: Tensor) -> Tuple[Tensor, Tensor]:
        mon_ids = self._segment(x, "mon_ids").long()
        mon_feats = self._segment(x, "mon_feats")
        move_feats = self._segment(x, "move_feats")
        moves = self._move_tokens(self._segment(x, "move_ids").long(), move_feats)
        known = (moves * move_feats[..., :1]).sum(dim=2)  # [batch, 12, d]: the sum over present moves
        mon_parts = [
            self.species(mon_ids[..., 0]), self.items(mon_ids[..., 1]), self.abilities(mon_ids[..., 2]),
            self.types(mon_ids[..., 3]), self.types(mon_ids[..., 4]) + self.types(mon_ids[..., 5]), mon_feats,
        ]
        mons = self.mon_in(torch.cat(mon_parts, dim=-1)) + self.pool_in(known)
        acts = self._move_tokens(self._segment(x, "act_ids").long(), self._segment(x, "act_feats"))
        field = self.global_in(self._segment(x, "global")).unsqueeze(1)
        tokens = torch.cat([field, mons, acts], dim=1) + self.position
        h: Tensor = self.norm(self.layers(tokens))

        move_logits = self.move_head(h[:, enc.ACT_TOKEN:enc.ACT_TOKEN + N_MOVES])  # [batch, 4, 2]
        bench = h[:, enc.OWN_TOKEN + 1:enc.OWN_TOKEN + 1 + N_SWITCHES]
        logits = torch.cat([move_logits[..., 0], move_logits[..., 1], self.switch_head(bench).squeeze(-1)], dim=1)
        mask = x[:, enc.MASK_START:enc.MASK_START + N_SLOTS] > 0.5
        logits = logits.masked_fill(~mask, MASKED)
        value: Tensor = self.value_head(h[:, 0]).squeeze(-1)
        return logits, value


def count_params(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters())


def size_mb(model: nn.Module) -> float:
    """Megabytes of parameters and buffers, as a checkpoint stores them."""
    total = sum(p.numel() * p.element_size() for p in model.parameters())
    total += sum(b.numel() * b.element_size() for b in model.buffers())
    return total / 1e6


def save_checkpoint(path: Union[str, Path], model: TinyPolicyNet, vocabs: Vocabs, **extra: Any) -> None:
    """The weights with everything needed to rebuild the model and its encoder: config, token tables, layout."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        "kind": CHECKPOINT_KIND,
        "version": CHECKPOINT_VERSION,
        "encoder": enc.layout(),
        "config": dataclasses.asdict(model.config),
        "vocab": vocabs.to_dict(),
        "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
        **extra,
    }, str(path))


def load_checkpoint(path: Union[str, Path]) -> Tuple[TinyPolicyNet, Vocabs, Dict[str, Any]]:
    """The model (in eval mode, on the CPU), its token tables and the whole checkpoint dict.

    Raises ``FileNotFoundError`` when there is no file and ``ValueError`` when it was built for another encoder."""
    data: Dict[str, Any] = torch.load(str(path), map_location="cpu", weights_only=True)
    if data.get("kind") != CHECKPOINT_KIND:
        raise ValueError(f"{path} is not a tiny policy checkpoint")
    if data.get("encoder") != enc.layout():
        raise ValueError(f"{path} was trained with encoder {data.get('encoder')}, not {enc.layout()}")
    vocabs = Vocabs.from_dict(data["vocab"])
    model = TinyPolicyNet(ModelConfig(**data["config"]))
    model.load_state_dict(data["state_dict"])
    model.eval()
    return model, vocabs, data
