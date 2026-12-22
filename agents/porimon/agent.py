"""Porimon-style LLM agent: short-term battle memory, long-term post-battle notes, and our damage calculator as a tool.

After Porimon (2026), which extends PokéLLMon (Hu, Huang & Liu 2024): the prompt carries this battle's log and the
opponent's habits (short-term), notes from earlier battles retrieved by species and matchup (long-term), and the
damage calculator's numbers. This is our own code; no paper source is used. See ``memory.py`` and ``tools.py``.

The model sees the legal actions as a numbered list and answers ``{"thought": "...", "action": <number>}``. Any other
answer gets one reminder, then ``LLMAgent`` plays the fallback (``HeuristicBot``), so the move is always legal.

Settings (environment, so the arena CLI needs no flags):

* ``PORIMON_PROVIDER`` / ``PORIMON_MODEL``: default ``deepseek`` / ``deepseek-chat``.
* ``PORIMON_TOOLS``: ``precomputed`` (default; the calculator's report is in the prompt) or ``tools`` (the model calls
  ``damage_calc`` itself, up to four times a decision).
* ``PORIMON_MEMORY_DIR``: where long-term notes live (default ``logs/porimon``, ignored by git); ``off`` turns the
  long-term memory off.
* ``PORIMON_REFLECT``: ``1`` (default) asks the model for a one-line lesson after each battle; ``0`` writes only the
  mechanical notes.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from agents.pokechamp import prompts
from agents.porimon.memory import BattleMemory, NoteStore, sid, LESSON_CHARS
from agents.porimon.tools import MAX_TOOL_CALLS, precomputed_report, run_damage_calc
from arena.llm import LLMAgent, LLMClient, LLMError
from pkmn_engine.action import Action
from pkmn_engine.state import BattleState

PROVIDER = "deepseek"
MODEL = "deepseek-chat"
DEFAULT_MEMORY_DIR = "logs/porimon"
MAX_TOKENS = 400

SYSTEM = (
    "You are an expert competitive Pokémon player in a Gen 9 singles Random Battle. Choose exactly one of the "
    "numbered legal actions. Think about who KOs whom first, type matchups, what the opponent is likely to do given "
    "its habits, and keep your Pokémon alive; do not switch without a reason, and use Terastallization when it wins "
    "a KO race or saves a Pokémon. Numbers come from the damage calculator and are exact for your Pokémon and "
    "estimated for theirs (their HP and stats are guesses; unrevealed moves are marked)."
)
ANSWER = 'Reply with JSON only: {"thought": "<one or two sentences>", "action": <number from the list>}'
TOOL_HELP = (
    ' If you need a number first, you may instead reply {"tool": "damage_calc", "attacker": "<species>", '
    '"defender": "<species>", "move": "<move id, optional>"} and you will get the result. '
    f"At most {MAX_TOOL_CALLS} tool calls, then you must choose."
)


def parse_reply(text: str) -> Optional[Dict[str, Any]]:
    """The JSON object in a reply (the first ``{`` to the last ``}``), or the action number in loose text."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            value = json.loads(match.group(0))
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
    loose = re.search(r'"action"\s*:\s*(\d+)', text)
    return {"action": int(loose.group(1))} if loose else None


def reply_action_number(text: str, n_legal: int) -> Optional[int]:
    """The 1-based action number in a reply when it names a listed action."""
    reply = parse_reply(text)
    number = reply.get("action") if reply else None
    return number if type(number) is int and 1 <= number <= n_legal else None


def action_label(state: BattleState, action: Action) -> str:
    if action.is_switch:
        return f"Switch to {action.choice}"
    name = next((m.name for m in (state.active_pokemon.moves if state.active_pokemon else []) if m.id == action.choice), action.choice)
    return f"Move {name}" + (" with Terastallization" if action.terastallize else "")


