"""PokeChamp: prompts, search with heuristic roles, LLM roles, and the whole agent.

Every test here runs without an API key and costs nothing. Run just these with
``pytest tests/test_pokechamp.py -v``.
"""

import re

import pytest

from agents.pokechamp import prompts, search
from agents.pokechamp.agent import PokeChampAgent
from agents.pokechamp.fake_llm import FakeLLM
from arena.llm import LLMError
from pkmn_engine.action import Action
from pkmn_engine.deterministic import DeterministicEngine, StepResult
from pkmn_engine.showdown_sim import ShowdownSimEngine
from pkmn_engine.showdown_sim import available as showdown_available
from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState

STATS = {"hp": 200, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100}


def mon(species, types, hp=200, spe=100, spa=100, moves=()):
    return PokemonState(species=species, types=types, current_hp=hp, max_hp=200,
                        stats={**STATS, "spe": spe, "spa": spa}, moves=list(moves))


def move(id, type, power=80):
    return MoveInfo(id=id, name=id, type=type, base_power=power, accuracy=1.0, category="special")


def lethal_position():
    """Gengar outspeeds and KOs a 180 HP Alakazam with Shadow Ball; Tackle (about 110 damage) doesn't."""
    gengar = mon("Gengar", ("ghost",), spe=300, spa=350, moves=[move("shadowball", "ghost"), move("tackle", "normal", 40)])
    alakazam = mon("Alakazam", ("psychic",), hp=180, spe=250, moves=[move("psychic", "psychic", 90)])
    return BattleState("b1", 1, gengar, [gengar], alakazam, [alakazam], BattleField())


# --- Free tools you get for nothing ------------------------------------------


def test_fake_llm_replays_its_script_and_records_calls():
    llm = FakeLLM(["first", "second"])
    assert llm.chat([{"role": "user", "content": "hi"}], meta={"role": "propose"}).text == "first"
    assert llm.chat([]).text == "second"
    assert [c.meta for c in llm.calls] == [{"role": "propose"}, {}]
    with pytest.raises(LLMError):
        llm.chat([])


def test_agent_plays_heuristic_bot_once_the_budget_is_gone():
    llm = FakeLLM()
    llm.budget_exhausted = True
    agent = PokeChampAgent(llm=llm)
    agent.reset("b1")
    state = lethal_position()
    assert agent.choose_action(state) in state.get_legal_actions()
    assert agent.fallback_used


# --- Step 1: prompts.py ------------------------------------------------------


def test_parse_actions_keeps_legal_actions_in_order():
    state = lethal_position()
    actions = prompts.parse_actions("1. Tackle\n2. Shadow Ball\n3. Hyper Beam", state)
    assert [a.choice for a in actions] == ["tackle", "shadowball"]  # Hyper Beam isn't legal


def test_parse_score_reads_a_number_out_of_prose():
    assert prompts.parse_score("Score: 0.75 because Gengar is ahead") == pytest.approx(0.75)


def test_describe_mentions_both_actives_and_hp():
    text = prompts.describe(lethal_position())
    assert "Gengar" in text and "Alakazam" in text and "180" in text


# --- Step 2: search with heuristic roles (no LLM) ----------------------------


def test_depth_1_heuristic_search_finds_the_ko():
    engine = DeterministicEngine(seed=42)
    action = search.minimax(lethal_position(), 1, search.heuristic_roles(engine), engine)
    assert action == Action.create_move("shadowball")


def test_depth_0_search_is_just_the_evaluation():
    engine = DeterministicEngine(seed=42)
    roles = search.heuristic_roles(engine)
    state = lethal_position()
    opp = search.opponent_view(state)
    assert search.search(engine, state, opp, 0, roles) == roles.evaluate(state, opp)


# --- Step 3: the LLM roles, counted with FakeLLM ------------------------------


def test_count_llm_calls_for_one_decision():
    """Fixed scripts: propose 2 moves, predict 1 reply, score every leaf 0.5. How many calls is that?"""
    def reply(messages):
        ask = messages[-1]["content"].lower()  # every prompt describes the battle, so match the ask itself
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return "0.5"
        return "shadowball\ntackle"

    llm = FakeLLM(reply)
    engine = DeterministicEngine(seed=42)
    search.minimax(lethal_position(), 1, search.llm_roles(llm), engine)
    # One propose and one predict at the root (the opponent's options don't depend on ours), and one
    # evaluate for the Tackle leaf: the Shadow Ball leaf ends the battle, so it never reaches evaluate.
    assert [c.meta["role"] for c in llm.calls] == ["propose", "predict", "evaluate"]


