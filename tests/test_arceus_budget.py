from agents.arceus import agent as base
from agents.arceus_budget.agent import ArceusBudget


def test_defaults_match_arceus(monkeypatch):
    for v in ("ARCEUS_SAMPLES", "ARCEUS_SAMPLES2", "ARCEUS_TOP_K", "ARCEUS_TOP_K_REPLIES"):
        monkeypatch.delenv(v, raising=False)
    a = ArceusBudget()
    assert (a.samples, a.samples2, a.top_k, a.top_k_replies) == (base.SAMPLES, base.SAMPLES2, base.TOP_K, base.TOP_K_REPLIES)
    assert a.depth == base.DEPTH and a.budget_ms == 0.0


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("ARCEUS_SAMPLES", "32")
    monkeypatch.setenv("ARCEUS_SAMPLES2", "8")
    monkeypatch.setenv("ARCEUS_TOP_K", "4")
    monkeypatch.setenv("ARCEUS_TOP_K_REPLIES", "3")
    a = ArceusBudget()
    assert (a.samples, a.samples2, a.top_k, a.top_k_replies) == (32, 8, 4, 3)
