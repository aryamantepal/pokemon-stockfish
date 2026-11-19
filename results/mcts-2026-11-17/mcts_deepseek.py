from agents.pokechamp_mcts.agent import PokeChampMCTS
class MCTSDeepSeek(PokeChampMCTS):
    def __init__(self, name: str = "PCMDSvsMewtwo"):
        super().__init__(name=name)
