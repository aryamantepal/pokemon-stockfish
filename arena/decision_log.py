"""An opt-in log of every decision an agent makes in the local runner, for behaviour cloning (#171).

    python -m arena.run --engine local --challenger v1-search --benchmark v0-heuristic --matches 100 \\
        --seed 1 --log-decisions data/decisions/mewtwo-alakazam --log-sides both

It is off by default. With no ``--log-decisions`` the runner never imports this module and never builds a row.

Each worker process writes its own shard, ``<dir>/<run>-<pid>.jsonl.gz``: gzip'd JSON lines, one per decision.
A battle's lines are written together when it ends, so every line carries the outcome. A battle the runner drops
(it stalled, or failed inside the runner) writes nothing. Each battle is its own gzip member, so a worker killed
mid-write loses at most the battle it was writing, and ``read_decisions`` keeps everything before it.

The fields of a line:

- ``schema``: 1.
- ``run``: the id of the ``arena.run`` invocation, shared by its workers. ``(run, battle_id)`` names one battle, and
  both sides of a battle share it, so a train/validation split by that key never splits a battle.
- ``battle_id``, ``index``: the runner's battle id and the battle's 0-based index in the run.
- ``seed``: the run's ``--seed`` (None when unseeded). ``sim_seed`` and ``player_seeds`` are the battle's Showdown
  PRNG seed and each side's team seed (p1 first), four 16-bit words each: they replay the teams and rolls.
- ``format``: the battle format.
- ``side``: ``challenger`` or ``benchmark``. ``role``: ``p1`` or ``p2``. ``agent`` and ``opponent``: the names.
- ``turn``: the state's turn number. ``state``: the ``BattleState`` the agent saw (``state_to_dict``).
- ``legal``: ``state.get_legal_actions()``, each action as ``[type, choice, terastallize]``.
- ``chosen``: the action the agent returned, in the same form, and ``own``: True when it was played as chosen. When
  ``own`` is False a random legal move was played instead, and ``chosen`` is either the agent's illegal action or,
  after a missed deadline, an exception or no action, that random move. A dataset leaves those lines out.
- ``outcome``: ``win``, ``loss`` or ``draw`` for this side. ``turns``: the battle's last turn.
- ``fallbacks``: each seat's fast-sim fallback decisions in the battle by reason, ``{"challenger": {...},
  "benchmark": {...}}`` (the per-battle record's ``*_fallback_reasons``); an empty dict is a clean seat. Missing from
  lines written before #198's generator.
- ``search``: only for an agent with ``last_search`` set after the decision (``agents/arceus_traced``), and only when
  ``own`` is True: the agent's root search values for the decision (``agents.pokechamp_nollm.agent.search_record``).
"""

from __future__ import annotations

import dataclasses
import gzip
import json
import logging
import os
import secrets
import time
import zlib
from pathlib import Path
from typing import IO, Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Union

from pkmn_engine.action import Action, ActionType
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

logger = logging.getLogger(__name__)

SCHEMA = 1
SIDES = ("challenger", "benchmark")
SHARD_SUFFIX = ".jsonl.gz"

PathLike = Union[str, Path]

_MON_FIELDS = tuple(f.name for f in dataclasses.fields(PokemonState) if f.name not in ("speed_obs", "item_rules", "damage_obs"))  # agent evidence, never from poke-env
_MOVE_FIELDS = tuple(f.name for f in dataclasses.fields(MoveInfo))


def new_run_id() -> str:
    """A run id that sorts by start time and does not repeat: ``20261206T183000-1a2b3c``."""
    return time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)


def action_to_json(action: Action) -> List[Any]:
    return [action.type.value, action.choice, action.terastallize]


def action_from_json(data: Sequence[Any]) -> Action:
    return Action(ActionType(data[0]), str(data[1]), bool(data[2]))


def _mon_to_dict(mon: PokemonState) -> Dict[str, Any]:
    d: Dict[str, Any] = {name: getattr(mon, name) for name in _MON_FIELDS}
    d["types"] = list(mon.types)
    d["stats"] = dict(mon.stats)
    d["boosts"] = dict(mon.boosts)
    d["moves"] = [{name: getattr(m, name) for name in _MOVE_FIELDS} for m in mon.moves]
    return d


def _mon_from_dict(d: Mapping[str, Any]) -> PokemonState:
    kwargs = {name: d[name] for name in _MON_FIELDS if name in d}
    kwargs["types"] = tuple(d["types"])
    kwargs["stats"] = dict(d["stats"])
    kwargs["boosts"] = dict(d["boosts"])
    kwargs["moves"] = [MoveInfo(**{k: m[k] for k in _MOVE_FIELDS if k in m}) for m in d["moves"]]
    return PokemonState(**kwargs)


def _ref(mon: Optional[PokemonState], mons: List[PokemonState]) -> Any:
    """Where ``mon`` sits in ``mons`` (by identity, the aliasing a state keeps), else the Pokémon itself, else None."""
    if mon is None:
        return None
    for i, other in enumerate(mons):
        if other is mon:
            return i
    return _mon_to_dict(mon)


def _deref(ref: Any, mons: List[PokemonState]) -> Optional[PokemonState]:
    if ref is None:
        return None
    if isinstance(ref, int):
        return mons[ref]
    return _mon_from_dict(ref)


