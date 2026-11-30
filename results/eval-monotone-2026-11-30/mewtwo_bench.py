"""Mewtwo with the evaluation as it is on main before the monotone fix: the fixed opponent for the Arceus runs."""
from agents.v1_search.agent import SearchBot


class MewtwoOldEval(SearchBot):
    def __init__(self, name: str = "MewtwoOldEval"):
        super().__init__(name=name, monotone_eval=False)
