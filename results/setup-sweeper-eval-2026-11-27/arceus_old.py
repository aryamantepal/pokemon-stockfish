"""Arceus with the evaluation as it was before SWEEP_VALUE (the A/B control)."""
from agents.arceus.agent import Arceus


class ArceusOld(Arceus):
    def __init__(self, name: str = "ArceusOld"):
        super().__init__(name=name)
        self.sweep_value = 0.0