def state_to_dict(state: BattleState) -> Dict[str, Any]:
    """Everything ``state_from_dict`` needs to rebuild ``state``, as JSON-ready values.

    The active Pokémon on each side is stored as its index in its team, so the rebuilt state keeps the aliasing
    ``BattleState.from_poke_env`` sets up (``active_pokemon`` is one of ``team``)."""
    f = state.field
    out: Dict[str, Any] = {
        "battle_id": state.battle_id,
        "turn_number": state.turn_number,
        "team": [_mon_to_dict(p) for p in state.team],
        "active": _ref(state.active_pokemon, state.team),
        "opponent_revealed_team": [_mon_to_dict(p) for p in state.opponent_revealed_team],
        "opponent_active": _ref(state.opponent_active, state.opponent_revealed_team),
        "field": {
            "weather": f.weather, "terrain": f.terrain,
            "side_conditions": dict(f.side_conditions), "opponent_side_conditions": dict(f.opponent_side_conditions),
        },
        "can_terastallize": state.can_terastallize,
        "force_switch": state.force_switch,
        "opponent_team_size": state.opponent_team_size,
        "available_actions": None if state.available_actions is None else [action_to_json(a) for a in state.available_actions],
        "available_actions_key": None if state.available_actions_key is None else list(state.available_actions_key),
        "last_turn_moves": [list(m) for m in state.last_turn_moves],
        "trick_room": state.trick_room,
    }
    if state.last_turn_events:  # absent from older logs, so a state without events writes the old form
        out["last_turn_events"] = [list(e) for e in state.last_turn_events]
    return out


def state_from_dict(d: Mapping[str, Any]) -> BattleState:
    """The ``BattleState`` ``state_to_dict`` stored: equal to the original, with the same aliasing."""
    team = [_mon_from_dict(p) for p in d["team"]]
    revealed = [_mon_from_dict(p) for p in d["opponent_revealed_team"]]
    f = d["field"]
    available = d.get("available_actions")
    key = d.get("available_actions_key")
    return BattleState(
        battle_id=d["battle_id"],
        turn_number=d["turn_number"],
        active_pokemon=_deref(d["active"], team),
        team=team,
        opponent_active=_deref(d["opponent_active"], revealed),
        opponent_revealed_team=revealed,
        field=BattleField(f["weather"], f["terrain"], dict(f["side_conditions"]), dict(f["opponent_side_conditions"])),
        can_terastallize=d["can_terastallize"],
        force_switch=d["force_switch"],
        opponent_team_size=d.get("opponent_team_size"),
        available_actions=None if available is None else [action_from_json(a) for a in available],
        available_actions_key=None if key is None else tuple(key),
        last_turn_moves=tuple((str(m[0]), str(m[1]), str(m[2])) for m in d.get("last_turn_moves", ())),
        last_turn_events=tuple(tuple(str(p) for p in e) for e in d.get("last_turn_events", ())),
        trick_room=bool(d.get("trick_room", False)),
    )


def decision_row(state: BattleState, chosen: Optional[Action], own: bool,
                 search: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The per-decision fields of a line; ``DecisionLog.write_battle`` adds the battle's."""
    row: Dict[str, Any] = {
        "turn": state.turn_number,
        "state": state_to_dict(state),
        "legal": [action_to_json(a) for a in state.get_legal_actions()],
        "chosen": None if chosen is None else action_to_json(chosen),
        "own": own,
    }
    if search is not None:
        row["search"] = dict(search)
    return row


class DecisionLog:
    """Writes the decisions of the chosen sides to this process's shard in ``directory``."""

    def __init__(self, directory: PathLike, run: str, sides: Sequence[str] = ("challenger",)):
        unknown = set(sides) - set(SIDES)
        if unknown:
            raise ValueError(f"unknown sides {sorted(unknown)}: use {SIDES}")
        self.directory = Path(directory)
        self.run = run
        self.sides = tuple(sides)
        self.path = self.directory / f"{run}-{os.getpid()}{SHARD_SUFFIX}"
        self.rows_written = 0

    def logs(self, side: str) -> bool:
        return side in self.sides

    def write_battle(self, rows: Sequence[Mapping[str, Any]], battle: Mapping[str, Any]) -> None:
        """Appends one battle's decisions. ``battle`` holds the fields every line of the battle shares."""
        if not rows:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        head = {"schema": SCHEMA, "run": self.run, **battle}
        text = "".join(json.dumps({**head, **row}, separators=(",", ":")) + "\n" for row in rows)
        with gzip.open(self.path, "at", encoding="utf-8") as f:
            f.write(text)
        self.rows_written += len(rows)


def shard_paths(paths: Iterable[PathLike]) -> List[Path]:
    """The decision files named by ``paths``: a directory stands for every ``*.jsonl.gz`` and ``*.jsonl`` in it."""
    out: List[Path] = []
    for path in map(Path, paths):
        if path.is_dir():
            out.extend(sorted(p for p in path.iterdir() if p.name.endswith((SHARD_SUFFIX, ".jsonl"))))
        else:
            out.append(path)
    return out


def _open_text(path: Path) -> IO[str]:
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return open(path, encoding="utf-8")


def read_decisions(paths: Iterable[PathLike]) -> Iterator[Dict[str, Any]]:
    """Every line of the decision files or directories in ``paths``, in file order.

    A shard cut short (its worker was killed mid-write) yields the lines before the cut and logs a warning."""
    for path in shard_paths(paths):
        try:
            with _open_text(path) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except ValueError:
                        logger.warning("%s: skipped a line that is not JSON (cut short?)", path)
        except (EOFError, gzip.BadGzipFile, zlib.error) as e:
            logger.warning("%s ends early (%s); kept the lines before it", path, e)
