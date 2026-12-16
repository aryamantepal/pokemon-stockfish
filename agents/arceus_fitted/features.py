"""SearchBot's leaf score split into nine terms, so a handful of weights can be fitted to battle outcomes.

``SearchBot.evaluate_state`` is ``material + boosts + hazards + 0.3 * matchup`` (``EVAL_WEIGHTS``). Here ``material``
is split into the Pokémon left, their HP and their status, ``boosts`` into stat stages and the setup-sweep threat,
and two terms the hand-tuned score lacks are added: the HP of the two actives, and who is faster. ``HAND_WEIGHTS``
reproduces ``evaluate_state`` exactly (``tests/test_arceus_fitted.py``).

The opponent in a leaf has only the Pokémon it has revealed, as in the search (#202 found that counting the unseen ones
shifted every leaf of one decision equally and was most of that net's offline edge). ``revealed`` is how many that is.
It is the same for every leaf of a decision, so it can only soak up a shift between decisions: it is fitted but never
used when a leaf is scored.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from agents.v1_search.agent import EVAL_WEIGHTS, SearchBot
from pkmn_engine.damage_calc import effective_speed
from pkmn_engine.state import BattleState, PokemonState

# The terms a leaf is scored by, then the nuisance column that is fitted but never scored.
TERMS = ("alive", "hp", "status", "active_hp", "boosts", "sweep", "hazards", "matchup", "faster")
NUISANCE = ("revealed",)
COLUMNS = TERMS + NUISANCE

# ``evaluate_state`` as weights on TERMS. ``material`` = alive + hp + status.
HAND_WEIGHTS: Dict[str, float] = {
    "alive": EVAL_WEIGHTS["material"], "hp": EVAL_WEIGHTS["material"], "status": EVAL_WEIGHTS["material"],
    "active_hp": 0.0, "boosts": EVAL_WEIGHTS["boosts"], "sweep": EVAL_WEIGHTS["boosts"],
    "hazards": EVAL_WEIGHTS["hazards"], "matchup": EVAL_WEIGHTS["matchup"], "faster": 0.0,
}


def _team(bot: SearchBot, team: List[PokemonState]) -> Tuple[int, float, float]:
    alive = [p for p in team if not p.is_fainted]
    hp = sum(p.hp_fraction for p in alive)
    status = -sum(1.0 + p.hp_fraction - bot._mon_value(p) for p in alive)  # minus the status penalties
    return len(alive), hp, status


def leaf_features(bot: SearchBot, my_state: BattleState, opp_state: BattleState) -> List[float]:
    """The ``COLUMNS`` of one position, from our side: ours minus the opponent's, as ``SearchBot.evaluation_components`` has them."""
    me, opp = my_state.active_pokemon, opp_state.active_pokemon
    mine, theirs = _team(bot, my_state.team), _team(bot, opp_state.team)
    both = me is not None and opp is not None and not me.is_fainted and not opp.is_fainted
    field, team_size = my_state.field, len(my_state.team)
    mono = bot.monotone_eval
    return [
        float(mine[0] - theirs[0]),
        mine[1] - theirs[1],
        mine[2] - theirs[2],
        (me.hp_fraction if me and not me.is_fainted else 0.0) - (opp.hp_fraction if opp and not opp.is_fainted else 0.0),
        bot._boost_value(me, mono) - bot._boost_value(opp, mono),
        bot._sweep_value(me, opp_state.team) - bot._sweep_value(opp, my_state.team),
        bot._hazards_against(field.opponent_side_conditions, opp_state.team, opp, team_size)
        - bot._hazards_against(field.side_conditions, my_state.team, me, team_size),
        bot._matchup(me, opp) if me is not None and opp is not None and both else 0.0,
        (1.0 if effective_speed(me) > effective_speed(opp) else -1.0) if me is not None and opp is not None and both else 0.0,
        float(len(opp_state.team)),
    ]
