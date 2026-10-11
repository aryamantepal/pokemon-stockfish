from pkmn_engine.action import Action, ActionType


def test_create_move_action():
    action = Action.create_move("Earthquake")
    assert action.type == ActionType.MOVE
    assert action.choice == "earthquake"
    assert action.is_move is True
    assert action.is_switch is False
    assert action.terastallize is False
    assert "MOVE" in repr(action)
    assert "earthquake" in repr(action)



def test_create_move_with_tera():
    action = Action.create_move("Thunderbolt", terastallize=True)
    assert action.choice == "thunderbolt"
    assert action.terastallize is True
    assert "[Tera]" in repr(action)


def test_create_switch_action():
    action = Action.create_switch("Charizard")
    assert action.type == ActionType.SWITCH
    assert action.choice == "charizard"
    assert action.is_move is False
    assert action.is_switch is True
    assert action.terastallize is False
    assert "SWITCH" in repr(action)