def test_search_prefers_the_ko_now_over_one_next_turn():
    """Tackle listed first and a KO either way by turn 2: the sooner win has to score higher."""
    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask:
            return "0.5"
        return "tackle\nshadowball"

    action = search.minimax(lethal_position(), 2, search.llm_roles(FakeLLM(reply)), DeterministicEngine(seed=42))
    assert action == Action.create_move("shadowball")


def test_leaf_scores_come_back_in_order_when_sent_in_parallel():
    def reply(messages):  # the score is the opponent's HP in tenths, so each position's answer differs
        hp = int(re.search(r"Opponent active: \S+ \(\w+\) (\d+)/", messages[-1]["content"]).group(1))
        return str(hp / 1000)

    states = []
    for hp in (10, 50, 90, 130, 170):
        state = lethal_position()
        state.opponent_active.current_hp = hp
        states.append(state)
    llm = FakeLLM(reply)
    assert search.evaluate_leaves(llm, states) == [0.01, 0.05, 0.09, 0.13, 0.17]
    assert len(llm.calls) == 5


# --- Fixes from the first live battle -----------------------------------------


def test_parse_actions_finds_a_legal_name_inside_extra_words():
    state = lethal_position()
    reply = "1. shadowball (ghost, 80 BP)\n2. gengar tackle\n3. Use Psychic"
    assert [a.choice for a in prompts.parse_actions(reply, state)] == ["shadowball", "tackle"]


def test_parse_actions_prefers_the_longer_of_two_overlapping_names():
    state = lethal_position()
    state.active_pokemon.moves.append(move("psychicnoise", "psychic", 75))
    state.active_pokemon.moves.append(move("psychic", "psychic", 90))
    assert [a.choice for a in prompts.parse_actions("psychicnoise, for the heal block", state)] == ["psychicnoise"]


def test_placeholder_moves_read_as_unrevealed_attacks():
    state = lethal_position()
    state.opponent_active.moves = []  # nothing revealed yet, so the opponent's view gets a guessed attack
    opp = search.opponent_view(state)
    text = prompts.predict_prompt(opp)[1]["content"]
    guesses = [a.choice for a in opp.get_legal_actions() if a.choice.startswith("guess")]
    assert guesses, "opponent_view should add a guessed attack for unrevealed moves"
    assert f"{guesses[0]} (an unrevealed" in text


def test_evaluate_prompt_anchors_the_scale():
    text = prompts.evaluate_prompt(lethal_position())[1]["content"]
    assert "from 1 to 100" in text and "Start at 50" in text and "Reply only with the number" in text


def test_parse_score_reads_the_1_to_100_scale():
    assert prompts.parse_score("73") == pytest.approx(0.73)
    assert prompts.parse_score("0.4") == pytest.approx(0.4)
    assert prompts.parse_score("150") == 1.0
    assert prompts.parse_score("1") == pytest.approx(0.01)  # the bottom of 1-100, not a sure win


def tera_position():
    state = lethal_position()
    state.can_terastallize = True
    return state


def test_a_bare_move_name_is_the_plain_move_even_when_tera_is_available():
    actions = prompts.parse_actions("shadowball\ntackle", tera_position())
    assert [(a.choice, a.terastallize) for a in actions] == [("shadowball", False), ("tackle", False)]


def test_a_move_followed_by_tera_terastallizes():
    actions = prompts.parse_actions("1. shadowball tera\n2. shadowball", tera_position())
    assert [(a.choice, a.terastallize) for a in actions] == [("shadowball", True), ("shadowball", False)]


def test_tera_mentioned_in_passing_does_not_terastallize():
    actions = prompts.parse_actions("shadowball (no tera)\ntackle, saving tera", tera_position())
    assert [(a.choice, a.terastallize) for a in actions] == [("shadowball", False), ("tackle", False)]


def test_propose_prompt_explains_how_to_terastallize():
    text = prompts.propose_prompt(tera_position())[1]["content"]
    assert "'tera' after it" in text
    assert "'tera' after it" not in prompts.propose_prompt(lethal_position())[1]["content"]


def test_describe_gives_damage_calc_and_speed_both_ways():
    text = prompts.describe(lethal_position())
    assert "Damage calc, your Gengar vs Alakazam: shadowball: about" in text
    assert "1 turn to KO" in text  # Shadow Ball KOs the 180 HP Alakazam
    assert "Damage calc, their Alakazam vs your Gengar: psychic:" in text
    assert "Speed: you move first." in text


