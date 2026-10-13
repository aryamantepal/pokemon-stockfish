"""Daily Red game service: the browser's single source of truth for drafts, battles and odds.

Pure Python with no HTTP concerns (see ``arena.web`` for the server). Battles run on
``DeterministicEngine.step`` with ``HeuristicBot`` playing Champion Red, seeded from the
date and draft so the same inputs always replay the same battle.
"""

from __future__ import annotations

import copy
import datetime
import hashlib
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional

from agents.v0_heuristic.agent import HeuristicBot
from arena.daily_odds import calculate_daily_odds
from pkmn_engine.action import Action
from pkmn_engine.bosses import get_boss
from pkmn_engine.daily import generate_daily_draft_pool, validate_draft_selection
from pkmn_engine.deterministic import DeterministicEngine
from pkmn_engine.state import BattleField, BattleState, PokemonState

BOSS_ID = "red"
MAX_TURNS = 100
MAX_SESSIONS = 1000
ODDS_MATCHES = 50
SIDES = {"p1": "player", "p2": "red"}


class BattleNotFound(KeyError):
    pass


def parse_date(date_str: Optional[str]) -> str:
    """Validates a YYYY-MM-DD date (default: today) and returns it normalized."""
    if not date_str:
        return datetime.date.today().isoformat()
    if not isinstance(date_str, str):
        raise ValueError("'date' must be a YYYY-MM-DD string.")
    try:
        return datetime.date.fromisoformat(date_str.strip()).isoformat()
    except ValueError:
        raise ValueError(f"Invalid date '{date_str}', expected YYYY-MM-DD.") from None


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:8], 16)


def _display_name(mon: PokemonState, trainer: Optional[str]) -> str:
    # Boss mons are stored as "Red-Pikachu"; show them as "Red's Pikachu"
    if trainer and mon.species.startswith(f"{trainer}-"):
        return f"{trainer}'s {mon.species.split('-', 1)[1]}"
    return mon.species


def serialize_mon(mon: PokemonState, trainer: Optional[str] = None) -> Dict[str, Any]:
    return {
        "species": _display_name(mon, trainer),
        "types": list(mon.types),
        "level": mon.level,
        "item": mon.item,
        "stats": dict(mon.stats),
        "hp": mon.current_hp,
        "maxHp": mon.max_hp,
        "fainted": mon.is_fainted,
        "moves": [
            {"id": m.id, "name": m.name, "type": m.type, "power": m.base_power, "accuracy": m.accuracy, "category": m.category}
            for m in mon.moves
        ],
    }


@lru_cache(maxsize=64)
def _daily_odds(date_str: str) -> Dict[str, Any]:
    report = calculate_daily_odds(date_str, matches=ODDS_MATCHES)
    return {"winRate": report.win_rate, "difficulty": report.difficulty, "matches": report.matches}


@dataclass
class _Battle:
    id: str
    date: str
    engine: DeterministicEngine
    player: BattleState
    red: BattleState
    over: bool = False
    winner: Optional[str] = None  # "player", "red" or "draw"


