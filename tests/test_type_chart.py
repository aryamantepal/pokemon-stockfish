from pkmn_engine.data.type_chart import get_type_multiplier


def test_type_neutral():
    assert get_type_multiplier("normal", ("normal",)) == 1.0
    assert get_type_multiplier("fire", ("normal",)) == 1.0


def test_type_super_effective():
    assert get_type_multiplier("water", ("fire",)) == 2.0
    assert get_type_multiplier("electric", ("water",)) == 2.0
    assert get_type_multiplier("ice", ("dragon", "flying")) == 4.0  # 4x weakness


def test_type_resisted():
    assert get_type_multiplier("fire", ("water",)) == 0.5
    assert get_type_multiplier("grass", ("fire", "flying")) == 0.25  # 0.25x double resist


def test_type_immunity():
    assert get_type_multiplier("ground", ("flying",)) == 0.0
    assert get_type_multiplier("ghost", ("normal",)) == 0.0
    assert get_type_multiplier("dragon", ("fairy",)) == 0.0
    assert get_type_multiplier("electric", ("ground",)) == 0.0
