"""Token tables for the tiny policy's state encoder (#171).

The data comes from ``vocab.json`` (built by ``scripts/build_tinypolicy_vocab.js`` from ``pkmn_engine/data/dex_gen9.json``
and Showdown's Gen 9 dex). Each table starts with explicit special tokens: ``<none>`` (id 0) for an empty slot,
``<unknown>`` (id 1) for something hidden or missing from the table, and for items ``<noitem>`` (id 2) for a Pokémon known
to hold nothing. A checkpoint stores the full tables it was trained with, so the ids never drift under a saved model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

VOCAB_PATH = Path(__file__).with_name("vocab.json")
NONE, UNKNOWN, NO_ITEM = "<none>", "<unknown>", "<noitem>"
NONE_ID, UNKNOWN_ID, NO_ITEM_ID = 0, 1, 2
TABLES = ("species", "moves", "items", "abilities", "types")


class Vocab:
    """One table: a token's id, with ``<unknown>`` for any token not in it."""

    def __init__(self, tokens: Sequence[str]):
        if list(tokens[:2]) != [NONE, UNKNOWN]:
            raise ValueError(f"a table starts with {NONE!r} and {UNKNOWN!r}, not {list(tokens[:2])}")
        self.tokens: List[str] = list(tokens)
        self.index: Dict[str, int] = {t: i for i, t in enumerate(self.tokens)}
        if len(self.index) != len(self.tokens):
            raise ValueError("a table lists a token twice")

    @classmethod
    def build(cls, data: Sequence[str], specials: Sequence[str] = (NONE, UNKNOWN)) -> Vocab:
        return cls([*specials, *(t for t in data if t not in specials)])

    def __len__(self) -> int:
        return len(self.tokens)

    def id(self, token: Optional[str]) -> int:
        """``token``'s id: ``<none>`` for None or "", ``<unknown>`` when the table lacks it."""
        if not token:
            return NONE_ID
        return self.index.get(token, UNKNOWN_ID)


@dataclass(frozen=True)
class Vocabs:
    species: Vocab
    moves: Vocab
    items: Vocab
    abilities: Vocab
    types: Vocab

    @classmethod
    def load(cls, path: Path = VOCAB_PATH) -> Vocabs:
        """The tables in ``vocab.json``, each with its special tokens in front."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            species=Vocab.build(data["species"]),
            moves=Vocab.build(data["moves"]),
            items=Vocab.build(data["items"], (NONE, UNKNOWN, NO_ITEM)),
            abilities=Vocab.build(data["abilities"]),
            types=Vocab.build(data["types"]),
        )

    def to_dict(self) -> Dict[str, List[str]]:
        """Every table in full, specials included, for a checkpoint."""
        return {name: list(getattr(self, name).tokens) for name in TABLES}

    @classmethod
    def from_dict(cls, data: Mapping[str, Sequence[str]]) -> Vocabs:
        items = Vocab(data["items"])
        if items.tokens[NO_ITEM_ID] != NO_ITEM:
            raise ValueError(f"the item table has no {NO_ITEM!r} at id {NO_ITEM_ID}")
        return cls(
            species=Vocab(data["species"]), moves=Vocab(data["moves"]), items=items,
            abilities=Vocab(data["abilities"]), types=Vocab(data["types"]),
        )

    def sizes(self) -> Dict[str, int]:
        return {name: len(getattr(self, name)) for name in TABLES}
