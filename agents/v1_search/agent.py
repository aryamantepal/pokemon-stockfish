"""SearchBot (Tier 1): one-turn lookahead with sampled rollouts.

For each of its legal actions and each candidate opponent reply, steps a battle
model several times with fresh randomness, evaluates the resulting positions and
averages them. The model is Showdown's own simulator (``ShowdownSimEngine``) when
Node and a built Showdown are installed, else the fast sim (``DeterministicEngine``). An action's value
mixes the worst case and the average over opponent replies. Sampling runs in
rounds until a time budget runs out, so the bot never misses its deadline.
"""

from __future__ import annotations

import copy
import logging
import math
import threading
import time
from typing import Dict, List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

logger = logging.getLogger(__name__)

# Value lost per status, as a fraction of a healthy Pokémon (burn hurts physical attackers more)
STATUS_PENALTY = {"brn": 0.15, "par": 0.2, "psn": 0.1, "tox": 0.25, "slp": 0.35, "frz": 0.45}
GUESSED_MOVE_POWER = 85  # stand-in base power for an opponent's unrevealed STAB moves
# How far a Tera action must outscore playing the turn without it. A healthy Pokémon is
# worth 2 and flipping the KO race is worth 0.6. The opening turns require a KO, a
# survival, or a clear race swing; afterwards a smaller gain is enough.
TERA_COST_EARLY = 0.30
TERA_COST_LATER = 0.10
# One Showdown call can't be interrupted. Keep it to a few pairs: a pair sometimes costs
# several times the running estimate, and the harness deadline is 500 ms (twice the search
# budget). The estimate is treated as this many times too low, and as at least PAIR_FLOOR_S
# until a round has been timed.
MAX_CHUNK_PAIRS = 6
PAIR_SAFETY = 2.5
PAIR_FLOOR_S = 0.004
# choose_action must be back before the harness clock. The search budget is shorter; the
# first sample may use the slack between them, and this caps that slack.
HARNESS_WALL_S = 0.42
# One Showdown call is abandoned after this, so a stalled process can't spend the
# whole decision clock. The steady per-pair estimate ignores anything slower.
CALL_LIMIT_S = 0.18
PAIR_STALL_S = 0.04
# The Showdown subprocess gets slower after a few hundred battles; start a fresh one.
ENGINE_RECYCLE_BATTLES = 150


def _guessed_moves(mon: PokemonState) -> List[MoveInfo]:
    """A stand-in attack of each of ``mon``'s types (its Tera type once it has Terastallized) it hasn't revealed one of."""
    free = 4 - len(mon.moves)
    if free <= 0:
        return []
    category = "physical" if mon.stats.get("atk", 0) >= mon.stats.get("spa", 0) else "special"
    known = {m.type for m in mon.moves if m.base_power > 0}
    types = [t for t in mon.effective_types if t not in known][:free]
    return [MoveInfo(id=f"guess{t}", name=f"{t} STAB", type=t, base_power=GUESSED_MOVE_POWER, accuracy=1.0, category=category) for t in types]


class _OutOfTime(RuntimeError):
    """A sampling round on the lookahead engine wouldn't finish in time."""


def _probe_mon(species: str, move: str) -> PokemonState:
    """A minimal legal Pokémon for timing the lookahead simulator before a battle."""
    return PokemonState(
        species=species, types=("normal",), current_hp=300, max_hp=300, level=80,
        stats={"hp": 300, "atk": 200, "def": 200, "spa": 200, "spd": 200, "spe": 200},
        moves=[MoveInfo(id=move, name=move, type="normal", base_power=80, accuracy=1.0, category="physical")],
        ability="pressure", item="",
    )


def tera_cost(turn: int) -> float:
    """What spending Terastallization has to be worth on this turn, in evaluation points."""
    return TERA_COST_EARLY if turn <= 2 else TERA_COST_LATER


def default_engine():
    """Showdown's own simulator when it is installed (it predicts turns far better), else the fast sim."""
    return ShowdownSimEngine(seed=42) if showdown_available() else DeterministicEngine(seed=42)


