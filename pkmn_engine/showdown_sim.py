"""Lookahead on Pokémon Showdown's own simulator (#44, #69).

``ShowdownSimEngine.step`` has the same contract as ``DeterministicEngine.step`` but
plays the turn on Showdown's sim in a persistent Node subprocess (``showdown_sim.js``),
using the checkout from ``scripts/setup_showdown.sh``. Each step plays on a fresh
``Battle`` built from the two views (the pairs of one ``step_many`` call play on copies of
one built battle, which give the same results as a build each):

- Whatever a ``BattleState`` knows is used as is: species, level, stats, HP, status
  (sleep turns, Toxic stage), the active's boosts, how many turns it has been out (Fake Out
  and First Impression) and its Protect streak, Tera, moves and PP, item and ability,
  weather, terrain and side conditions (all read from ``s1``).
- What it doesn't know (an opponent's item ``"unknown_item"``, a missing ability or Tera
  type, unrevealed moves) is filled from a seeded gen9 random-battle set for the species that
  agrees with what is known: it holds every known move and the known item, ability and Tera type.
  An item, ability or Tera type that a ``sample_sets`` draw picked is kept but is no evidence. Only the
  roles of Showdown's random-battle table that fit are drawn from; with a known Tera type each is
  weighted by 1/(its number of Tera types), as Showdown draws them. When no draw fits (Showdown's
  table lacks the move, ability or item, as after Trick or Mimic), the item is dropped as evidence
  first, then the ability, then the Tera type, and the known values stay in the set as revealed.
  A Pokémon with ``speed_obs`` (who moved first in earlier turns, ``speed_evidence.py``) is drawn from the sets
  whose speed, with their item and ability, explains every order; when none does, the orders are dropped first.
  ``sampler_stats`` counts how often each case happens.
- Lost: volatiles (Substitute, Choice lock, Encore, confusion, Leech Seed...), turns left
  on weather, terrain and screens, unrevealed
  opponent bench Pokémon (a side's team is only what its view lists). Their number is
  kept: a side whose listed Pokémon have all fainted but which has some we haven't seen
  (``opponent_team_size``) has not lost, so the step reports no winner.

A forced switch is played as a switch-in only, with no turn. A mid-turn switch (U-turn,
Eject Button) takes Showdown's default replacement so the turn can finish.

A choice Showdown rejects (a move the Pokémon doesn't have, such as SearchBot's ``guessfire``
stand-ins, or an ``unrevealedK`` past the sampled set) is replaced by Showdown's default choice.
``ShowdownStepResult.defaulted`` says which sides that happened to.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Dict, Generator, List, Optional, Sequence, Tuple

from pkmn_engine.action import Action
from pkmn_engine.deterministic import StepResult, battle_winner, link_views
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState, clone_state

SHOWDOWN_DIR = Path(os.environ.get("SHOWDOWN_DIR", Path(__file__).resolve().parent.parent / ".showdown"))
HELPER = Path(__file__).with_name("showdown_sim.js")


def available() -> bool:
    """Node is on the PATH and Showdown is installed and built."""
    return shutil.which("node") is not None and (SHOWDOWN_DIR / "dist" / "sim" / "battle.js").exists()


@dataclass
class ShowdownStepResult(StepResult):
    first: Optional[str] = None  # "p1" or "p2", the side that moved (or couldn't) first
    defaulted: Tuple[bool, bool] = (False, False)  # per side: its choice was rejected and Showdown's default played


@dataclass
class SampledSet:
    moves: List[MoveInfo]  # the moves the Pokémon's view doesn't list
    item: str  # "" for none
    ability: Optional[str] = None  # an id, as views hold it
    tera_type: Optional[str] = None  # lowercase, as views hold it


def _sampled(s: Dict[str, Any]) -> SampledSet:
    return SampledSet([MoveInfo(
        id=m["id"], name=m["name"], type=m["type"], base_power=m["basePower"], accuracy=m["accuracy"],
        category=m["category"], current_pp=m["pp"], max_pp=m["pp"], priority=m["priority"],
        status=m["status"], status_chance=m["statusChance"], sampled=True,
    ) for m in s["moves"]], s["item"], s["ability"] or None, s["teraType"] or None)


def _mon(mon: PokemonState) -> Dict[str, Any]:
    return {
        "species": mon.species,
        "level": mon.level,
        "hp": max(0, mon.current_hp),
        "maxhp": mon.max_hp,
        "stats": mon.stats,
        "status": None if mon.status == "fnt" else mon.status,
        "statusTurns": mon.status_turns,
        "boosts": mon.boosts,
        "activeTurns": mon.active_turns,
        "protectCounter": mon.protect_counter,
        "terastallized": mon.terastallized,
        "teraType": mon.tera_type,
        "moves": [{"id": m.id, "pp": m.current_pp} for m in mon.moves],
        "ability": mon.ability,
        "item": None if mon.item == "unknown_item" else mon.item or "",  # None means sample one
        "itemSampled": mon.item_sampled,  # an item an earlier draw picked: kept, but no evidence about the set
        "abilitySampled": mon.ability_sampled,  # the same for the ability and Tera type
        "teraSampled": mon.tera_sampled,
        "speedObs": [{"ours": o.ours, "theirs": o.theirs, "weather": o.weather, "terrain": o.terrain, "oppFirst": o.opp_first}
                     for o in mon.speed_obs],  # move orders the set has to explain (speed_evidence.py)
        "itemRules": [r.to_json() for r in mon.item_rules],  # items it does not hold, and hits its set has to explain (set_beliefs.py)
        "damageObs": [o.to_json() for o in mon.damage_obs],
    }


def _name(value: str) -> str:
    return value  # the sim looks items, abilities and types up by id as well as by name


def _playable(s1: BattleState, s2: BattleState) -> bool:
    """Both sides have a Pokémon left that we know of. When one has none (its next one is unrevealed), there is no
    turn to play."""
    return all(any(not m.is_fainted for m in s.team) for s in (s1, s2))


def _position(s1: BattleState, s2: BattleState) -> Dict[str, Any]:
    """The field and both sides of a step request (read from ``s1``'s field)."""
    field = s1.field
    return {
        "field": {"weather": field.weather, "terrain": field.terrain},
        "sides": [_side(s1, field.side_conditions), _side(s2, field.opponent_side_conditions)],
    }


def _side(state: BattleState, conditions: Dict[str, int]) -> Dict[str, Any]:
    return {
        "team": [_mon(m) for m in state.team],
        "active": next((i for i, m in enumerate(state.team) if m is state.active_pokemon), 0),
        "canTera": state.can_terastallize,
        "forceSwitch": state.force_switch,
        "conditions": conditions,
    }


def _choice(state: BattleState, action: Action) -> Dict[str, Any]:
    if action.is_switch:
        return {"switch": next((i for i, m in enumerate(state.team) if m.species.lower() == action.choice), 0)}
    return {"move": action.choice, "tera": action.terastallize}


def _apply(state: BattleState, side: Dict[str, Any], field: BattleField) -> None:
    """Writes Showdown's side of the result onto (a copy of) the view it came from."""
    for mon, p in zip(state.team, side["team"]):
        mon.current_hp = round(p["hp"] / p["maxhp"] * mon.max_hp) if p["maxhp"] else 0
        mon.status = p["status"]
        mon.status_turns = p["statusTurns"]
        mon.boosts = dict(p["boosts"])
        mon.active_turns = p["activeTurns"]
        mon.protect_counter = p["protectCounter"]
        mon.terastallized = p["terastallized"]
        for m in mon.moves:
            m.current_pp = p["pp"].get(m.id, m.current_pp)
    state.active_pokemon = state.team[side["active"]]
    state.force_switch = side["forceSwitch"]
    state.field = field


def _failure(pipe: Optional[IO[str]], e: Exception) -> str:
    """The error for a read or write that failed. A pipe ``kill`` closed means the process exited, even when the call
    reached the pipe only after ``kill`` closed it."""
    if pipe is not None and pipe.closed:
        return "the Showdown sim process exited"
    return f"the Showdown sim process failed: {e!r}"


class ShowdownSimEngine:
    """Seeded turn transitions on Showdown's simulator. Close it (or use ``with``) to stop Node.

    A move choice ``unrevealedK`` (K = 1..4) plays the Kth move of the active's sampled set that
    the view doesn't list, so a searcher can reply with moves it hasn't seen. ``sample_sets``
    names such moves instead, so a searcher can show them and choose them by name.
    """

    fills_hidden_info = True  # samples unknown sets itself: callers needn't guess moves

    def __init__(self, seed: Optional[int] = None, workers: int = 1):
        """``workers`` Node processes share each ``step_many`` call's pairs. Each pair plays its own battle
        from the request's seed, and the sets are sampled once per request from that seed, so the results
        are the same for any number of workers; only the wall time changes."""
        if not available():
            raise RuntimeError(f"needs node and a built Showdown in {SHOWDOWN_DIR} (scripts/setup_showdown.sh)")
        if workers < 1:
            raise ValueError(f"workers must be at least 1, got {workers}")
        self.rng = random.Random(seed)
        self.procs = [subprocess.Popen(
            ["node", str(HELPER), str(SHOWDOWN_DIR)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
        ) for _ in range(workers)]
        self.proc = self.procs[0]
        self._locks = [threading.Lock() for _ in self.procs]  # one request at a time per pipe (agents can run in threads)
        self._lock = self._locks[0]
        self._sent_at: List[Optional[float]] = [None] * workers  # per process: when its unanswered request was sent
        self._answered = [False] * workers  # per process: it has answered once (its first request also waits for Node to load Showdown)
        self._pool = ThreadPoolExecutor(max_workers=workers - 1) if workers > 1 else None

    def step(self, s1: BattleState, s2: BattleState, action1: Action, action2: Action) -> ShowdownStepResult:
        """Executes a single simultaneous turn. Does not mutate s1 or s2; returns new copies."""
        return self.step_many(s1, s2, [(action1, action2)])[0]

    def step_many(
        self, s1: BattleState, s2: BattleState, pairs: Sequence[Tuple[Action, Action]], *, seed: Optional[int] = None,
    ) -> List[ShowdownStepResult]:
        """``step`` for several action pairs from the same position in one round trip. The pairs
        share one seed (same sampled sets and rolls), so they differ only by the actions.
        ``seed`` reuses that draw, so a search can split one sample across several calls."""
        if not _playable(s1, s2):
            return [ShowdownStepResult(state1=clone_state(s1), state2=clone_state(s2), winner=None) for _ in pairs]
        base = {"seed": self.rng.getrandbits(31) if seed is None else seed & 0x7fffffff, **_position(s1, s2)}
        chunks = self._chunks([[_choice(s1, a1), _choice(s2, a2)] for a1, a2 in pairs])
        if len(chunks) > 1:  # contiguous chunks, one per process, all with the same seed
            futures = [self._pool.submit(self._send, {**base, "pairs": chunk}, k) for k, chunk in enumerate(chunks[1:], 1)]
            replies = [self._send({**base, "pairs": chunks[0]}, 0)] + [f.result() for f in futures]
            raw = [r for reply in replies for r in reply.get("results", ())]
        else:
            raw = self._send({**base, "pairs": chunks[0]}).get("results", ())
        return self._results(s1, s2, raw, len(pairs))

    def step_rounds(
        self, jobs: Sequence[Tuple[BattleState, BattleState, Sequence[Tuple[Action, Action]], int]],
        time_limit: Optional[float] = None,
    ) -> Generator[List[ShowdownStepResult], None, None]:
        """``step_many`` for several positions, several rounds each, in one request: a generator of one result list per
        round, job by job. A job is ``(s1, s2, pairs, rounds)``. The results are those of one ``step_many(s1, s2,
        pairs)`` call per round in this order: the seeds come from the engine's stream in the same order.

        Every process gets the whole request and plays its share of each job's pairs (as ``step_many`` splits them),
        writing each round out as soon as it is played. So the caller works on one round while the processes play the
        next, and there is one round trip instead of one per round. No other call can use the engine until the
        generator is finished or closed.

        After ``time_limit`` seconds the processes skip the rounds not yet started, and reading a skipped round raises
        ``TimeoutError``. Closing the generator early reads the replies still owed (the rounds already started are
        played out), so the engine is ready for the next call. A process that fails a round skips the rest of the
        request, and reading that round raises ``RuntimeError``."""
        plan = []  # (s1, s2, pairs, rounds, playable) per job
        sent = []  # the playable jobs' positions, seeds and choices
        for s1, s2, pairs, rounds in jobs:
            playable = _playable(s1, s2)
            plan.append((s1, s2, len(pairs), rounds, playable))
            if playable:
                seeds = [self.rng.getrandbits(31) for _ in range(rounds)]
                choices = [[_choice(s1, a1), _choice(s2, a2)] for a1, a2 in pairs]
                sent.append((_position(s1, s2), seeds, self._chunks(choices)))
        procs = range(len(self.procs)) if sent else range(0)
        lines = sum(len(seeds) for _, seeds, _ in sent)  # the replies each process owes
        ms = None if time_limit is None else max(0.0, time_limit) * 1000
        owed = [0] * len(self.procs)
        locked = []
        try:
            for k in procs:
                self._locks[k].acquire()
                locked.append(k)
            for k in procs:
                share = [{**position, "seeds": seeds, "pairs": chunks[k] if k < len(chunks) else []}
                         for position, seeds, chunks in sent]
                self._write(k, {"ms": ms, "rounds": share})
                owed[k] = lines
            for s1, s2, n, rounds, playable in plan:
                for _ in range(rounds):
                    if not playable:  # as in step_many: no turn to play, and no seed drawn
                        yield [ShowdownStepResult(state1=clone_state(s1), state2=clone_state(s2), winner=None)
                               for _ in range(n)]
                        continue
                    raw = []
                    for k in procs:
                        reply = self._read(k)
                        owed[k] -= 1
                        if "error" in reply:
                            raise RuntimeError(reply["error"])
                        if reply.get("skipped"):
                            raise TimeoutError("the Showdown sim skipped a round: its time limit had passed")
                        raw += reply.get("results", ())
                    yield self._results(s1, s2, raw, n)
        finally:
            for k in locked:
                try:
                    while owed[k] > 0:  # so the next request reads its own replies
                        owed[k] -= 1
                        self._read(k)
                except RuntimeError:
                    pass  # the process died: nothing more to read
                self._sent_at[k] = None
                self._locks[k].release()

    def _chunks(self, choices: List[Any]) -> List[List[Any]]:
        """The pairs' choices in contiguous chunks, one per process that gets any (one empty chunk for no pairs)."""
        n = max(1, min(len(self.procs), len(choices)))
        size = max(1, -(-len(choices) // n))
        return [choices[k:k + size] for k in range(0, len(choices), size)] or [[]]

    def _results(
        self, s1: BattleState, s2: BattleState, raw: Sequence[Dict[str, Any]], n: int,
    ) -> List[ShowdownStepResult]:
        """Node's ``n`` results for a request from ``s1`` and ``s2``, written onto copies of them."""
        if len(raw) != n:
            raise RuntimeError("the Showdown sim returned the wrong number of results")
        results = []
        for r in raw:
            st1, st2 = clone_state(s1, opponent=False), clone_state(s2, opponent=False)  # link_views replaces the opponent fields
            sides = r["sides"]
            _apply(st1, sides[0], BattleField(r["weather"], r["terrain"], sides[0]["conditions"], sides[1]["conditions"]))
            _apply(st2, sides[1], BattleField(r["weather"], r["terrain"], sides[1]["conditions"], sides[0]["conditions"]))
            link_views(st1, st2, copy_unseen=True)
            st1.turn_number = st2.turn_number = max(s1.turn_number, s2.turn_number) + 1
            # Showdown ends the battle once a side's listed team is gone, but that side may have Pokémon we haven't seen
            winner = battle_winner(st1, st2) if r["winner"] else None
            results.append(ShowdownStepResult(state1=st1, state2=st2, winner=winner, first=r["first"],
                                              defaulted=tuple(r["defaulted"])))
        return results

    def sample_sets(self, mons: Sequence[PokemonState], kind: str = "sample") -> List[SampledSet]:
        """For each Pokémon, one gen9 random-battle set sampled the way ``step`` samples one
        (one that agrees with the listed moves, ability, Tera type and revealed item). ``moves`` are the ones it doesn't list, with
        ``sampled=True`` and full PP. Write them, the item, ability and Tera type into a view (with
        ``item_sampled``, ``ability_sampled``, ``tera_sampled``) and ``step`` plays this set: its move
        choices are exactly these moves, and the item, ability and Tera type can't change between steps."""
        reply = self._send({"seed": self.rng.getrandbits(31), "sample": [_mon(m) for m in mons], "kind": kind})
        if len(reply.get("sets", ())) != len(mons):
            raise RuntimeError("the Showdown sim returned the wrong number of sampled sets")
        return [_sampled(s) for s in reply["sets"]]

    def sample_sets_in_role(
        self, mons: Sequence[PokemonState], truths: Sequence[Dict[str, Any]],
    ) -> Tuple[List[Optional[SampledSet]], List[int]]:
        """``sample_sets`` with the role known, for auditing the sampler (#198). ``truths[i]`` is Pokémon i's true set,
        ``{"moves": [ids], "ability": id, "teraType": id}``; its set is drawn only from the roles of the species whose move
        pool, abilities and Tera types hold it. Returns the sets (``None`` where no role fits or the species has no table)
        and, for each, the number of roles that fit."""
        reply = self._send({"seed": self.rng.getrandbits(31),
                            "sampleWithRole": [{"mon": _mon(m), "truth": t} for m, t in zip(mons, truths)]})
        if len(reply.get("sets", ())) != len(mons):
            raise RuntimeError("the Showdown sim returned the wrong number of sampled sets")
        return [None if s is None else _sampled(s) for s in reply["sets"]], list(reply["fits"])

    def damage_fits(self, obs: Any, candidates: Sequence[Dict[str, str]]) -> List[bool]:
        """For each candidate ``{"item", "ability", "teraType"}`` (names or ids), whether it can explain the hit ``obs``
        (a ``set_beliefs.DamageObs``) on Showdown's damage code. For tests and audits."""
        names = [{k: _name(v) for k, v in c.items()} for c in candidates]
        reply = self._send({"seed": 1, "damageCheck": {"obs": obs.to_json(), "candidates": names}})
        return [bool(x) for x in reply["fits"]]

    def damage_range(self, obs: Any, candidate: Dict[str, str]) -> Tuple[int, int, int]:
        """The least and most damage and the defender's max HP that Showdown's damage code gives ``candidate`` for ``obs``."""
        r = self._send({"seed": 1, "damageRange": {"obs": obs.to_json(), "set": {k: _name(v) for k, v in candidate.items()}}})["range"]
        return int(r["mn"]), int(r["mx"]), int(r["maxhp"])

    def species_priors(self, species: Sequence[str], draws: int = 400) -> List[Optional[Dict[str, Any]]]:
        """For each species, the most common item, ability and Tera type (ids), and its moves by frequency, over ``draws``
        unconditioned random-battle draws; ``None`` for a species with no table. A baseline for ``sample_sets`` (#198)."""
        reply = self._send({"seed": self.rng.getrandbits(31), "prior": list(species), "draws": draws})
        return list(reply["priors"])

    def sampler_stats(self, reset: bool = False) -> Dict[str, Dict[str, int]]:
        """How the sets drawn so far fit what was revealed, per request kind (``sample``: ``sample_sets``;
        ``step``: the sets ``step`` fills in). ``draws`` counts Pokémon given a draw. Each is one of ``free``
        (nothing revealed), ``matched`` (all revealed moves, the ability, Tera type and item agree), ``composed``
        (agree, but no draw held every revealed move, so those moves were added), ``relaxed1`` (no set had the
        revealed item: dropped), ``relaxed2`` (also the ability), ``relaxed3`` (also the Tera type) or ``noData``
        (no random-battle table for the species). ``unexplainedMoves`` counts revealed moves no role of the species has.
        ``speedSeen`` counts draws for a Pokémon with speed evidence, ``speedFiltered`` those where a set explaining it was found."""
        total: Dict[str, Dict[str, int]] = {}
        for k in range(len(self.procs)):  # each worker process keeps its own counts
            for kind, counts in self._send({"counters": True, "reset": reset}, k)["counters"].items():
                into = total.setdefault(kind, {})
                for key, n in counts.items():
                    into[key] = into.get(key, 0) + n
        return total

    def _send(self, request: Dict[str, Any], k: int = 0) -> Dict[str, Any]:
        with self._locks[k]:
            try:
                self._write(k, request)
                reply = self._read(k)
            finally:
                self._sent_at[k] = None
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply

    def _write(self, k: int, request: Dict[str, Any]) -> None:
        """Sends ``request`` to process ``k``, for a caller holding its lock."""
        self._sent_at[k] = time.monotonic()
        stdin = self.procs[k].stdin
        try:
            if stdin is None:
                raise OSError("no pipe to the process")
            stdin.write(json.dumps(request) + "\n")
            stdin.flush()
        except (OSError, ValueError) as e:  # a dead process (broken pipe)
            raise RuntimeError(_failure(stdin, e)) from e

    def _read(self, k: int) -> Dict[str, Any]:
        """The next reply from process ``k``, for a caller holding its lock."""
        stdout = self.procs[k].stdout
        try:
            line = stdout.readline() if stdout is not None else ""
            reply: Dict[str, Any] = json.loads(line or '{"error": "the Showdown sim process exited"}')
        except (OSError, ValueError) as e:  # a dead process (closed pipe) or a garbled reply
            raise RuntimeError(_failure(stdout, e)) from e
        if not line:
            raise RuntimeError(reply["error"])
        self._answered[k] = True
        self._sent_at[k] = time.monotonic()  # still working on a request of several rounds: a stall counts from here
        return reply

    @property
    def alive(self) -> bool:
        return all(proc.poll() is None for proc in self.procs)

    def stalled(self, seconds: float, first_request_seconds: float = 30.0) -> bool:
        """A process has had a request for more than ``seconds`` without answering it. A process that has not answered
        yet gets ``first_request_seconds``, since its first request also waits for Node to load Showdown."""
        now = time.monotonic()
        return any(sent is not None and now - sent > (seconds if answered else max(seconds, first_request_seconds))
                   for sent, answered in zip(self._sent_at, self._answered))

    def kill(self) -> None:
        """Stops Node now, for a process that has stopped answering (``close`` would wait for it). A call waiting
        for a reply raises ``RuntimeError``, as for any process that exits."""
        for proc in self.procs:
            proc.kill()
        if self._pool is not None:
            self._pool.shutdown(wait=False)
        for proc in self.procs:  # close the pipes and reap the process, so repeated kills leak neither
            for pipe in (proc.stdin, proc.stdout):
                try:
                    if pipe is not None:
                        pipe.close()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True)
        for proc in self.procs:
            try:
                proc.stdin.close()  # Node exits at the end of its input
            except OSError:  # it already died, with a request still buffered
                pass
        for proc in self.procs:
            proc.wait(timeout=5)

    def __enter__(self) -> ShowdownSimEngine:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