def test_a_forced_switch_costs_one_llm_call():
    alakazam = lethal_position().opponent_active
    fainted = mon("Mew", ("psychic",), hp=0)
    bench = [mon("Garchomp", ("dragon", "ground")), mon("Corviknight", ("flying", "steel"))]
    state = BattleState("b1", 3, fainted, [fainted, *bench], alakazam, [alakazam], BattleField(), force_switch=True)
    llm = FakeLLM(lambda messages: "corviknight\ngarchomp")
    agent = PokeChampAgent(llm=llm)
    agent.reset("b1")
    assert agent.choose_action(state) == Action.create_switch("corviknight")
    assert [c.meta["role"] for c in llm.calls] == ["propose"]


def test_no_opponent_replies_scores_the_position_instead_of_a_sure_win():
    engine = DeterministicEngine(seed=42)
    heuristic = search.heuristic_roles(engine)
    roles = search.Roles(propose=heuristic.propose, predict=lambda opp_state: [], evaluate=lambda s, o: 0.4)
    state = lethal_position()
    assert search.search(engine, state, search.opponent_view(state), 1, roles) == 0.4


# --- The last revealed opponent is not always the last one (#124) -------------


def early_ko_position(team_size):
    """``lethal_position``, but the opponent has shown only Alakazam out of ``team_size``."""
    state = lethal_position()
    state.opponent_team_size = team_size
    return state


def scored_leaves(position, depth, engine):
    """Every value the root saw, and the opponent's living revealed Pokémon in each scored leaf."""
    leaves = []

    def evaluate(messages):
        leaves.append(messages[-1]["content"])
        return "50"

    def reply(messages):
        ask = messages[-1]["content"].lower()
        if "most likely to choose" in ask:
            return "psychic"
        if "probability" in ask or "score" in ask:
            return evaluate(messages)
        return "shadowball\ntackle"

    llm = FakeLLM(reply)
    roles = search.llm_roles(llm)
    values = search._action_values(engine, position, search.opponent_view(position), depth, roles)
    return dict((search.describe_action(a), v) for a, v in values), leaves


def test_a_ko_with_hidden_teammates_left_is_scored_not_a_win():
    values, leaves = scored_leaves(early_ko_position(6), 1, DeterministicEngine(seed=42))
    assert all(0 <= v <= 1 for v in values.values()), values
    assert len(leaves) == 2  # the Shadow Ball KO is a leaf like the Tackle one
    assert any("Opponent active: Alakazam (psychic) 0/200" in leaf for leaf in leaves)


def test_the_final_ko_of_a_complete_team_is_still_a_win():
    for team_size in (None, 1):
        values, _ = scored_leaves(early_ko_position(team_size), 1, DeterministicEngine(seed=42))
        assert values["move:shadowball"] > 1000


def test_search_goes_on_after_the_last_revealed_opponent_faints():
    values, leaves = scored_leaves(early_ko_position(6), 2, DeterministicEngine(seed=42))
    assert all(0 <= v <= 1 for v in values.values()), values
    assert any("Opponent active: Alakazam (psychic) 0/200" in leaf for leaf in leaves)


def test_describe_counts_the_opponents_not_seen_yet():
    assert "Opponent Pokémon not seen yet: 5" in prompts.describe(early_ko_position(6))
    assert "not seen yet" not in prompts.describe(lethal_position())


# --- Opponent replies the engine can play (#126) ------------------------------

