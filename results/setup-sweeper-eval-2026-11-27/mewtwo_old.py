"""Mewtwo with the evaluation as it was before SWEEP_VALUE (the A/B control and the fixed opponent)."""
from agents.v1_search.agent import SearchBot


class MewtwoOld(SearchBot):
    def __init__(self, name: str = "MewtwoOld"):
        super().__init__(name=name, sweep_value=0.0)
