"""Porimon's two memories: this battle's log (short-term) and notes kept across battles (long-term).

Short-term: ``BattleMemory.observe`` runs at the start of each decision and fills in what the previous turn did, from
``state.last_turn_moves`` and the HP of each active, and counts the opponent's habits (moves per Pokémon, switches).

Long-term: after a battle ``NoteStore.add`` appends JSON lines to ``<dir>/notes.jsonl``: the opponent's revealed sets,
how each matchup went, and optionally a one-line lesson. ``NoteStore.retrieve`` picks the few notes that match the
current position by species. The directory is chosen by the caller (the agent defaults to ``logs/porimon``, which git
ignores), so no note is committed.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from pkmn_engine.state import BattleState, PokemonState

LESSON_CHARS = 240


def sid(species: str) -> str:
    return re.sub(r"[^a-z0-9]", "", species.lower())


def _hp(team: List[PokemonState], species: str) -> Optional[float]:
    for mon in team:
        if mon.species == species:
            return mon.hp_fraction
    return None


@dataclass
class TurnLog:
    turn: int
    ours: str
    theirs: str
    our_hp: float
    opp_hp: float
    action: str = ""
    happened: str = ""  # filled by the next ``observe``
    our_hp_after: Optional[float] = None
    opp_hp_after: Optional[float] = None


@dataclass
class BattleMemory:
    turns: List[TurnLog] = field(default_factory=list)
    opp_moves: Dict[str, Counter[str]] = field(default_factory=dict)  # species -> move id -> times seen
    opp_items: Dict[str, str] = field(default_factory=dict)
    opp_abilities: Dict[str, str] = field(default_factory=dict)
    opp_switches: int = 0
    last_state: Optional[BattleState] = None

    def observe(self, state: BattleState) -> None:
        """Called once at the start of a decision. A second call in the same turn (a forced switch) changes nothing."""
        me, opp = state.active_pokemon, state.opponent_active
        for mon in state.opponent_revealed_team:
            for move in mon.moves:
                if not move.sampled and not move.id.startswith("guess"):
                    self.opp_moves.setdefault(mon.species, Counter()).setdefault(move.id, 0)
            if mon.item and not mon.item_sampled and not mon.item.startswith("unknown"):
                self.opp_items[mon.species] = mon.item
            if mon.ability and not mon.ability_sampled:
                self.opp_abilities[mon.species] = mon.ability
        previous = self.turns[-1] if self.turns else None
        if previous is not None and not previous.happened and state.turn_number > previous.turn:
            used = [f"{'you' if side == 'us' else 'they'} {species} used {move_id}" for side, species, move_id in state.last_turn_moves]
            for side, species, move_id in state.last_turn_moves:
                if side == "opp":
                    self.opp_moves.setdefault(species, Counter())[move_id] += 1
            previous.our_hp_after = _hp(state.team, previous.ours)
            previous.opp_hp_after = _hp(state.opponent_revealed_team, previous.theirs)
            bits = list(used)
            if previous.our_hp_after is not None:
                bits.append(f"your {previous.ours} {previous.our_hp:.0%} -> {previous.our_hp_after:.0%}")
            if previous.opp_hp_after is not None:
                bits.append(f"their {previous.theirs} {previous.opp_hp:.0%} -> {previous.opp_hp_after:.0%}")
            if opp is not None and opp.species != previous.theirs and previous.opp_hp_after:
                self.opp_switches += 1
                bits.append(f"they switched to {opp.species}")
            previous.happened = "; ".join(bits) or "nothing recorded"
        if me is None or opp is None or (previous is not None and previous.turn == state.turn_number):
            self.last_state = state
            return
        self.turns.append(TurnLog(state.turn_number, me.species, opp.species, me.hp_fraction, opp.hp_fraction))
        self.last_state = state

    def record_action(self, label: str) -> None:
        if self.turns:
            self.turns[-1].action = label

    def recent_lines(self, n: int = 5) -> List[str]:
        return [f"Turn {t.turn}: you chose {t.action or '?'}. {t.happened}" for t in self.turns[-n - 1:-1] if t.happened][-n:]

    def habit_lines(self) -> List[str]:
        lines: List[str] = []
        if self.opp_switches:
            lines.append(f"The opponent has switched {self.opp_switches} time{'s' if self.opp_switches > 1 else ''} so far.")
        for species, moves in self.opp_moves.items():
            used = [f"{m} x{c}" for m, c in moves.most_common() if c]
            if used:
                lines.append(f"{species} has used: {', '.join(used)}.")
        return lines

    def matchups(self) -> List[Dict[str, Any]]:
        """One entry per run of turns with the same two actives."""
        out: List[Dict[str, Any]] = []
        run: List[TurnLog] = []
        for log in [*self.turns, None]:
            if run and (log is None or (log.ours, log.theirs) != (run[0].ours, run[0].theirs)):
                first, last = run[0], run[-1]
                our_end = last.our_hp_after if last.our_hp_after is not None else last.our_hp
                opp_end = last.opp_hp_after if last.opp_hp_after is not None else last.opp_hp
                result = "won" if opp_end <= 0 < our_end else "lost" if our_end <= 0 < opp_end else "even"
                if result == "even" and abs(our_end - opp_end) > 0.25:
                    result = "ahead" if our_end > opp_end else "behind"
                moves = [t.action for t in run if t.action]
                out.append({"kind": "matchup", "ours": sid(first.ours), "theirs": sid(first.theirs), "result": result,
                            "text": f"your {first.ours} vs their {first.theirs}: {len(run)} turn(s), {result} "
                                    f"(you {first.our_hp:.0%} -> {our_end:.0%}, they {first.opp_hp:.0%} -> {opp_end:.0%}); you played {', '.join(moves)}"})
                run = []
            if log is not None:
                run.append(log)
        return out

    def outcome_guess(self) -> str:
        """win or loss from the last state seen, for a runner that never says how the battle ended."""
        state = self.last_state
        if state is None:
            return "unknown"
        ours = sum(1 for m in state.team if not m.is_fainted)
        total = state.opponent_team_size or len(state.opponent_revealed_team)
        theirs = total - sum(1 for m in state.opponent_revealed_team if m.is_fainted)
        return "win" if ours > theirs else "loss" if ours < theirs else "unknown"

    def set_notes(self, battle_id: str) -> List[Dict[str, Any]]:
        notes = []
        for species, moves in self.opp_moves.items():
            if moves:
                notes.append({"kind": "set", "battle": battle_id, "species": sid(species), "moves": sorted(moves),
                              "item": self.opp_items.get(species), "ability": self.opp_abilities.get(species)})
        return notes


class NoteStore:
    """Append-only JSON lines under ``directory`` (created on the first write)."""

    def __init__(self, directory: str | Path):
        self.path = Path(directory) / "notes.jsonl"

    def add(self, notes: List[Dict[str, Any]]) -> None:
        if not notes:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            for note in notes:
                f.write(json.dumps(note) + "\n")

    def all(self) -> List[Dict[str, Any]]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        notes = []
        for line in lines:
            try:
                notes.append(json.loads(line))
            except ValueError:
                continue
        return notes

    def retrieve(self, state: BattleState, exclude_battle: str = "") -> List[str]:
        """Up to six lines about this opponent Pokémon and this matchup from earlier battles."""
        me, opp = state.active_pokemon, state.opponent_active
        if opp is None:
            return []
        theirs, ours = sid(opp.species), sid(me.species) if me is not None else ""
        notes = [n for n in self.all() if n.get("battle") != exclude_battle]
        lines: List[str] = []
        seen: Counter[str] = Counter()
        sets = [n for n in notes if n.get("kind") == "set" and n.get("species") == theirs]
        for n in sets:
            seen.update(n.get("moves", []))
        if sets:
            lines.append(f"Earlier battles ({len(sets)}): {opp.species} has had moves {', '.join(m for m, _ in seen.most_common(8))}.")
        matchups = [n for n in notes if n.get("kind") == "matchup" and n.get("theirs") == theirs]
        exact = [n for n in matchups if n.get("ours") == ours]
        for n in (exact or matchups)[-2:]:
            lines.append(f"Earlier: {n['text']}")
        lessons = [n for n in notes if n.get("kind") == "lesson" and theirs in n.get("species", [])]
        for n in lessons[-2:]:
            lines.append(f"Lesson ({'won' if n.get('won') else 'lost'} battle): {n['text']}")
        return lines[:6]