def state_lines(state: BattleState, memory: BattleMemory) -> List[str]:
    """The position and this battle's log as text: no damage numbers and no list of actions. The decision-model agents
    (``agents/decision``) send the same lines, so both sides of that comparison see the same facts."""
    parts: List[str] = [f"Turn {state.turn_number}"]
    if state.force_switch:
        parts.append("Your active Pokémon fainted: you must switch.")
    parts += prompts._describe_side("Your", state.active_pokemon, state.team, state.field.side_conditions, "Moves")
    parts += prompts._describe_side("Opponent", state.opponent_active, state.opponent_revealed_team,
                                    state.field.opponent_side_conditions, "Known moves")
    unseen = (state.opponent_team_size or 0) - len(state.opponent_revealed_team)
    if unseen > 0:
        parts.append(f"Opponent Pokémon not seen yet: {unseen}")
    if state.field.weather:
        parts.append(f"Weather: {state.field.weather}")
    if state.field.terrain:
        parts.append(f"Terrain: {state.field.terrain}")
    if state.trick_room:
        parts.append("Trick Room is up.")
    if state.can_terastallize:
        parts.append("You can still Terastallize (once per battle).")
    recent = memory.recent_lines()
    if recent:
        parts += ["", "This battle so far:", *recent]
    habits = memory.habit_lines()
    if habits:
        parts += ["", "Opponent habits:", *habits]
    return parts


@dataclass
class Ask:
    """What one decision's model calls came to."""

    index: Optional[int] = None  # 0-based into the legal list; None when no answer was usable
    replies: List[str] = field(default_factory=list)
    tool_calls: int = 0
    error: str = ""


