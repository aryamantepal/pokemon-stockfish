"""Arceus with the evaluation from before the monotone fix, counting engine steps per decision (the A/B arm)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from counting import Counted  # noqa: E402

from agents.arceus.agent import Arceus  # noqa: E402


class ArceusOld(Counted, Arceus):
    def __init__(self, name: str = "ArceusOld"):
        super().__init__(name=name)
        self.monotone_eval = False
