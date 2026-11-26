"""Paper-inspired PokéLLMon: knowledge + observed feedback + three-choice voting.

Independent implementation; no upstream PokéLLMon source is used. See README.md
for differences from Hu, Huang & Liu (2024), https://arxiv.org/abs/2402.01118.
"""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import asdict
import json
import os
import re
import time

from agents.pokellmon.knowledge import load_knowledge
from arena.llm import LLMAgent, LLMClient, LLMConfigError, LLMError
from pkmn_engine.data.type_chart import TYPE_CHART, get_type_multiplier


def action_label(action):
    return f"{action.type.value}:{action.choice}" + (" tera" if action.terastallize else "")


def mon_view(mon, knowledge):
    if mon is None:
        return None
    data = asdict(mon)
    data["effective_types"] = mon.effective_types
    data["incoming_type_multipliers"] = {
        t: get_type_multiplier(t, mon.effective_types) for t in TYPE_CHART
    }
    data["ability_effect"] = knowledge["abilities"].get(
        re.sub(r"[^a-z0-9]", "", (mon.ability or "").lower()), "Unknown/unavailable")
    for move in data["moves"]:
        move["effect"] = knowledge["moves"].get(move["id"], "Unknown/unavailable")
    return data


def observation(state, knowledge):
    return {
        "turn": state.turn_number,
        "force_switch": state.force_switch,
        "can_terastallize": state.can_terastallize,
        "own_active": mon_view(state.active_pokemon, knowledge),
        "own_team": [mon_view(p, knowledge) for p in state.team],
        "opponent_active": mon_view(state.opponent_active, knowledge),
        "opponent_revealed_team": [mon_view(p, knowledge) for p in state.opponent_revealed_team],
        "opponent_team_size": state.opponent_team_size,
        "field": asdict(state.field),
    }


def feedback(previous, current):
    """Compare snapshots; never infer immunity or attack damage from a net HP delta."""
    changes = []
    for side, team_key in (("own", "own_team"), ("opponent", "opponent_revealed_team")):
        old = {p["species"]: p for p in previous[team_key]}
        for mon in current[team_key]:
            before = old.get(mon["species"])
            if before is None:
                changes.append(f"{side} revealed {mon['species']}")
                continue
            for key in ("current_hp", "status", "boosts", "ability", "item", "terastallized"):
                if before[key] != mon[key]:
                    changes.append(f"{side} {mon['species']} {key}: {before[key]} -> {mon[key]}")
        active_key = side + "_active"
        before, after = previous[active_key], current[active_key]
        if (before or {}).get("species") != (after or {}).get("species"):
            changes.append(f"{side} active: {(before or {}).get('species')} -> {(after or {}).get('species')}")
    if previous["field"] != current["field"]:
        changes.append(f"field: {previous['field']} -> {current['field']}")
    return changes


class PokeLLMonAgent(LLMAgent):
    votes = 3  # samples per decision, majority wins (the paper's self-consistency)
    max_tokens = 80
    extra: dict = {}  # merged into every request, e.g. output_config for a model that always thinks

    def __init__(self, name="PokeLLMon", llm=None, knowledge=None):
        # Load once before battle clocks start. Never run Node or retrieve facts over the network mid-turn.
        self.knowledge = load_knowledge() if knowledge is None else knowledge
        if llm is None:
            provider = os.environ.get("POKELLMON_PROVIDER", "").strip()
            model = os.environ.get("POKELLMON_MODEL", "").strip()
            if not provider or not model:
                raise LLMConfigError("Set POKELLMON_PROVIDER and POKELLMON_MODEL explicitly; see agents/pokellmon/README.md")
            llm = LLMClient.from_env(provider, model, agent=name, retries=0, timeout=60)
        super().__init__(name, llm)
        self.history = deque(maxlen=8)
        self.previous = None
        self.previous_action = None

    def reset(self, battle_id):
        super().reset(battle_id)
        self.history.clear()
        self.previous = None
        self.previous_action = None

    def choose_action(self, state):
        if state.battle_id != self._battle_id:
            self.reset(state.battle_id)
        current = observation(state, self.knowledge)
        if self.previous is not None:
            self.history.append({"turn": self.previous["turn"], "our_action": self.previous_action,
                                 "observed_changes": feedback(self.previous, current)})
        action = super().choose_action(state)
        self.previous, self.previous_action = current, action_label(action)
        return action

    def decide(self, state):
        legal = state.get_legal_actions()
        if not legal:
            raise LLMError("No legal actions available")
        if len(legal) == 1:
            return legal[0]
        messages = [
            {"role": "system", "content": (
                "Choose one legal action in a Gen 9 singles Pokémon battle. "
                "Use the supplied knowledge and observed outcomes. Type multipliers exclude abilities, "
                "items and move-specific exceptions; check effect descriptions. Opponent stats and HP "
                "are estimates, and unrevealed information is unknown. History records net snapshot "
                "changes, NOT exact attack damage. Zero HP change does not establish immunity; "
                "move order and opponent actions are not supplied. Avoid wasting turns switching repeatedly. "
                "Return only JSON: {\"action\": <integer legal-action index>}. No explanation." )},
            {"role": "user", "content": json.dumps({
                "state": observation(state, self.knowledge), "recent_history": list(self.history),
                "legal_actions": {str(i): action_label(a) for i, a in enumerate(legal)},
            })},
        ]
        votes, errors = [], []
        deadline = time.monotonic() + 180
        for sample in range(self.votes):
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LLMError("PokéLLMon decision budget exhausted")
                options = {"thinking": {"type": "disabled"}} if getattr(self.llm, "provider", None) == "deepseek" else {}
                options.update(self.extra)
                result = self.llm.chat(messages, temperature=0.7, max_tokens=self.max_tokens, **options,
                                       timeout=min(60, remaining),
                                       meta={"role": "pokellmon_vote", "turn": state.turn_number, "sample": sample})
                reply = json.loads(result.text)
                index = reply.get("action") if isinstance(reply, dict) else None
                if type(index) is not int or not 0 <= index < len(legal):
                    raise ValueError("reply must contain a legal integer action index")
                votes.append(index)
            except (ValueError, LLMError) as exc:
                errors.append(str(exc))
        if not votes:
            raise LLMError("All PokéLLMon samples failed: " + "; ".join(errors))
        # Ties use the first valid sample, not a heuristic or extra paid call.
        winner = Counter(votes).most_common(1)[0][0]
        self.llm.log_event("decision", {"turn": state.turn_number, "chosen": action_label(legal[winner]),
                                       "votes": votes, "sample_errors": errors,
                                       "legal_actions": [action_label(a) for a in legal]},
                           battle_id=state.battle_id)
        return legal[winner]
