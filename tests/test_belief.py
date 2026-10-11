from pkmn_engine.belief import BeliefState


def test_belief_state_move_reveal():
    state = BeliefState()
    state.update_move_revealed("Great Tusk", "headlongrush")
    state.update_move_revealed("Great Tusk", "closecombat")

    belief = state.get_belief("Great Tusk")
    assert "headlongrush" in belief.revealed_moves
    assert "closecombat" in belief.revealed_moves
    assert len(belief.revealed_moves) == 2


def test_belief_hazard_damage_eliminates_boots():
    state = BeliefState()
    # Opponent takes hazard damage -> not wearing Heavy-Duty Boots
    state.update_hazard_damage("Dragonite", took_damage=True)

    belief = state.get_belief("Dragonite")
    assert "heavy-duty boots" not in belief.item_probabilities
    # Probabilities should still sum to 1.0
    assert abs(sum(belief.item_probabilities.values()) - 1.0) < 1e-5


def test_belief_hazard_entry_infers_boots():
    state = BeliefState()
    # Opponent took 0 hazard damage -> Wearing Heavy-Duty Boots
    state.update_hazard_damage("Volcarona", took_damage=False)

    belief = state.get_belief("Volcarona")
    assert belief.most_likely_item == "heavy-duty boots"
    assert belief.item_probabilities.get("heavy-duty boots") == 1.0


def test_belief_speed_observation_infers_scarf():
    state = BeliefState()
    # Outspeeds 350 speed while having base 80 (max natural speed ~284)
    state.update_speed_observation("Landorus-Therian", outsped_speed=350, base_speed=91)

    belief = state.get_belief("Landorus-Therian")
    assert belief.most_likely_item == "choice scarf"
