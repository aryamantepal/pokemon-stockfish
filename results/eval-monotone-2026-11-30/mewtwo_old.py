"""Mewtwo (SearchBot) with the evaluation from before the monotone fix, counting engine steps per decision (the A/B arm)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from counting import Counted  # noqa: E402

from agents.v1_search.agent import SearchBot  # noqa: E402


class MewtwoOld(Counted, SearchBot):
    def __init__(self, name: str = "MewtwoOld"):
        super().__init__(name=name, monotone_eval=False)
