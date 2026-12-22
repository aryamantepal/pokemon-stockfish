"""SearchBot (Tier 1): one-turn lookahead with sampled rollouts.

For each of its legal actions and each candidate opponent reply, steps a battle
model several times with fresh randomness, evaluates the resulting positions and
averages them. The model is Showdown's own simulator (``ShowdownSimEngine``) when
Node and a built Showdown are installed, else the fast sim (``DeterministicEngine``). An action's value
mixes the worst case and the average over opponent replies. Sampling runs in
rounds until a time budget runs out, so decisions normally finish inside the deadline.
"""

from __future__ import annotations

import copy
import logging
import math
import statistics
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Sequence, Tuple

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
# Stat drops cost at most this much (a Pokémon is worth 1 for being alive plus its HP fraction). The drop is scaled by HP, so a
# floor of -1 keeps the Pokémon's own value, 1 + HP fraction + drop x HP fraction, from falling as its HP rises.
BOOST_FLOOR = -1.0
# A raised attacking stat also threatens the other side's whole team, which BOOST_VALUE does not price: each Pokémon
# the attacker KOs in SWEEP_HITS hits or fewer with its boosts but not without them costs that side SWEEP_VALUE (a
# healthy Pokémon is worth 2), scaled by the attacker's HP. Setup sweepers (Swords Dance, Nasty Plot, Dragon Dance)
# win by KOing several Pokémon in a row, which a one- or two-turn lookahead only sees as one boost.
SWEEP_VALUE = 0.4
SWEEP_HITS = 2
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
# When every move does the same thing (all of them no-ops), staying in only passes the turn,
# and nothing changes next turn either. Then a switch within this many points of that pass wins.
NOOP_SWITCH_MARGIN = 0.75
# Don't start a lookahead round the timing estimate puts past this. The harness deadline
# is 500 ms, and a round sometimes runs about twice the estimate.
ROUND_CAP_S = 0.30
# A pair normally costs about 0.5 ms. No timing sample counts for more than this (a paused process once
# timed a round at 640 s a pair); at this cost a round of even two pairs is past the cap anyway.
PAIR_SAMPLE_CAP_S = ROUND_CAP_S
# The estimate is the median of this many rounds, so one slow round doesn't switch the lookahead off...
PAIR_SAMPLES_KEPT = 5
# ...unless that round took this long, close to the 500 ms deadline: then it is the estimate at once. Three missed
# deadlines in a row forfeit the battle, and a median alone would let three slow rounds start.
OVERRUN_S = 0.35
# Every this many decisions in a row that skip the lookahead as too slow, time some pairs again.
# Nothing is timed while rounds are skipped, so without this a high estimate never comes down.
RETIME_EVERY = 2
# How many pairs that times. Each call has a fixed cost (building the battle, sampling sets), so a few pairs overstate
# the cost of a full round: 4 by about half. Fewer when, at the current estimate, they would take over RETIME_S.
RETIME_PAIRS = 16
RETIME_MIN_PAIRS = 4
RETIME_S = 0.15
# ``warm_up`` plays this many rounds, or stops after this long. A new Node process takes 2 to 9 times as long a pair
# until V8 has compiled the simulator.
WARM_UP_ROUNDS = 60
WARM_UP_S = 20.0
WARM_UP_MONS = (("garchomp", "earthquake"), ("tyranitar", "stoneedge"), ("gengar", "shadowball"),
                ("gyarados", "waterfall"), ("scizor", "bulletpunch"), ("starmie", "surf"))
# The Showdown subprocess gets slower after a few hundred battles; start a fresh one.
ENGINE_RECYCLE_BATTLES = 150


# What ``evaluate_state`` multiplies each of ``evaluation_components`` by. The hazard weight is already
# inside the hazard terms (HAZARD_WEIGHT); ``scripts/fit_evaluation.py`` fits these from game outcomes.
EVAL_WEIGHTS = {"material": 1.0, "boosts": 1.0, "hazards": 1.0, "matchup": 0.3}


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