class SearchBot(BaseAgent):
    """Tier 1 reference bot: one turn of sampled lookahead over its actions and the opponent's replies.

    ``engine`` is anything with ``step(s1, s2, action1, action2) -> StepResult`` that draws
    fresh randomness on each call (by default ``default_engine()``). An engine with
    ``step_many`` (``ShowdownSimEngine``) plays each sampling round in one call, and one that
    sets ``fills_hidden_info`` samples the opponent's unrevealed moves itself, so the bot
    replies with "unrevealed move" placeholders instead of guessing attacks. If such an engine
    fails or is too slow for a decision, that decision is made on the fast sim. A Showdown
    round is played in small calls (``MAX_CHUNK_PAIRS``) so a slow process still returns
    inside the decision clock; actions that don't fit are left to the ones that do, or to
    the fast sim when none fit. The default engine starts on the first ``reset`` (or the
    first decision, if that is never called); ``close()`` stops it. ``worst_case_weight`` is
    how much an action's value is its worst reply rather than the average reply.
    Terastallization is a one-time resource: on the first two turns it is spent only when it
    beats saving it by ``TERA_COST_EARLY`` (a KO, surviving one, or a clear race swing).
    Later a gain of ``TERA_COST_LATER`` is enough.
    """

    def __init__(
        self,
        name: str = "SearchBot-v1",
        engine: Optional[object] = None,
        budget_ms: float = 250.0,
        max_samples: int = 16,
        worst_case_weight: float = 0.5,
    ):
        super().__init__(name=name)
        self._engine = engine
        self.budget_ms = budget_ms
        self.max_samples = max_samples
        self.worst_case_weight = worst_case_weight
        self.fallback = DeterministicEngine(seed=42)
        self._pair_seconds = 0.0  # running estimate of one step_many pair's cost
        self._pair_high = 0.0  # high-water mark, so one fast round can't hide a slow one
        self._wall = 0.0  # absolute time choose_action must stop starting Showdown calls
        self._stalled = False  # a lookahead call hung; fast sim until the next battle refreshes it
        self._announced_engine = False
        self._calibrated = False
        self._owns_engine = engine is None
        self._battles = 0

    def reset(self, battle_id: str) -> None:
        # The first Showdown round is slow while Node starts. Pay that before any decision,
        # and seed the pair-cost estimate so that round is not launched blind against the 500 ms clock.
        self._battles += 1
        # A hung call, or a process that has been alive for a long series, is replaced here
        # (reset's clock is seconds, not the decision clock) and warmed up before the next move.
        if self._owns_engine and self._engine is not None and (self._stalled or self._battles % ENGINE_RECYCLE_BATTLES == 0):
            self._recycle_engine()
        self._stalled = False
        self._calibrate_engine()

    def _recycle_engine(self) -> None:
        """Starts a fresh lookahead process. The old one gets slower after a long series."""
        self.close()
        self._engine = None
        self._announced_engine = False
        self._calibrated = False
        self._pair_seconds = 0.0
        self._pair_high = 0.0

    def _calibrate_engine(self) -> None:
        if self._calibrated:
            return
        self._calibrated = True
        engine = self.engine
        if not hasattr(engine, "step_many"):
            return
        me, opp = _probe_mon("garchomp", "earthquake"), _probe_mon("tyranitar", "stoneedge")
        s1 = BattleState("probe", 1, me, [me], opp, [opp], BattleField())
        s2 = BattleState("probe", 1, opp, [opp], me, [me], BattleField())
        pairs = [(Action.create_move("earthquake"), Action.create_move("stoneedge"))] * 12
        try:
            engine.step_many(s1, s2, pairs)  # cold start, discarded
            start = time.perf_counter()
            engine.step_many(s1, s2, pairs)
        except RuntimeError as e:
            logger.warning(
                "%s: could not calibrate the lookahead simulator: %s",
                self.name, (str(e).splitlines() or [""])[0],
            )
            return
        self._note_pair_time((time.perf_counter() - start) / len(pairs))

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
        if not self._announced_engine:
            self._announced_engine = True
            logger.info("%s lookahead simulator: %s", self.name, type(self._engine).__name__)
        return self._engine

    def close(self) -> None:
        """Stops the lookahead engine's process, if it has one."""
        if hasattr(self._engine, "close"):
            self._engine.close()

    # --- Evaluation ---------------------------------------------------------

    @staticmethod
    def _mon_value(mon: PokemonState) -> float:
        """A Pokémon is worth 1 for being alive plus its HP fraction, less its status."""
        if mon.is_fainted:
            return 0.0
        penalty = STATUS_PENALTY.get(mon.status or "", 0.0)
        if mon.status == "brn" and mon.stats.get("atk", 0) > mon.stats.get("spa", 0):
            penalty *= 2
        return 1.0 + mon.hp_fraction - penalty

    @staticmethod
    def _turns_to_ko(attacker: PokemonState, defender: PokemonState, extra: List[MoveInfo] = ()) -> float:
        """Hits of ``attacker``'s best move (or one of ``extra``; expected damage, accuracy included) to KO ``defender``."""
        moves = [*attacker.moves, *extra]
        best = max((calculate_damage(attacker, defender, m) * m.accuracy for m in moves), default=0.0)
        return math.ceil(defender.current_hp / best) if best > 0 else math.inf

    def _matchup(self, me: PokemonState, opp: PokemonState) -> float:
        """Who wins the race to KO the other active Pokémon: +1 for us, -1 for them, 0 if neither soon.

        The opponent also gets a STAB stand-in for each type it hasn't shown an attack of while it has unrevealed moves,
        so one that hasn't attacked yet isn't harmless.
        """
        mine, theirs = self._turns_to_ko(me, opp), self._turns_to_ko(opp, me, _guessed_moves(opp))
        if mine == theirs == math.inf:
            return 0.0
        if mine == theirs:
            return 1.0 if effective_speed(me) > effective_speed(opp) else -1.0
        return 1.0 if mine < theirs else -1.0

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState) -> float:
        """Material and HP (with status) for each side, plus who wins the active matchup."""
        score = sum(map(self._mon_value, my_state.team)) - sum(map(self._mon_value, opp_state.team))
        me, opp = my_state.active_pokemon, opp_state.active_pokemon
        if me and opp and not me.is_fainted and not opp.is_fainted:
            score += 0.3 * self._matchup(me, opp)
        return score

    # --- Opponent model -----------------------------------------------------

    @staticmethod
    def _with_guessed_moves(mon: PokemonState) -> PokemonState:
        """Adds a stand-in attack of each of ``mon``'s types it hasn't revealed one of yet."""
        guesses = _guessed_moves(mon)
        if not guesses:
            return mon
        mon = copy.deepcopy(mon)
        mon.moves.extend(guesses)
        return mon

    def _opponent_view(self, state: BattleState, guess: bool = True) -> BattleState:
        """The battle from the opponent's side, as far as we know it (with guessed attacks if ``guess``)."""
        complete = self._with_guessed_moves if guess else copy.deepcopy
        revealed = state.opponent_revealed_team or [state.opponent_active]
        team = [complete(p) for p in revealed]
        active = next((p for p, orig in zip(team, revealed) if orig is state.opponent_active), None)
        if active is None:
            active = complete(state.opponent_active)
            team.append(active)
        return BattleState(
            battle_id=state.battle_id,
            turn_number=state.turn_number,
            active_pokemon=active,
            team=team,
            opponent_active=state.active_pokemon,
            opponent_revealed_team=state.team,
            field=state.field,
        )

    # --- Search -------------------------------------------------------------

    @staticmethod
    def _replies(engine, opp_state: BattleState) -> List[Action]:
        replies = opp_state.get_legal_actions()
        opp = opp_state.active_pokemon
        if getattr(engine, "fills_hidden_info", False) and opp and not opp.is_fainted and not opp_state.force_switch:
            # The engine samples a full set for the opponent: also reply with each move we haven't seen
            unrevealed = [Action.create_move(f"unrevealed{k}") for k in range(1, 5 - len(opp.moves))]
            if unrevealed:
                replies = [a for a in replies if a.choice != "struggle"] + unrevealed
        # No replies when the opponent's active has fainted and we know no bench for it
        return replies or [Action.create_move("struggle")]

    def _note_pair_time(self, per_pair: float) -> None:
        """Folds one measured call into the average and the high-water mark."""
        self._pair_seconds = 0.7 * self._pair_seconds + 0.3 * per_pair if self._pair_seconds else per_pair
        if self._pair_high <= 0 or per_pair >= self._pair_high:
            self._pair_high = per_pair
        else:
            self._pair_high = 0.9 * self._pair_high + 0.1 * per_pair

    def _fits(self, n_pairs: int, limit: float) -> bool:
        """Whether ``n_pairs`` still fits before ``limit``, charging the estimate a safety factor."""
        rate = max(self._pair_high, PAIR_FLOOR_S) * PAIR_SAFETY
        return n_pairs * rate <= limit - time.perf_counter()

    def _slow_reason(self, n_pairs: int) -> str:
        rate = max(self._pair_high, self._pair_seconds, PAIR_FLOOR_S)
        return f"{n_pairs} pairs at {rate * 1000:.2f} ms each"

    def _step_many(self, engine, state, opp_state, actions, replies, piece, totals, counts, seed):
        """Plays ``piece``. A call that doesn't return is killed and the rest of the battle uses the fast sim."""
        started = time.perf_counter()
        pairs = [(actions[i], replies[j]) for i, j in piece]
        box: Dict[str, object] = {}

        def run() -> None:
            try:
                if seed is not None and getattr(engine, "accepts_chunk_seed", False):
                    box["results"] = engine.step_many(state, opp_state, pairs, seed=seed)
                else:
                    box["results"] = engine.step_many(state, opp_state, pairs)
            except Exception as e:  # a dead process, or a kill from this thread's watchdog
                box["error"] = e

        worker = threading.Thread(target=run, name="searchbot-lookahead", daemon=True)
        worker.start()
        worker.join(CALL_LIMIT_S)
        if worker.is_alive():
            proc = getattr(engine, "proc", None)
            if proc is not None and proc.poll() is None:
                proc.kill()  # unblocks the read; the next battle starts a fresh process
                worker.join(0.02)
            self._pause_showdown("a lookahead call did not return")
            raise _OutOfTime(self._slow_reason(len(piece)))
        if "error" in box:
            raise box["error"]  # type: ignore[misc]
        results = box["results"]
        per_pair = (time.perf_counter() - started) / len(piece)
        if per_pair >= PAIR_STALL_S:
            # Keep the steady estimate. The next battle replaces a process that got this slow.
            self._pause_showdown(f"{len(piece)} pairs at {per_pair * 1000:.0f} ms each")
        else:
            self._note_pair_time(per_pair)
        for (i, j), result in zip(piece, results):
            totals[i, j] = totals.get((i, j), 0.0) + self.evaluate_state(result.state1, result.state2)
            counts[i, j] = counts.get((i, j), 0) + 1

    def _pause_showdown(self, reason: str) -> None:
        """Drops Showdown lookahead until the next ``reset`` replaces the process."""
        if self._stalled:
            return
        self._stalled = True
        logger.warning("%s: lookahead stalled (%s); using the fast sim for the rest of this battle", self.name, reason)

    def _sample(self, engine, state, opp_state, actions, replies, totals, counts, limit) -> None:
        """One sample of every action against every reply, in calls of at most ``MAX_CHUNK_PAIRS``.

        Calls of one sample share a seed. An action that doesn't fit is not started; a sample
        that can't start its first action raises ``_OutOfTime`` so the fast sim can decide.
        """
        rng = getattr(engine, "rng", None)
        seed = rng.getrandbits(31) if rng is not None and getattr(engine, "accepts_chunk_seed", False) else None
        for i in range(len(actions)):
            group = [(i, j) for j in range(len(replies))]
            if not self._fits(len(group), limit):
                if not counts:
                    raise _OutOfTime(self._slow_reason(len(group)))
                return
            for off in range(0, len(group), MAX_CHUNK_PAIRS):
                piece = group[off:off + MAX_CHUNK_PAIRS]
                # A call that hangs is abandoned after CALL_LIMIT_S, which has to fall before the wall
                if self._wall and time.perf_counter() + CALL_LIMIT_S > self._wall:
                    if not counts:
                        raise _OutOfTime(self._slow_reason(len(piece)))
                    return
                if not self._fits(len(piece), limit):
                    return
                self._step_many(engine, state, opp_state, actions, replies, piece, totals, counts, seed)
                if self._stalled:
                    return

    def _search(self, engine, state: BattleState, opp_state: BattleState, actions: List[Action], deadline: float) -> Dict[Action, float]:
        """Each action's value: sampled outcomes averaged per opponent reply, then mixed worst/average."""
        replies = self._replies(engine, opp_state)
        totals: Dict[Tuple[int, int], float] = {}
        counts: Dict[Tuple[int, int], int] = {}
        if hasattr(engine, "step_many"):
            # The first sample may use the slack up to the harness wall. Later samples stay
            # inside the search budget, and each Showdown call stays small enough to return.
            limit = min(self._wall or deadline, deadline + self.budget_ms / 2000.0)
            for k in range(self.max_samples if actions and replies else 0):
                bound = limit if k == 0 else deadline
                if k > 0 and time.perf_counter() >= deadline:
                    break
                self._sample(engine, state, opp_state, actions, replies, totals, counts, bound)
            return self._values(actions, replies, totals, counts)
        for _ in range(self.max_samples):
            for i, mine in enumerate(actions):
                for j, theirs in enumerate(replies):
                    if time.perf_counter() > deadline:
                        return self._values(actions, replies, totals, counts)
                    result: StepResult = engine.step(state, opp_state, mine, theirs)
                    totals[i, j] = totals.get((i, j), 0.0) + self.evaluate_state(result.state1, result.state2)
                    counts[i, j] = counts.get((i, j), 0) + 1
        return self._values(actions, replies, totals, counts)

    def _values(self, actions, replies, totals, counts) -> Dict[Action, float]:
        values = {}
        for i, action in enumerate(actions):
            means = [totals[i, j] / counts[i, j] for j in range(len(replies)) if (i, j) in counts]
            if len(means) == len(replies):  # only actions tried against every reply
                w = self.worst_case_weight
                values[action] = w * min(means) + (1 - w) * sum(means) / len(means)
        return values

    def choose_action(self, state: BattleState) -> Action:
        started = time.perf_counter()
        self._wall = started + HARNESS_WALL_S
        deadline = started + self.budget_ms / 1000.0
        legal = state.get_legal_actions()
        if not legal:
            return Action.create_move("struggle")
        if state.opponent_active is None:
            return legal[0]
        engine = self.engine
        known = state.opponent_revealed_team or [state.opponent_active]
        if self._stalled or not getattr(engine, "alive", True) or all(p.is_fainted for p in known):
            # A stalled or dead lookahead process, or no opponent Pokémon the sim could play
            # (its next one is unrevealed). reset() replaces a stalled process before the next battle.
            engine = self.fallback
        try:
            action = self._choose(engine, state, legal, deadline)
        except RuntimeError as e:  # the engine failed or is too slow here: decide on the fast sim
            if engine is self.fallback:
                raise
            reason = "too slow" if isinstance(e, _OutOfTime) else "failed"
            logger.warning("%s: lookahead engine %s, using the fast sim: %s", self.name, reason, (str(e).splitlines() or [""])[0])
            if time.perf_counter() >= self._wall:
                action = legal[0]
            else:
                # A few milliseconds of fast-sim search, and never past the harness wall
                fallback_deadline = min(self._wall, max(deadline, time.perf_counter() + 0.05))
                action = self._choose(self.fallback, state, legal, fallback_deadline)
        if action.terastallize:
            species = state.active_pokemon.species if state.active_pokemon else "?"
            logger.info(
                "%s terastallizes battle=%s turn=%s species=%s move=%s",
                self.name, state.battle_id, state.turn_number, species, action.choice,
            )
        return action

    def _choose(self, engine, state: BattleState, legal: List[Action], deadline: float) -> Action:
        opp_state = self._opponent_view(state, guess=not getattr(engine, "fills_hidden_info", False))

        if state.force_switch or state.active_pokemon is None or state.active_pokemon.is_fainted:
            # A forced switch is free: value each switch-in by its best move next turn
            switches = [a for a in legal if a.is_switch] or legal
            values = {}
            for k, action in enumerate(switches):
                after = copy.deepcopy(state)
                after.active_pokemon = next((p for p in after.team if p.species.lower() == action.choice), None)
                after.force_switch, after.available_actions = False, None
                opp_state.opponent_active = after.active_pokemon
                share = (deadline - time.perf_counter()) / (len(switches) - k)
                moves = [a for a in after.get_legal_actions() if a.is_move and not a.terastallize]
                try:
                    found = self._search(engine, after, opp_state, moves, time.perf_counter() + max(0.0, share))
                except _OutOfTime:
                    if not values:
                        raise
                    break
                values[action] = max(found.values(), default=-math.inf)
            return max(values, key=values.get) if values else legal[0]
        values = self._search(engine, state, opp_state, legal, deadline)
        return self._pick(values, state.turn_number) if values else legal[0]

    @staticmethod
    def _pick(values: Dict[Action, float], turn: int) -> Action:
        """Best action, charging ``tera_cost(turn)`` for spending Terastallization."""
        cost = tera_cost(turn)
        return max(values, key=lambda action: values[action] - (cost if action.terastallize else 0.0))