class PorimonAgent(LLMAgent):
    def __init__(self, name: str = "Porimon", llm: Optional[LLMClient] = None, tools: Optional[str] = None,
                 memory_dir: Optional[str] = None, reflect: Optional[bool] = None):
        if llm is None:
            provider = os.environ.get("PORIMON_PROVIDER", "").strip() or PROVIDER
            model = os.environ.get("PORIMON_MODEL", "").strip() or MODEL
            llm = LLMClient.from_env(provider, model, agent=name, retries=0, timeout=90)
        super().__init__(name, llm)
        self.tools = (tools or os.environ.get("PORIMON_TOOLS", "").strip() or "precomputed") == "tools"
        directory = memory_dir if memory_dir is not None else os.environ.get("PORIMON_MEMORY_DIR", "").strip() or DEFAULT_MEMORY_DIR
        self.store: Optional[NoteStore] = None if directory == "off" else NoteStore(directory)
        self.reflect = reflect if reflect is not None else os.environ.get("PORIMON_REFLECT", "1").strip() != "0"
        self.extra: Dict[str, Any] = {"thinking": {"type": "disabled"}} if getattr(llm, "model", "") == "deepseek-flash" else {}
        self.memory = BattleMemory()
        self._pending: Dict[str, BattleMemory] = {}

    def reset(self, battle_id: str) -> None:
        for old in [b for b in self._pending if b != battle_id]:  # the runner never said how it ended: guess
            self._write_notes(old, self._pending.pop(old), "")
        super().reset(battle_id)
        self.memory = self._pending[battle_id] = BattleMemory()

    def battle_finished(self, battle_id: str, outcome: str) -> None:
        """Called by ``arena.runner.battle_record`` with ``win``, ``loss`` or ``draw``."""
        memory = self._pending.pop(battle_id, None)
        if memory is not None:
            self._write_notes(battle_id, memory, outcome)

    # --- long-term memory ---

    def _write_notes(self, battle_id: str, memory: BattleMemory, outcome: str) -> None:
        if self.store is None:
            return
        outcome = outcome or memory.outcome_guess()
        notes = [*memory.set_notes(battle_id), *({**m, "battle": battle_id} for m in memory.matchups())]
        if self.reflect and memory.turns and not self.llm.budget_exhausted:
            lesson = self._lesson(battle_id, memory, outcome)
            if lesson:
                species = sorted({sid(t.theirs) for t in memory.turns})
                notes.append({"kind": "lesson", "battle": battle_id, "won": outcome == "win", "species": species,
                              "ours": sorted({sid(t.ours) for t in memory.turns}), "text": lesson})
        self.store.add(notes)

    def _lesson(self, battle_id: str, memory: BattleMemory, outcome: str) -> str:
        log = "\n".join(f"Turn {t.turn}: {t.ours} vs {t.theirs}; you chose {t.action or '?'}. {t.happened}" for t in memory.turns[-14:])
        messages = [
            {"role": "system", "content": "You write short notes for a Pokémon battle agent to read before its next battles."},
            {"role": "user", "content": f"The battle ended in a {outcome} for you. Turn log:\n{log}\n\n"
                                        "In at most 40 words, say what decided it and what to do differently against "
                                        "these opponent Pokémon. Plain text, no preamble."},
        ]
        try:
            self.llm.start_battle(battle_id)  # the reflection belongs in this battle's log and usage
            return self.llm.chat(messages, max_tokens=120, temperature=0.2, meta={"role": "porimon_reflect"}, **self.extra).text.strip()[:LESSON_CHARS]
        except LLMError:
            return ""

    # --- the decision ---

    def prompt(self, state: BattleState, legal: List[Action]) -> List[Dict[str, str]]:
        parts = state_lines(state, self.memory)
        notes = self.store.retrieve(state, exclude_battle=state.battle_id) if self.store else []
        if notes:
            parts += ["", "Notes from earlier battles:", *notes]
        if not self.tools:
            report = precomputed_report(state)
            if report:
                parts += ["", "Damage calculator (percent of max HP per hit over the damage roll; KO in N hits):", *report]
        parts += ["", "Legal actions:", *(f"{i}. {action_label(state, a)}" for i, a in enumerate(legal, 1))]
        return [{"role": "system", "content": SYSTEM + " " + ANSWER + (TOOL_HELP if self.tools else "")},
                {"role": "user", "content": "\n".join(parts)}]

    def ask(self, state: BattleState, legal: List[Action]) -> Ask:
        """The model's choice, with up to ``MAX_TOOL_CALLS`` calculator calls and one reminder after a bad answer."""
        messages = self.prompt(state, legal)
        result = Ask()
        reminded = False
        while True:
            reply = self.llm.chat(messages, max_tokens=MAX_TOKENS, temperature=0.3,
                                  meta={"role": "porimon", "turn": state.turn_number, "step": len(result.replies)}, **self.extra)
            result.replies.append(reply.text)
            parsed = parse_reply(reply.text)
            if parsed and parsed.get("tool") == "damage_calc" and self.tools and result.tool_calls < MAX_TOOL_CALLS:
                result.tool_calls += 1
                answer = run_damage_calc(state, parsed)
                messages += [{"role": "assistant", "content": reply.text},
                             {"role": "user", "content": f"Tool result: {answer}\nNow reply with your action number, or call a tool again."}]
                continue
            number = reply_action_number(reply.text, len(legal))
            if number is not None:
                result.index = number - 1
                return result
            if reminded:
                result.error = f"no usable action in the reply: {reply.text[:120]!r}"
                return result
            reminded = True
            messages += [{"role": "assistant", "content": reply.text},
                         {"role": "user", "content": f"That is not valid. {ANSWER} The number must be one of 1 to {len(legal)}."}]

    def decide(self, state: BattleState) -> Action:
        if state.battle_id != self._battle_id:  # a harness that never called reset
            self.reset(state.battle_id)
        legal = state.get_legal_actions()
        if not legal:
            raise LLMError("no legal actions")
        self.memory.observe(state)
        if len(legal) == 1:
            self.memory.record_action(action_label(state, legal[0]))
            return legal[0]
        result = self.ask(state, legal)
        if result.index is None:
            raise LLMError(result.error)
        action = legal[result.index]
        self.memory.record_action(action_label(state, action))
        self.llm.log_event("decision", {"turn": state.turn_number, "chosen": action_label(state, action),
                                        "tool_calls": result.tool_calls, "replies": len(result.replies)}, battle_id=state.battle_id)
        return action