def is_default_fast_sim(engine: object) -> bool:
    """True when ``engine`` is the fast sim that ``default_engine`` hands out because Showdown is not installed."""
    return isinstance(engine, DeterministicEngine) and not showdown_available()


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
        sweep_value: float = SWEEP_VALUE,
        monotone_eval: bool = True,
    ):
        super().__init__(name=name)
        self.sweep_value = sweep_value  # 0 gives the evaluation as it was before SWEEP_VALUE, for A/B runs
        # False gives the evaluation from before the monotone fix (the two #162 counterexamples), for A/B runs
        self.monotone_eval = monotone_eval
        self._engine = engine
        self.budget_ms = budget_ms
        self.max_samples = max_samples
        self.worst_case_weight = worst_case_weight
        self.fallback = DeterministicEngine(seed=42)
        self._pair_seconds = 0.0  # running estimate of one step_many pair's cost
        self._pair_samples: Deque[float] = deque(maxlen=PAIR_SAMPLES_KEPT)  # the last rounds' costs it comes from
        self._skipped_rounds = 0  # decisions in a row whose first round was too slow to start
        self._announced_engine = False
        self._calibrated = False
        self._owns_engine = engine is None
        self._battles = 0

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
        self._pair_samples.clear()
        self._skipped_rounds = 0

    def warm_up(self) -> None:
        """Starts the lookahead process and plays full rounds on it, so that it is at full speed for the first battle.
        ``arena.serve`` calls this before it accepts challenges; nothing else does."""
        self._calibrate_engine()
        engine = self.engine
        if not hasattr(engine, "step_many"):
            return
        start, rounds = time.perf_counter(), 0
        team1 = [_probe_mon(*m) for m in WARM_UP_MONS]
        team2 = [_probe_mon(*m) for m in reversed(WARM_UP_MONS)]
        try:
            while rounds < WARM_UP_ROUNDS and time.perf_counter() - start < WARM_UP_S:
                me, opp = team1[rounds % len(team1)], team2[rounds % len(team2)]
                s1 = BattleState("warm-up", 1, me, team1, opp, [opp], BattleField())
                s2 = BattleState("warm-up", 1, opp, team2, me, [me], BattleField())
                pairs = [(ours, theirs) for ours in s1.get_legal_actions() for theirs in self._replies(engine, s2)]
                began = time.perf_counter()
                engine.step_many(s1, s2, pairs)
                self._time_sample((time.perf_counter() - began) / len(pairs), len(pairs))
                rounds += 1
        except RuntimeError as e:
            logger.warning("%s: could not warm up the lookahead simulator: %s", self.name, (str(e).splitlines() or [""])[0])
            return
        logger.info("%s warmed up its lookahead simulator: %d rounds in %.1f s, %.2f ms a pair",
                    self.name, rounds, time.perf_counter() - start, self._pair_seconds * 1000)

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
        self._restart_estimate((time.perf_counter() - start) / len(pairs))

    def _restart_estimate(self, per_pair: float) -> None:
        """Makes one measurement the whole estimate, clamped to PAIR_SAMPLE_CAP_S."""
        self._pair_samples.clear()
        self._pair_seconds = min(per_pair, PAIR_SAMPLE_CAP_S)
        self._pair_samples.append(self._pair_seconds)

    def _time_sample(self, per_pair: float, pairs: int = 1) -> None:
        """Folds the cost a pair of one round of ``pairs`` into the estimate, the median of the last
        PAIR_SAMPLES_KEPT rounds. A round that took OVERRUN_S or more becomes the estimate at once, so the next
        decision does not repeat it against the clock."""
        if per_pair * pairs >= OVERRUN_S:
            self._restart_estimate(per_pair)
            return
        self._pair_samples.append(per_pair)
        self._pair_seconds = statistics.median(self._pair_samples)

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
    def _best_damage(attacker: PokemonState, defender: PokemonState, extra: Sequence[MoveInfo] = ()) -> float:
        """The most expected damage (accuracy included) one of ``attacker``'s moves, or of ``extra``, does to ``defender``."""
        moves = [*attacker.moves, *extra]
        return max((calculate_damage(attacker, defender, m) * m.accuracy for m in moves), default=0.0)

    @staticmethod
    def _turns_to_ko(attacker: PokemonState, defender: PokemonState, extra: List[MoveInfo] = ()) -> float:
        """Hits of ``attacker``'s best move (or one of ``extra``; expected damage, accuracy included) to KO ``defender``."""
        best = SearchBot._best_damage(attacker, defender, extra)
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
    def _boost_value(mon: Optional[PokemonState], monotone: bool = True) -> float:
        """What ``mon``'s stat stages are worth while it stays in: its attacking stat, Defense, Sp. Def and Speed.
        Drops cost at most ``BOOST_FLOOR`` unless ``monotone`` is False."""
        if mon is None or mon.is_fainted:
            return 0.0
        used = {m.category for m in mon.moves if m.base_power > 0} & {"physical", "special"}
        if len(used) == 1:
            attack = "atk" if "physical" in used else "spa"
        else:
            attack = "atk" if mon.stats.get("atk", 0) >= mon.stats.get("spa", 0) else "spa"
        doublings = sum(math.log2(calculate_stat_with_boost(1, mon.boosts.get(stat, 0))) for stat in (attack, "def", "spd", "spe"))
        value = BOOST_VALUE * doublings
        return (max(value, BOOST_FLOOR) if monotone else value) * mon.hp_fraction

    @staticmethod
    def _newly_ko_ceiling(boosted: float, plain: float, cap: int) -> int:
        """The highest HP, up to ``cap``, that ``boosted`` damage per hit KOs in SWEEP_HITS hits or fewer while ``plain`` damage
        does not KO as fast (0 if there is none). A target at or below it counts as threatened.

        Counting only the HPs in between would switch the penalty on and off as a target's HP rises, so more HP could score
        lower. Counting every HP up to the highest one makes it a single step that only falls as HP rises."""
        if boosted <= 0:
            return 0
        best = 0
        for hits in range(1, SWEEP_HITS + 1):
            hp = min(cap, math.floor(hits * boosted))
            if hp >= 1 and math.ceil(hp / boosted) < (math.ceil(hp / plain) if plain > 0 else math.inf):
                best = max(best, hp)
        return best

    def _sweep_value(self, attacker: Optional[PokemonState], targets: List[PokemonState]) -> float:
        """What ``attacker``'s raised Attack or Sp. Atk threatens among ``targets``: how many of them it newly KOs in SWEEP_HITS hits or fewer."""
        if not self.sweep_value or attacker is None or attacker.is_fainted or max(attacker.boosts.get("atk", 0), attacker.boosts.get("spa", 0)) <= 0:
            return 0.0
        plain = copy.copy(attacker)
        plain.boosts = {**attacker.boosts, "atk": min(0, attacker.boosts.get("atk", 0)), "spa": min(0, attacker.boosts.get("spa", 0))}
        extra = _guessed_moves(attacker)
        threatened = 0
        for target in targets:
            if target.is_fainted:
                continue
            if self.monotone_eval:
                ceiling = self._newly_ko_ceiling(
                    self._best_damage(attacker, target, extra), self._best_damage(plain, target, extra), max(target.max_hp, target.current_hp))
                threatened += target.current_hp <= ceiling
            else:
                boosted = self._turns_to_ko(attacker, target, extra)
                threatened += boosted <= SWEEP_HITS and boosted < self._turns_to_ko(plain, target, extra)
        return self.sweep_value * threatened * attacker.hp_fraction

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

    def evaluation_components(self, my_state: BattleState, opp_state: BattleState) -> Dict[str, float]:
        """The unweighted terms of ``evaluate_state``, from our side: ``material`` (HP and status of each
        side's team), ``boosts`` (active stat stages, and the Pokémon a raised attack newly threatens), ``hazards`` (entry hazards on their side minus
        ours) and ``matchup`` (who wins the active matchup)."""
        me, opp = my_state.active_pokemon, opp_state.active_pokemon
        field, team_size = my_state.field, len(my_state.team)
        matchup = 0.0
        if me and opp and not me.is_fainted and not opp.is_fainted:
            matchup = self._matchup(me, opp)
        return {
            "material": sum(map(self._mon_value, my_state.team)) - sum(map(self._mon_value, opp_state.team)),
            "boosts": self._boost_value(me, self.monotone_eval) - self._boost_value(opp, self.monotone_eval)
            + self._sweep_value(me, opp_state.team) - self._sweep_value(opp, my_state.team),
            "hazards": self._hazards_against(field.opponent_side_conditions, opp_state.team, opp, team_size)
            - self._hazards_against(field.side_conditions, my_state.team, me, team_size),
            "matchup": matchup,
        }

    def evaluate_state(self, my_state: BattleState, opp_state: BattleState) -> float:
        """Material and HP (with status) for each side, stat stages, entry hazards, and who wins the active matchup."""
        components = self.evaluation_components(my_state, opp_state)
        return sum(EVAL_WEIGHTS[name] * value for name, value in components.items())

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
                projected = len(pairs) * self._pair_seconds
                if projected > ROUND_CAP_S or start + projected > deadline:
                    if k > 0:
                        break  # this round wouldn't finish in time
                    # The first round may overrun the budget by half, but not the hard cap (the deadline is 2x the budget)
                    if projected > ROUND_CAP_S or start + projected > deadline + self.budget_ms / 2000.0:
                        self._skipped_rounds += 1
                        if self._skipped_rounds < RETIME_EVERY:
                            raise _OutOfTime(f"{len(pairs)} pairs at {self._pair_seconds * 1000:.2f} ms each")
                        # The estimate is stale: replace it with a fresh measurement and try again
                        probe = [(actions[i], replies[j]) for i, j in pairs[:max(RETIME_MIN_PAIRS, min(RETIME_PAIRS, int(RETIME_S / self._pair_seconds)))]]
                        engine.step_many(state, opp_state, probe)
                        self._restart_estimate((time.perf_counter() - start) / len(probe))
                        self._skipped_rounds = 0
                        start = time.perf_counter()
                        projected = len(pairs) * self._pair_seconds
                        if projected > ROUND_CAP_S or start + projected > deadline + self.budget_ms / 2000.0:
                            raise _OutOfTime(f"{len(pairs)} pairs at {self._pair_seconds * 1000:.2f} ms each (re-timed)")
                results = engine.step_many(state, opp_state, [(actions[i], replies[j]) for i, j in pairs])
                self._skipped_rounds = 0
                self._time_sample((time.perf_counter() - start) / len(pairs), len(pairs))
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
        on_fast_sim = self._owns_engine and is_default_fast_sim(engine)  # Showdown is not installed
        if on_fast_sim:
            self._record_fallback("no_showdown", "Showdown is not installed")
        reason, detail = None, ""
        if not getattr(engine, "alive", True):
            reason, detail = "engine_dead", "the lookahead process is not running"
        elif all(p.is_fainted for p in known):
            reason, detail = "no_known_opponent", "no opponent Pokémon the sim could play (its next one is unrevealed)"
        if reason is not None:
            if not on_fast_sim:  # already counted as no_showdown: it was on the fast sim anyway
                self._record_fallback(reason, detail)
            engine = self.fallback
        try:
            action = self._choose(engine, state, legal, deadline)
        except RuntimeError as e:  # the engine failed or is too slow here: decide on the fast sim
            if engine is self.fallback:
                raise
            self._record_fallback("too_slow" if isinstance(e, _OutOfTime) else "engine_failed", (str(e).splitlines() or [""])[0])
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
            # A forced switch is free: value each switch-in by its best move next turn. The simulator sends it
            # out without hazard damage, and the evaluation then stops charging the bench for it, so charge it here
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
                entry = self._hazard_cost(state.field.side_conditions, after.active_pokemon) if after.active_pokemon else 0.0
                values[action] = max(found.values(), default=-math.inf) - entry
            return max(values, key=values.get) if values else legal[0]
        values = self._search(engine, state, opp_state, legal, deadline)
        return self._pick(values, state.turn_number) if values else legal[0]

    @staticmethod
    def _pick(values: Dict[Action, float], turn: int) -> Action:
        """Best action, charging ``tera_cost(turn)`` for spending Terastallization.

        If every move is worth the same, none of them does anything: a switch within ``NOOP_SWITCH_MARGIN`` of that wins.
        """
        moves = [v for a, v in values.items() if a.is_move and not a.terastallize]
        switches = [a for a in values if a.is_switch]
        if len(moves) > 1 and switches and max(moves) - min(moves) < 1e-9:
            best = max(switches, key=values.get)
            if values[best] >= moves[0] - NOOP_SWITCH_MARGIN:
                return best
        cost = tera_cost(turn)
        return max(values, key=lambda action: values[action] - (cost if action.terastallize else 0.0))