needs_showdown = pytest.mark.skipif(not showdown_available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def test_on_the_fast_sim_unrevealed_moves_are_still_guessed_attacks():
    state = lethal_position()
    state.opponent_active.moves = []
    opp = search.opponent_view(state, DeterministicEngine(seed=1))
    assert {a.choice for a in opp.get_legal_actions()} == {"guesspsychic"}


def unrevealed_tyranitar():
    """Garchomp against a Tyranitar and a Volcarona that have shown no moves and no item."""
    full = {"hp": 300, "atk": 250, "def": 200, "spa": 200, "spd": 200, "spe": 200}
    garchomp = PokemonState("garchomp", ("dragon", "ground"), 300, 300, stats=dict(full), level=80, ability="roughskin", item="",
                            moves=[MoveInfo("swordsdance", "Swords Dance", "normal", 0, 1.0, "status"),
                                   MoveInfo("earthquake", "Earthquake", "ground", 100, 1.0, "physical")])
    tyranitar = PokemonState("tyranitar", ("rock", "dark"), 300, 300, stats=dict(full), level=80, item="unknown_item")
    volcarona = PokemonState("volcarona", ("bug", "fire"), 300, 300, stats=dict(full), level=80, item="unknown_item")
    return BattleState("b126", 3, garchomp, [garchomp], tyranitar, [tyranitar, volcarona], BattleField())


class Recording:
    """A Showdown engine that keeps every step it plays: the opponent's view, its reply, the result."""

    def __init__(self, engine):
        self.engine, self.steps = engine, []
        self.sample_sets = engine.sample_sets

    def step(self, s1, s2, a1, a2):
        result = self.engine.step(s1, s2, a1, a2)
        self.steps.append((s2, a2, result))
        return result


def sampled_names(text):
    return re.findall(r"\b([a-z0-9]+) \(not revealed yet", text)


def every_reply_llm():
    """Proposes Swords Dance, predicts every move the prompt offers plus a switch, scores every leaf 50."""
    def reply(messages):
        text = messages[-1]["content"]
        if "most likely to choose" in text:
            offered = next(line for line in text.splitlines() if line.startswith("Moves: "))
            return "\n".join(re.findall(r"(?:Moves: |\), |^)([a-z0-9]+)", offered) + ["volcarona"])
        return "swordsdance" if "best actions" in text else "50"
    return FakeLLM(reply)


def assert_replies_were_played(recording):
    """Showdown took every reply as given, and a Tyranitar move reply spent that move's PP and no other's."""
    assert recording.steps
    for opp_view, reply, result in recording.steps:
        assert result.defaulted == (False, False), search.describe_action(reply)
        before = opp_view.active_pokemon
        after = result.state2.team[opp_view.team.index(before)]
        if reply.is_move and before.species == "tyranitar" and not after.is_fainted:
            spent = {m.id: b.current_pp - m.current_pp for m, b in zip(after.moves, before.moves)}
            assert spent == {m.id: int(m.id == reply.choice) for m in before.moves}, (reply.choice, spent)


@needs_showdown
def test_on_showdown_the_opponent_view_offers_sampled_moves_it_can_play():
    state = unrevealed_tyranitar()
    with ShowdownSimEngine(seed=3) as engine:
        opp = search.opponent_view(state, engine)
    tyranitar, volcarona = opp.team
    assert len(tyranitar.moves) == 4 and all(m.sampled for m in tyranitar.moves)
    assert len(volcarona.moves) == 4 and all(m.sampled for m in volcarona.moves)
    assert tyranitar.item_sampled and tyranitar.item not in ("", "unknown_item")
    # the rest of the set too, so every step of the decision plays this one set (Tyranitar's roles: Sand Stream, Tera Ghost or Rock)
    assert (tyranitar.ability, tyranitar.ability_sampled) == ("sandstream", True)
    assert tyranitar.tera_type in ("ghost", "rock") and tyranitar.tera_sampled
    assert volcarona.ability_sampled and volcarona.tera_sampled and volcarona.ability and volcarona.tera_type
    assert not state.opponent_revealed_team[0].ability_sampled and state.opponent_revealed_team[0].ability is None  # the view is a copy
    choices = {a.choice for a in opp.get_legal_actions()}
    assert choices == {m.id for m in tyranitar.moves} | {"volcarona"}
    text = prompts.predict_prompt(opp)[1]["content"]
    assert set(sampled_names(text)) == {m.id for m in tyranitar.moves}
    assert f"item {tyranitar.item} (a guess)" in text and "ability sandstream (a guess)" in text


@needs_showdown
def test_protect_streaks_survive_the_sampled_opponent_view():
    """Both actives used Protect last turn. With a whole sampled set written into the opponent view, step draws nothing,
    and each side's second Protect in a row still works about 1 time in 3, not every time."""
    def status(id):
        return MoveInfo(id, id, "normal", 0, 1.0, "status", priority=4 if id == "protect" else 0)
    tail = PokemonState("screamtail", ("fairy", "psychic"), 200, 200, stats=dict(STATS), level=80, ability="protosynthesis",
                        item="leftovers", tera_type="fairy", protect_counter=1, active_turns=3,
                        moves=[status("protect"), MoveInfo("playrough", "Play Rough", "fairy", 90, 0.9, "physical"),
                               status("wish"), status("encore")])
    vaporeon = PokemonState("vaporeon", ("water",), 200, 200, stats=dict(STATS), level=80, item="unknown_item",
                            protect_counter=1, active_turns=3, moves=[status("protect")])
    state = BattleState("b107", 5, tail, [tail], vaporeon, [vaporeon], BattleField())
    with ShowdownSimEngine(seed=7) as engine:
        opp = search.opponent_view(state, engine)
        theirs = opp.active_pokemon
        assert theirs.ability_sampled and theirs.tera_sampled and len(theirs.moves) == 4
        assert (theirs.protect_counter, theirs.active_turns) == (1, 3) and opp.opponent_active is tail
        attack = next(m.id for m in theirs.moves if m.base_power > 0)
        engine.sampler_stats(reset=True)
        ours = [engine.step(state, opp, Action.create_move("protect"), Action.create_move(attack)).state1.active_pokemon
                for _ in range(90)]
        their = [engine.step(state, opp, Action.create_move("playrough"), Action.create_move("protect")).state2.active_pokemon
                 for _ in range(90)]
        assert engine.sampler_stats()["step"].get("draws", 0) == 0  # both sets were played as written
    for after in (ours, their):
        assert {p.protect_counter for p in after} == {0, 2}  # 2 when the Protect worked, 0 when it failed
        assert 15 <= sum(p.protect_counter == 2 for p in after) <= 45  # about 1 in 3; a lost streak would make it 90


@needs_showdown
def test_pokechamp_minimax_plays_the_replies_it_predicts():
    state = unrevealed_tyranitar()
    llm = every_reply_llm()
    trace = llm.decision_trace = search.DecisionTrace()
    with ShowdownSimEngine(seed=5) as engine:
        recording = Recording(engine)
        assert search.minimax(state, 1, search.llm_roles(llm), recording) in state.get_legal_actions()
    assert_replies_were_played(recording)
    root_replies = {a.choice for a in trace.replies}
    assert len(root_replies - {"volcarona"}) >= 2  # the LLM picked sampled moves, and they were offered as replies
    assert root_replies <= {a.choice for _, a, _ in recording.steps}


def test_mixed_reduce_weights_worst_case_against_mean():
    assert search.mixed_reduce(1.0) is min
    assert search.mixed_reduce(0.5)([0.0, 10.0]) == 2.5
    assert search.mixed_reduce(0.0)([0.0, 10.0, 20.0]) == 10.0


def test_samples_average_each_pair_over_step_many_rounds():
    """Each sample is one ``step_many`` round for every pair, and a pair's leaf value is the mean."""

    class Counting:
        def __init__(self):
            self.rounds = 0

        def step_many(self, s1, s2, pairs):
            self.rounds += 1
            return [StepResult(state1=s1, state2=s2, winner=None) for _ in pairs]

    engine = Counting()
    scores = iter(range(100))
    roles = search.Roles(
        propose=lambda state: [Action.create_move("a"), Action.create_move("b")],
        predict=lambda opp: [Action.create_move("x")],
        evaluate=lambda state, opp: float(next(scores)),
    )
    values = search._action_values(engine, object(), object(), 1, roles, samples=3)
    assert engine.rounds == 3
    # Leaves come back round by round: a gets 0, 2, 4 and b gets 1, 3, 5
    assert [v for _, v in values] == [2.0, 3.0]


def test_one_leaf_per_pair_scores_the_first_unfinished_sim_for_all_of_them():
    class Counting:
        def step_many(self, s1, s2, pairs):
            return [StepResult(state1=s1, state2=s2, winner=None) for _ in pairs]

    calls = []
    roles = search.Roles(
        propose=lambda state: [Action.create_move("a"), Action.create_move("b")],
        predict=lambda opp: [Action.create_move("x")],
        evaluate=lambda state, opp: 0.0,
        evaluate_many=lambda positions: calls.append(len(positions)) or [0.25, 0.75][:len(positions)],
        one_leaf_per_pair=True,
    )
    values = search._action_values(Counting(), object(), object(), 1, roles, samples=8)
    assert calls == [2]  # one leaf per pair, not 16
    assert [v for _, v in values] == [0.25, 0.75]


def test_llm_roles_score_one_leaf_per_pair():
    import agents.pokechamp.search as search
    from agents.pokechamp.fake_llm import FakeLLM

    assert search.LEAF_WORKERS == 8
    assert search.llm_roles(FakeLLM(lambda m: "50")).one_leaf_per_pair
