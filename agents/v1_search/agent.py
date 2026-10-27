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
import time
from typing import Dict, List, Optional, Tuple

from pkmn_engine.action import Action
from pkmn_engine.agent import BaseAgent
from pkmn_engine.damage_calc import calculate_damage, calculate_stat_with_boost, effective_speed
from pkmn_engine.data.type_chart import get_type_multiplier
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.showdown_sim import ShowdownSimEngine, available as showdown_available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

logger = logging.getLogger(__name__)

# Value lost per status, as a fraction of a healthy Pokémon (burn hurts physical attackers more)
STATUS_PENALTY = {"brn": 0.15, "par": 0.2, "psn": 0.1, "tox": 0.25, "slp": 0.35, "frz": 0.45}
GUESSED_MOVE_POWER = 85  # stand-in base power for an opponent's unrevealed STAB moves
# An active Pokémon's stat stages are worth BOOST_VALUE per doubling of a stat (+2 is one
# doubling, +4 about 1.6, +6 two; -2 is minus one) for each of its attacking stat, Defense,
# Sp. Def and Speed, scaled by its HP. The KO-race term only notices a boost once it flips the race.
BOOST_VALUE = 0.15
# Entry hazards cost a side what its healthy bench would lose switching in (in HP fractions, so
# Stealth Rock is 1/8 of a neutral Pokémon), times the chance each of them comes in before the game is decided.
HAZARD_WEIGHT = 0.5
HAZARDS = ("stealthrock", "spikes", "toxicspikes", "stickyweb")
SPIKES_DAMAGE = {1: 1 / 8, 2: 1 / 6, 3: 1 / 4}
STICKY_WEB_COST = 0.05  # -1 Speed on the switch-in, in HP fractions
# How far a Tera action must outscore playing the turn without it. A healthy Pokémon is
# worth 2 and flipping the KO race is worth 0.6. The opening turns require a KO, a
# survival, or a clear race swing; afterwards a smaller gain is enough.
TERA_COST_EARLY = 0.30
TERA_COST_LATER = 0.10
# Don't start a lookahead round the timing estimate puts past this. The harness deadline
# is 500 ms, and a round sometimes runs about twice the estimate.
ROUND_CAP_S = 0.30
# The Showdown subprocess gets slower after a few hundred battles; start a fresh one.
ENGINE_RECYCLE_BATTLES = 150
# A one-turn search can't see what a switch is for: it pays a turn now and the switch-in acts
# next turn. When a switch scores within SWITCH_MARGIN of the best move, look one turn further
# at the best move and the best switch (against the reply that hurts each most), for at most
# SWITCH_LOOKAHEAD_S past the search budget. The switch must then win by SWITCH_BIAS, so it
# only leaves when next turn is clearly better.
SWITCH_MARGIN = 0.5
SWITCH_BIAS = 0.1
SWITCH_LOOKAHEAD_S = 0.10
SWITCH_LOOKAHEAD_SAMPLES = 2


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
    fails or is too slow for a decision, that decision is made on the fast sim. The default
    engine starts on the first ``reset`` (or the first decision, if that is never called); ``close()`` stops it. ``worst_case_weight`` is how much an action's
    value is its worst reply rather than the average reply. Terastallization is a one-time resource:
    on the first two turns it is spent only when it beats saving it by ``TERA_COST_EARLY`` (a KO,
    surviving one, or a clear race swing). Later a gain of ``TERA_COST_LATER`` is enough.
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
        self._announced_engine = False
        self._calibrated = False
        self._owns_engine = engine is None
        self._battles = 0
        self._worst_replies: Dict[Action, Action] = {}  # the reply that scored each action worst in the last search

    def reset(self, battle_id: str) -> None:
        # The first Showdown round is slow while Node starts. Pay that before any decision,
        # and seed the pair-cost estimate so that round is not launched blind against the 500 ms clock.
        self._battles += 1
        if self._owns_engine and self._engine is not None and self._battles % ENGINE_RECYCLE_BATTLES == 0:
            self._recycle_engine()
        self._calibrate_engine()

    def _recycle_engine(self) -> None:
        """Starts a fresh lookahead process. The old one gets slower after a long series."""
        self.close()
        self._engine = None
        self._announced_engine = False
        self._calibrated = False
        self._pair_seconds = 0.0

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
        self._pair_seconds = (time.perf_counter() - start) / len(pairs)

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

    @staticmethod
    def _boost_value(mon: Optional[PokemonState]) -> float:
        """What ``mon``'s stat stages are worth while it stays in: its attacking stat, Defense, Sp. Def and Speed."""
        if mon is None or mon.is_fainted:
            return 0.0
        used = {m.category for m in mon.moves if m.base_power > 0} & {"physical", "special"}
        if len(used) == 1:
            attack = "atk" if "physical" in used else "spa"
        else:
            attack = "atk" if mon.stats.get("atk", 0) >= mon.stats.get("spa", 0) else "spa"
        doublings = sum(math.log2(calculate_stat_with_boost(1, mon.boosts.get(stat, 0))) for stat in (attack, "def", "spd", "spe"))
        return BOOST_VALUE * doublings * mon.hp_fraction

    @staticmethod
    def _hazard_cost(conditions: Dict[str, int], mon: Optional[PokemonState]) -> float:
        """What ``conditions`` costs ``mon`` switching in, in HP fractions (``None``: a Pokémon we haven't seen).

        Spikes and Toxic Spikes hold their layer count in ``conditions``; the other hazards only count as present.
        """
        types = mon.effective_types if mon else ()
        if mon is not None and mon.item == "heavydutyboots":
            return 0.0
        grounded = mon is None or not ("flying" in types or mon.ability == "levitate" or mon.item == "airballoon")
        cost = 0.0
        if mon is None or mon.ability != "magicguard":
            if conditions.get("stealthrock"):
                cost += get_type_multiplier("rock", types) / 8
            if grounded and conditions.get("spikes"):
                cost += SPIKES_DAMAGE[min(conditions["spikes"], 3)]
        poisonable = mon is None or (mon.status is None and not {"poison", "steel"} & set(types))
        if grounded and poisonable and conditions.get("toxicspikes"):
            cost += STATUS_PENALTY["tox" if conditions["toxicspikes"] >= 2 else "psn"]
        if grounded and conditions.get("stickyweb"):
            cost += STICKY_WEB_COST
        return cost

    def _hazards_against(self, conditions: Dict[str, int], team: List[PokemonState], active: Optional[PokemonState], team_size: int) -> float:
        """What the hazards on one side cost its bench: the Pokémon we know of plus any it hasn't shown yet."""
        if not any(conditions.get(h) for h in HAZARDS):
            return 0.0
        bench = [p for p in team if p is not active and not p.is_fainted]
        cost = sum(self._hazard_cost(conditions, p) for p in bench) + max(0, team_size - len(team)) * self._hazard_cost(conditions, None)
        return HAZARD_WEIGHT * cost

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState) -> float:
        """Material and HP (with status) for each side, stat stages, entry hazards, and who wins the active matchup."""
        score = sum(map(self._mon_value, my_state.team)) - sum(map(self._mon_value, opp_state.team))
        me, opp = my_state.active_pokemon, opp_state.active_pokemon
        score += self._boost_value(me) - self._boost_value(opp)
        field, team_size = my_state.field, len(my_state.team)
        score += self._hazards_against(field.opponent_side_conditions, opp_state.team, opp, team_size)
        score -= self._hazards_against(field.side_conditions, my_state.team, me, team_size)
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

    def _search(self, engine, state: BattleState, opp_state: BattleState, actions: List[Action], deadline: float, timing: bool = True) -> Dict[Action, float]:
        """Each action's value: sampled outcomes averaged per opponent reply, then mixed worst/average.

        ``timing`` is whether this call updates the per-pair cost estimate. A small call costs more per pair
        (the sampled sets are paid once per call), so the second look leaves the estimate alone.
        """
        replies = self._replies(engine, opp_state)
        totals: Dict[Tuple[int, int], float] = {}
        counts: Dict[Tuple[int, int], int] = {}
        if hasattr(engine, "step_many"):
            # One call per sampling round: every action against every reply, sharing one seed
            pairs = [(i, j) for i in range(len(actions)) for j in range(len(replies))]
            for k in range(self.max_samples if pairs else 0):
                start = time.perf_counter()
                projected = len(pairs) * self._pair_seconds
                if projected > ROUND_CAP_S or start + projected > deadline:
                    if k > 0:
                        break  # this round wouldn't finish in time
                    # The first round may overrun the budget by half, but not the hard cap (the deadline is 2x the budget)
                    if projected > ROUND_CAP_S or start + projected > deadline + self.budget_ms / 2000.0:
                        raise _OutOfTime(f"{len(pairs)} pairs at {self._pair_seconds * 1000:.2f} ms each")
                results = engine.step_many(state, opp_state, [(actions[i], replies[j]) for i, j in pairs])
                per_pair = (time.perf_counter() - start) / len(pairs)
                # A slow round becomes the estimate immediately, so the next decision does not repeat it
                if timing and self._pair_seconds and per_pair > self._pair_seconds:
                    self._pair_seconds = per_pair
                elif timing:
                    self._pair_seconds = 0.7 * self._pair_seconds + 0.3 * per_pair if self._pair_seconds else per_pair
                for (i, j), result in zip(pairs, results):
                    totals[i, j] = totals.get((i, j), 0.0) + self.evaluate_state(result.state1, result.state2)
                    counts[i, j] = counts.get((i, j), 0) + 1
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
        self._worst_replies = {}
        for i, action in enumerate(actions):
            means = [totals[i, j] / counts[i, j] for j in range(len(replies)) if (i, j) in counts]
            if len(means) == len(replies):  # only actions tried against every reply
                w = self.worst_case_weight
                values[action] = w * min(means) + (1 - w) * sum(means) / len(means)
                self._worst_replies[action] = replies[means.index(min(means))]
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
            action = self._choose(engine, state, legal, deadline)
        except RuntimeError as e:  # the engine failed or is too slow here: decide on the fast sim
            if engine is self.fallback:
                raise
            reason = "too slow" if isinstance(e, _OutOfTime) else "failed"
            logger.warning("%s: lookahead engine %s, using the fast sim: %s", self.name, reason, (str(e).splitlines() or [""])[0])
            action = self._choose(self.fallback, state, legal, max(deadline, time.perf_counter() + 0.05))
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
            values = self._forced_values(engine, state, opp_state, [a for a in legal if a.is_switch] or legal, deadline)
            return max(values, key=values.get) if values else legal[0]
        values = self._search(engine, state, opp_state, legal, deadline)
        if not values:
            return legal[0]
        return self._second_look(engine, state, opp_state, values, dict(self._worst_replies), deadline)

    def _forced_values(self, engine, state: BattleState, opp_state: BattleState, switches: List[Action], deadline: float, timing: bool = True) -> Dict[Action, float]:
        """A forced switch is free: each switch-in's value is its best move next turn.

        The simulator sends it out without hazard damage, and the evaluation then stops charging the bench
        for it, so its own hazard cost comes off here.
        """
        values = {}
        for k, action in enumerate(switches):
            after = copy.deepcopy(state)
            after.active_pokemon = next((p for p in after.team if p.species.lower() == action.choice), None)
            after.force_switch, after.available_actions = False, None
            opp_state.opponent_active = after.active_pokemon
            share = (deadline - time.perf_counter()) / (len(switches) - k)
            moves = [a for a in after.get_legal_actions() if a.is_move and not a.terastallize]
            found = self._search(engine, after, opp_state, moves, time.perf_counter() + share, timing)
            entry = self._hazard_cost(state.field.side_conditions, after.active_pokemon) if after.active_pokemon else 0.0
            values[action] = max(found.values(), default=-math.inf) - entry
        return values

    def _second_look(self, engine, state: BattleState, opp_state: BattleState, values: Dict[Action, float], worst: Dict[Action, Action], deadline: float) -> Action:
        """The best action by the one-turn search, unless a close switch is clearly better one turn on."""
        pick = self._pick(values, state.turn_number)
        cost = tera_cost(state.turn_number)
        moves = {a: v - (cost if a.terastallize else 0.0) for a, v in values.items() if not a.is_switch}
        if not moves:
            return pick
        stay = max(moves, key=moves.get)
        switches = [a for a, v in values.items() if a.is_switch and v >= moves[stay] - SWITCH_MARGIN]
        if not switches:
            return pick
        candidates = [stay, max(switches, key=values.get)]
        limit = deadline + SWITCH_LOOKAHEAD_S
        try:
            nexts = {a: self._next_turn(engine, state, opp_state, a, worst[a], limit) for a in candidates}
        except RuntimeError:  # the engine failed or is too slow to look further: keep the one-turn pick
            return pick
        if len(nexts) < len(candidates):
            return pick
        return max(candidates, key=lambda a: nexts[a] - (SWITCH_BIAS if a.is_switch else 0.0))

    def _next_turn(self, engine, state: BattleState, opp_state: BattleState, action: Action, reply: Action, limit: float) -> float:
        """The value of the turn after ``action`` against ``reply``: our best move (or switch-in, if we faint), averaged over a few samples."""
        total, done = 0.0, 0
        for k in range(SWITCH_LOOKAHEAD_SAMPLES):
            now = time.perf_counter()
            if now >= limit:
                break
            result = engine.step(state, opp_state, action, reply)
            mine, theirs = result.state1, result.state2
            share = (limit - now) / (SWITCH_LOOKAHEAD_SAMPLES - k)
            if result.winner or mine.active_pokemon is None:
                total += self.evaluate_state(mine, theirs)
            elif mine.force_switch or mine.active_pokemon.is_fainted:
                options = [a for a in mine.get_legal_actions() if a.is_switch]
                total += max(self._forced_values(engine, mine, theirs, options, now + share, timing=False).values(), default=self.evaluate_state(mine, theirs))
            else:
                moves = [a for a in mine.get_legal_actions() if a.is_move and not a.terastallize]
                total += max(self._search(engine, mine, theirs, moves, now + share, timing=False).values(), default=self.evaluate_state(mine, theirs))
            done += 1
        if not done:
            raise _OutOfTime("no time left to look a turn further")
        return total / done

    @staticmethod
    def _pick(values: Dict[Action, float], turn: int) -> Action:
        """Best action, charging ``tera_cost(turn)`` for spending Terastallization."""
        cost = tera_cost(turn)
        return max(values, key=lambda action: values[action] - (cost if action.terastallize else 0.0))