class DailyRedService:
    """In-memory Daily Red sessions. Thread-safe; the oldest sessions are evicted past ``max_sessions``."""

    def __init__(self, max_sessions: int = MAX_SESSIONS):
        self.boss = get_boss(BOSS_ID)
        self.red_ai = HeuristicBot(name=self.boss.title)
        self.max_sessions = max_sessions
        self._battles: "OrderedDict[str, _Battle]" = OrderedDict()
        self._lock = threading.Lock()

    # ---- Daily puzzle -------------------------------------------------

    def get_daily(self, date_str: Optional[str] = None) -> Dict[str, Any]:
        date = parse_date(date_str)
        return {
            "date": date,
            "boss": {
                "id": self.boss.id,
                "trainer": self.boss.trainer,
                "title": self.boss.title,
                "avatar": self.boss.avatar,
                "location": self.boss.location,
                "team": [serialize_mon(m, self.boss.trainer) for m in self.boss.team],
            },
            "pool": [serialize_mon(m) for m in generate_daily_draft_pool(date, boss_id=BOSS_ID)],
            "odds": _daily_odds(date),
        }

    # ---- Battles ------------------------------------------------------

    def start_battle(self, date_str: Optional[str], draft: List[str]) -> Dict[str, Any]:
        date = parse_date(date_str)
        if not isinstance(draft, list) or not all(isinstance(s, str) for s in draft):
            raise ValueError("'draft' must be a list of species names.")
        team = validate_draft_selection(generate_daily_draft_pool(date, boss_id=BOSS_ID), draft)
        red_team = copy.deepcopy(self.boss.team)

        player = BattleState(
            battle_id="", turn_number=0, active_pokemon=team[0], team=team,
            opponent_active=red_team[0], opponent_revealed_team=[red_team[0]], field=BattleField(),
        )
        red = BattleState(
            battle_id="", turn_number=0, active_pokemon=red_team[0], team=red_team,
            opponent_active=team[0], opponent_revealed_team=[team[0]], field=BattleField(),
        )
        battle = _Battle(
            id=uuid.uuid4().hex,
            date=date,
            # Seed from the drafted set plus the lead, so click order beyond the lead doesn't matter
            engine=DeterministicEngine(seed=_seed(date, team[0].species.lower(), *sorted(m.species.lower() for m in team))),
            player=player,
            red=red,
        )
        player.battle_id = red.battle_id = battle.id

        with self._lock:
            self.red_ai.reset(battle.id)
            self._battles[battle.id] = battle
            while len(self._battles) > self.max_sessions:
                self._battles.popitem(last=False)
        return self._serialize(battle)

    def get_battle(self, battle_id: str) -> Dict[str, Any]:
        with self._lock:
            return self._serialize(self._get(battle_id))

    def act(self, battle_id: str, action: Dict[str, Any]) -> Dict[str, Any]:
        """Applies the player's action plus Red's reply; returns animation events and the new state."""
        with self._lock:
            battle = self._get(battle_id)
            if battle.over:
                raise ValueError("This battle is already over.")

            player_action = self._parse_action(battle, action)

            if battle.player.force_switch:
                # Replacing a fainted Pokémon is a free action: Red doesn't move
                target = next(m for m in battle.player.team if m.species.lower() == player_action.choice)
                battle.player.active_pokemon = target
                battle.player.force_switch = False
                self._sync_views(battle)
                event = self._ui_event(battle, {"type": "switch", "side": "p1", "species": target.species})
                return {"events": [event], "state": self._serialize(battle)}

            red_action = self.red_ai.choose_action(self._red_view(battle))

            result = battle.engine.step(battle.player, battle.red, player_action, red_action)
            battle.player, battle.red = result.state1, result.state2
            events = [self._ui_event(battle, d) for d in result.details]

            if result.is_game_over:
                battle.over = True
                battle.winner = SIDES.get(result.winner or "", "draw")
            else:
                events += self._replace_fainted(battle)
                if battle.player.turn_number >= MAX_TURNS:
                    self._end_on_turn_limit(battle)

            self._sync_views(battle)
            return {"events": events, "state": self._serialize(battle)}

    # ---- Internals ----------------------------------------------------

    def _get(self, battle_id: str) -> _Battle:
        battle = self._battles.get(battle_id)
        if battle is None:
            raise BattleNotFound(battle_id)
        return battle

    def _parse_action(self, battle: _Battle, action: Dict[str, Any]) -> Action:
        if not isinstance(action, dict):
            raise ValueError("Action must be an object.")
        kind = action.get("type")
        if kind == "move":
            candidate = Action.create_move(str(action.get("id", "")))
        elif kind == "switch":
            index = action.get("index")
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(battle.player.team):
                raise ValueError("Switch 'index' must be a valid team slot.")
            candidate = Action.create_switch(battle.player.team[index].species)
        else:
            raise ValueError("Action 'type' must be 'move' or 'switch'.")

        if candidate not in battle.player.get_legal_actions():
            raise ValueError(f"Illegal action: {action}")
        return candidate

    def _red_view(self, battle: _Battle) -> BattleState:
        view = copy.deepcopy(battle.red)
        view.opponent_active = copy.deepcopy(battle.player.active_pokemon)
        return view

    def _sync_views(self, battle: _Battle) -> None:
        """Keeps each side's view of the opponent pointing at the opponent's live Pokémon."""
        p, r = battle.player, battle.red
        p.opponent_active, r.opponent_active = r.active_pokemon, p.active_pokemon
        for view, active in ((p, r.active_pokemon), (r, p.active_pokemon)):
            seen = {m.species for m in view.opponent_revealed_team} | {active.species}
            source = r.team if view is p else p.team
            view.opponent_revealed_team = [m for m in source if m.species in seen]

    def _replace_fainted(self, battle: _Battle) -> List[Dict[str, Any]]:
        """Red picks its replacement with its AI; a fainted player Pokémon waits for the player's switch."""
        events = []
        if battle.red.active_pokemon.is_fainted:
            view = self._red_view(battle)
            view.force_switch = True
            choice = self.red_ai.choose_action(view)
            target = next(
                (m for m in battle.red.team if not m.is_fainted and m.species.lower() == choice.choice),
                next(m for m in battle.red.team if not m.is_fainted),
            )
            battle.red.active_pokemon = target
            battle.red.force_switch = False
            events.append(self._ui_event(battle, {"type": "switch", "side": "p2", "species": target.species}))

        battle.player.force_switch = battle.player.active_pokemon.is_fainted
        return events

    def _end_on_turn_limit(self, battle: _Battle) -> None:
        # Same rule as the arena sim: fewer faints wins at the turn limit
        p_down = sum(m.is_fainted for m in battle.player.team)
        r_down = sum(m.is_fainted for m in battle.red.team)
        battle.over = True
        battle.winner = "player" if p_down < r_down else "red" if r_down < p_down else "draw"

    def _team_index(self, battle: _Battle, side: str, species: str) -> int:
        team = (battle.player if side == "p1" else battle.red).team
        return next(i for i, m in enumerate(team) if m.species == species)

    def _ui_event(self, battle: _Battle, detail: Dict[str, Any]) -> Dict[str, Any]:
        """Maps engine sides (p1/p2) and species ids to the UI's player/red sides and team slots."""
        side = detail["side"]
        trainer = self.boss.trainer if side == "p2" else None
        team = (battle.player if side == "p1" else battle.red).team
        index = self._team_index(battle, side, detail["species"])
        event = {
            "type": detail["type"],
            "side": SIDES[side],
            "index": index,
            "species": _display_name(team[index], trainer),
        }
        if detail["type"] == "tera":
            event["teraType"] = detail["tera_type"]
        if detail["type"] in ("move", "miss"):
            event["move"] = detail["move"]
        if detail["type"] == "move":
            event.update(
                target=SIDES[detail["target"]],
                damage=detail["damage"],
                multiplier=detail["multiplier"],
                hp=detail["hp"],
                maxHp=detail["max_hp"],
                status=detail["category"] == "status",
            )
        return event

    def _serialize(self, battle: _Battle) -> Dict[str, Any]:
        p, r = battle.player, battle.red
        legal = [] if battle.over else p.get_legal_actions()
        return {
            "battleId": battle.id,
            "date": battle.date,
            "turn": p.turn_number + 1,
            "over": battle.over,
            "winner": battle.winner,
            "mustSwitch": not battle.over and battle.player.force_switch,
            "player": {"active": p.team.index(p.active_pokemon), "team": [serialize_mon(m) for m in p.team]},
            "red": {
                "active": r.team.index(r.active_pokemon),
                "team": [serialize_mon(m, self.boss.trainer) for m in r.team],
            },
            "legal": {
                "moves": sorted({a.choice for a in legal if a.is_move and not a.terastallize}),
                "switches": [i for i, m in enumerate(p.team) if Action.create_switch(m.species) in legal],
            },
        }
