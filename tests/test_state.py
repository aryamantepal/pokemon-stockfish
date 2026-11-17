from pkmn_engine.state import BattleField, BattleState, MoveInfo, PokemonState


def create_dummy_pokemon(species: str, types: tuple[str, ...], hp: int = 100) -> PokemonState:
    return PokemonState(
        species=species,
        types=types,
        current_hp=hp,
        max_hp=100,
        stats={"hp": hp, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
        moves=[
            MoveInfo(id="flamethrower", name="Flamethrower", type="fire", base_power=90, accuracy=1.0, category="special"),
            MoveInfo(id="airslash", name="Air Slash", type="flying", base_power=75, accuracy=0.95, category="special"),
        ],
        tera_type="fire",
    )


def test_battle_state_legal_actions_normal_turn():
    p1 = create_dummy_pokemon("Charizard", ("fire", "flying"), hp=100)
    bench = create_dummy_pokemon("Blastoise", ("water",), hp=100)
    opp = create_dummy_pokemon("Venusaur", ("grass", "poison"), hp=100)

    state = BattleState(
        battle_id="b1",
        turn_number=1,
        active_pokemon=p1,
        team=[p1, bench],
        opponent_active=opp,
        opponent_revealed_team=[opp],
        field=BattleField(),
        can_terastallize=True,
    )

    actions = state.get_legal_actions()
    # Moves without tera (2), moves with tera (2), switches (1) = 5 actions
    move_actions = [a for a in actions if a.is_move]
    switch_actions = [a for a in actions if a.is_switch]

    assert len(move_actions) == 4
    assert len(switch_actions) == 1
    assert switch_actions[0].choice == "blastoise"


def test_battle_state_legal_actions_forced_switch():
    p1 = create_dummy_pokemon("Charizard", ("fire", "flying"), hp=0)  # fainted
    bench = create_dummy_pokemon("Blastoise", ("water",), hp=100)
    opp = create_dummy_pokemon("Venusaur", ("grass", "poison"), hp=100)

    state = BattleState(
        battle_id="b2",
        turn_number=2,
        active_pokemon=p1,
        team=[p1, bench],
        opponent_active=opp,
        opponent_revealed_team=[opp],
        field=BattleField(),
        force_switch=True,
    )

    actions = state.get_legal_actions()
    assert all(a.is_switch for a in actions)
    assert len(actions) == 1
    assert actions[0].choice == "blastoise"


def test_struggle_fallback_when_out_of_pp():
    p1 = create_dummy_pokemon("Charizard", ("fire", "flying"), hp=100)
    for m in p1.moves:
        m.current_pp = 0

    state = BattleState(
        battle_id="b3",
        turn_number=3,
        active_pokemon=p1,
        team=[p1],
        opponent_active=create_dummy_pokemon("Venusaur", ("grass", "poison")),
        opponent_revealed_team=[],
        field=BattleField(),
    )

    actions = state.get_legal_actions()
    assert len(actions) == 1
    assert actions[0].choice == "struggle"


def test_effective_types_and_hp_fraction():
    p = create_dummy_pokemon("Dragonite", ("dragon", "flying"), hp=50)
    assert p.hp_fraction == 0.5
    assert p.effective_types == ("dragon", "flying")

    p.terastallized = True
    p.tera_type = "normal"
    assert p.effective_types == ("normal",)

    p.current_hp = 0
    assert p.is_fainted is True
    assert p.hp_fraction == 0.0


def test_a_move_with_unknown_pp_is_legal():
    # Showdown's simulator reports no PP for some of the opponent's moves; that used to crash on None > 0.
    p1 = create_dummy_pokemon("Charizard", ("fire", "flying"), hp=100)
    p1.moves[0].current_pp = None
    state = BattleState(
        battle_id="b4",
        turn_number=3,
        active_pokemon=p1,
        team=[p1],
        opponent_active=create_dummy_pokemon("Venusaur", ("grass", "poison")),
        opponent_revealed_team=[],
        field=BattleField(),
    )
    assert p1.moves[0].id in [a.choice for a in state.get_legal_actions()]
