"""An agent that lets a decision model (Jev, Gemini Decision) pick the action with the highest probability.

The model gets the text Porimon's prompt starts with (the position and this battle's log, without the damage report)
and one option per legal action. ``DECISION_OPTIONS`` picks what an option says:

* ``bare``: its name only.
* ``annotated`` (default): its name and what our calculator says about it (``options.describe``).

``DECISION_MODEL_TYPESAFE`` and ``DECISION_MODEL_GEMINI`` override that provider's model, so the two can play each other;
a model needs a price in ``arena.llm.PRICES``. When the call fails, the
answer is not an offered option or the cap is reached, ``HeuristicBot`` plays that turn and it is counted. Every
decision is one ``"event": "decision"`` line in the battle's log.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

from agents.decision.options import describe, option_keys
from agents.porimon.agent import action_label, state_lines
from agents.porimon.memory import BattleMemory
from arena.decisions import Decision, DecisionClient, IllegalChoice
from arena.llm import LLMAgent, LLMConfigError, LLMError
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

VARIANTS = ("bare", "annotated")
INSTRUCTIONS = (
    "You are an expert competitive Pokémon player in a Gen 9 singles Random Battle. Which legal action gives you the "
    "best chance to win this battle from the position described? Think about who KOs whom first, type matchups and what "
    "the opponent is likely to do given its habits, and keep your Pokémon alive; do not switch without a reason, and "
    "use Terastallization when it wins a KO race or saves a Pokémon. The opponent's HP and stats are estimates."
)


class DecisionAgent(LLMAgent):
    provider = ""
    model = ""

    def __init__(self, name: str, client: Optional[DecisionClient] = None, variant: Optional[str] = None):
        self.variant = variant or os.environ.get("DECISION_OPTIONS", "").strip() or "annotated"
        if self.variant not in VARIANTS:
            raise LLMConfigError(f"DECISION_OPTIONS must be one of {VARIANTS}, got {self.variant!r}")
        if client is None:  # reads the key; makes no call
            client = DecisionClient(self.provider, os.environ.get(f"DECISION_MODEL_{self.provider.upper()}", "").strip() or self.model, agent=name)
        super().__init__(f"{name}-{self.variant}", client)
        self.client = client
        self.memory = BattleMemory()
        self._row: Dict[str, Any] = {}
        self._counts: Dict[str, Dict[str, int]] = {}

    def reset(self, battle_id: str) -> None:
        super().reset(battle_id)
        self.memory = BattleMemory()

    def _count(self, name: str, n: int = 1) -> None:
        counts = self._counts.setdefault(self._battle_id, {})
        counts[name] = counts.get(name, 0) + n

    def llm_battle_summary(self, battle_id: str) -> dict[str, Any]:
        counts = self._counts.pop(battle_id, {})
        return {**super().llm_battle_summary(battle_id),
                **{name: counts.get(name, 0) for name in ("llm_fallback_decisions", "llm_illegal_choices", "llm_api_errors")}}

    def choose_action(self, state: BattleState) -> Action:
        if state.battle_id != self._battle_id:  # a harness that never called reset
            self.reset(state.battle_id)
        self.memory.observe(state)
        self._row = {"turn": state.turn_number, "variant": self.variant, "source": "model"}
        keys = option_keys(state, state.get_legal_actions())
        self._row["options"] = {k: describe(state, a) if self.variant == "annotated" else "" for k, a in keys.items()}
        action = super().choose_action(state)
        self.memory.record_action(action_label(state, action))
        self.client.log_event("decision", {**self._row, "played": action_label(state, action)}, battle_id=self._battle_id)
        return action

    def _play_fallback(self, state: BattleState, reason: str) -> Action:
        self._count("llm_fallback_decisions")
        self._row.update(source="fallback", error=reason)
        return super()._play_fallback(state, reason)

    def decide(self, state: BattleState) -> Action:
        keys, options = option_keys(state, state.get_legal_actions()), self._row["options"]
        if not keys:
            raise LLMError("no legal actions")
        if len(keys) == 1:
            self._row["source"] = "only option"
            return next(iter(keys.values()))
        try:
            answer: Decision = self.client.decide("\n".join(state_lines(state, self.memory)), INSTRUCTIONS, options,
                                                  meta={"role": "decision", "turn": state.turn_number})
        except IllegalChoice as e:
            self._count("llm_illegal_choices")
            self._row.update(probabilities=e.probabilities, chosen=e.choice)
            raise
        finally:
            self._row["api_errors"] = list(self.client.last_errors)
            self._count("llm_api_errors", len(self.client.last_errors))
        self._row.update(
            probabilities=answer.probabilities, chosen=answer.choice, confidence=answer.confidence,
            model_reported=answer.model, latency_ms=round(answer.latency_ms, 1), input_tokens=answer.input_tokens,
            output_tokens=answer.output_tokens, cost_usd=answer.cost_usd)
        return keys[answer.choice]
