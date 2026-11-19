from agents.pokechamp_mcts.agent import PokeChampMCTS
class MCTSMistral(PokeChampMCTS):
    def __init__(self, name: str = "PCMvsMewtwo2"):
        super().__init__(name=name)
