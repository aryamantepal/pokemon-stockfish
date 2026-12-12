"""Arceus that keeps each decision's root search for the decision log (#198, value net v1's move-ranking data).

The same agent as ``agents/arceus`` (PokéChamp's depth-2 minimax with no LLM; see that file for the credit and licence
terms) at the same fixed setting, under the same name, so the logs and records call it Arceus. The one change is
``record_search``: after each search it keeps the root's values (``agents.pokechamp_nollm.agent.search_record``) in
``last_search``, and ``arena.local`` writes them to the decision's line as ``search``. That reads values the search
computes anyway, so it plays the moves Arceus plays.

    python -m agents.tinypolicy.rank_selfplay --battles 10 --workers 1 --seed 198400 --out data/rank-selfplay
"""

from __future__ import annotations

from agents.arceus.agent import Arceus


class ArceusTraced(Arceus):
    record_search = True

    def __init__(self, name: str = "Arceus"):
        super().__init__(name=name)
