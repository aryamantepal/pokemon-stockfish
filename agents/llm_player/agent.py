"""The LLM League's standard player. It asks one model once a decision and keeps nothing between battles.

It is Porimon (``agents/porimon``) with the long-term notes and the post-battle reflection call turned
off. The prompt has the position, this battle's turns so far, the damage calculator's numbers and the
legal actions numbered; the model answers ``{"thought": ..., "action": n}``. Battles are independent,
so every model gets the same prompt and the order of battles doesn't matter.

``arena.runner.load_agent_from_path`` builds one from ``llm:<provider>/<model>``, or a dry-run copy
that calls nothing from ``llm-mock:<provider>/<model>`` (``arena.llm_mock``). With no arguments, as
``--challenger agents/llm_player/agent.py`` loads it, the model comes from ``LLM_PLAYER_PROVIDER`` and
``LLM_PLAYER_MODEL`` (default ``deepseek`` / ``deepseek-chat``).
"""

from __future__ import annotations

import os
from typing import Optional

from agents.porimon.agent import PorimonAgent
from arena.llm import LLMClient
from arena.llm_mock import MockTransport, mock_client
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

PROVIDER = "deepseek"
MODEL = "deepseek-chat"


def parse_spec(spec: str) -> tuple[str, str]:
    """``"deepseek/deepseek-chat"`` -> ``("deepseek", "deepseek-chat")``."""
    provider, _, model = spec.strip().partition("/")
    if not provider or not model:
        raise ValueError(f"an LLM player is <provider>/<model>, got {spec!r}")
    return provider, model


class LLMPlayer(PorimonAgent):
    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None, mock: bool = False,
                 name: Optional[str] = None, llm: Optional[LLMClient] = None):
        provider = provider or os.environ.get("LLM_PLAYER_PROVIDER", "").strip() or PROVIDER
        model = model or os.environ.get("LLM_PLAYER_MODEL", "").strip() or MODEL
        name = name or (f"{model} (mock)" if mock else model)
        if llm is None:
            llm = mock_client(provider, model, agent=name) if mock else LLMClient.from_env(provider, model, agent=name, retries=0, timeout=90)
        super().__init__(name, llm=llm, tools="precomputed", memory_dir="off", reflect=False)
        transport = getattr(llm, "transport", None)
        self.mock: Optional[MockTransport] = transport if isinstance(transport, MockTransport) else None

    def decide(self, state: BattleState) -> Action:
        if self.mock is not None:  # the mock names the action HeuristicBot (the fallback) would play
            pick = self.fallback.choose_action(state)
            self.mock.answer = next((i for i, a in enumerate(state.get_legal_actions(), 1) if a == pick), 1)
        return super().decide(state)
