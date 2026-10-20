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
import dataclasses
import logging
import math
import time
from typing import Dict, List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import calculate_damage, effective_speed
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available
from pkmn_engine.state import BattleState, MoveInfo, PokemonState

logger = logging.getLogger(__name__)

# Value lost per status, as a fraction of a healthy Pokémon (burn hurts physical attackers more)
STATUS_PENALTY = {"brn": 0.15, "par": 0.2, "psn": 0.1, "tox": 0.25, "slp": 0.35, "frz": 0.45}
GUESSED_MOVE_POWER = 85  # stand-in base power for an opponent's unrevealed STAB moves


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
    fails or is too slow for a decision, that decision is made on the fast sim. The default
    engine starts on the first decision; ``close()`` stops it. ``worst_case_weight`` is how much an action's
    value is its worst reply rather than the average reply.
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

    @property
    def engine(self):
        if self._engine is None:
            self._engine = default_engine()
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

    def _matchup(self, me: PokemonState, opp: PokemonState, guess: bool = True) -> float:
        """Who wins the race to KO the other active Pokémon: +1 for us, -1 for them, 0 if neither soon.

        If ``guess``, the opponent also gets a STAB stand-in for each type it hasn't shown an attack of while it has
        unrevealed moves, so one that hasn't attacked yet isn't harmless.
        """
        mine, theirs = self._turns_to_ko(me, opp), self._turns_to_ko(opp, me, _guessed_moves(opp) if guess else [])
        if mine == theirs == math.inf:
            return 0.0
        if mine == theirs:
            return 1.0 if effective_speed(me) > effective_speed(opp) else -1.0
        return 1.0 if mine < theirs else -1.0

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState, guess: bool = True) -> float:
        """Material and HP (with status) for each side, plus who wins the active matchup (see ``_matchup`` for ``guess``)."""
        score = sum(map(self._mon_value, my_state.team)) - sum(map(self._mon_value, opp_state.team))
        me, opp = my_state.active_pokemon, opp_state.active_pokemon
        if me and opp and not me.is_fainted and not opp.is_fainted:
            score += 0.3 * self._matchup(me, opp, guess)
        return score

    def _evaluate(self, result: StepResult) -> float:
        """``evaluate_state`` on a step's result, judging the opponent's active by the full set
        the engine sampled for it (``hidden_moves``), not only the moves we have seen. Stand-in attacks
        are only guessed when the engine sampled nothing for it."""
        hidden = getattr(result, "hidden_moves", ())
        opp_state, opp = result.state2, result.state2.active_pokemon
        extra = hidden[1].get(next((i for i, m in enumerate(opp_state.team) if m is opp), -1)) if len(hidden) > 1 and opp else None
        if extra:
            opp_state = copy.copy(opp_state)
            opp_state.active_pokemon = dataclasses.replace(opp, moves=opp.moves + extra)
        return self.evaluate_state(result.state1, opp_state, guess=not extra)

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

    def _search(self, engine, state: BattleState, opp_state: BattleState, actions: List[Action], deadline: float) -> Dict[Action, float]:
        """Each action's value: sampled outcomes averaged per opponent reply, then mixed worst/average."""
        replies = self._replies(engine, opp_state)
        totals: Dict[Tuple[int, int], float] = {}
        counts: Dict[Tuple[int, int], int] = {}
        if hasattr(engine, "step_many"):
            # One call per sampling round: every action against every reply, sharing one seed
            pairs = [(i, j) for i in range(len(actions)) for j in range(len(replies))]
            for k in range(self.max_samples if pairs else 0):
                start = time.perf_counter()
                if start + len(pairs) * self._pair_seconds > deadline:
                    if k > 0:
                        break  # this round wouldn't finish in time
                    # The first round is needed, and may overrun the budget by half (the deadline is 2x it)
                    if start + len(pairs) * self._pair_seconds > deadline + self.budget_ms / 2000.0:
                        raise _OutOfTime(f"{len(pairs)} pairs at {self._pair_seconds * 1000:.2f} ms each")
                results = engine.step_many(state, opp_state, [(actions[i], replies[j]) for i, j in pairs])
                per_pair = (time.perf_counter() - start) / len(pairs)
                self._pair_seconds = 0.7 * self._pair_seconds + 0.3 * per_pair if self._pair_seconds else per_pair
                for (i, j), result in zip(pairs, results):
                    totals[i, j] = totals.get((i, j), 0.0) + self._evaluate(result)
                    counts[i, j] = counts.get((i, j), 0) + 1
            return self._values(actions, replies, totals, counts)
        for _ in range(self.max_samples):
            for i, mine in enumerate(actions):
                for j, theirs in enumerate(replies):
                    if time.perf_counter() > deadline:
                        return self._values(actions, replies, totals, counts)
                    result: StepResult = engine.step(state, opp_state, mine, theirs)
                    totals[i, j] = totals.get((i, j), 0.0) + self._evaluate(result)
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
        deadline = time.perf_counter() + self.budget_ms / 1000.0
        legal = state.get_legal_actions()
        if not legal:
            return Action.create_move("struggle")
        if state.opponent_active is None:
            return legal[0]
        engine = self.engine
        known = state.opponent_revealed_team or [state.opponent_active]
        if not getattr(engine, "alive", True) or all(p.is_fainted for p in known):
            # A dead engine process, or no opponent Pokémon the sim could play (its next one is unrevealed)
            engine = self.fallback
        try:
            return self._choose(engine, state, legal, deadline)
        except RuntimeError as e:  # the engine failed or is too slow here: decide on the fast sim
            if engine is self.fallback:
                raise
            reason = "too slow" if isinstance(e, _OutOfTime) else "failed"
            logger.warning("%s: lookahead engine %s, using the fast sim: %s", self.name, reason, (str(e).splitlines() or [""])[0])
            return self._choose(self.fallback, state, legal, max(deadline, time.perf_counter() + 0.05))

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
                found = self._search(engine, after, opp_state, moves, time.perf_counter() + share)
                values[action] = max(found.values(), default=-math.inf)
        else:
            values = self._search(engine, state, opp_state, legal, deadline)
        return max(values, key=values.get) if values else legal[0]
