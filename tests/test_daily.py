import pytest
from pkmn_engine.daily import (
    generate_daily_draft_pool,
    get_boss_team,
    validate_draft_selection,
)


def test_boss_team_red():
    team = get_boss_team("red")
    assert len(team) == 6
    species = [p.species for p in team]
    assert "Red-Pikachu" in species
    assert "Red-Charizard" in species
    assert "Red-Blastoise" in species
    assert "Red-Venusaur" in species
    assert "Red-Snorlax" in species
    assert "Red-Lapras" in species


def test_daily_draft_determinism():
    pool1 = generate_daily_draft_pool("2026-10-11")
    pool2 = generate_daily_draft_pool("2026-10-11")

    assert len(pool1) == 12
    assert len(pool2) == 12
    assert [p.species for p in pool1] == [p.species for p in pool2]


def test_daily_draft_date_divergence():
    pool_day1 = generate_daily_draft_pool("2026-10-11")
    pool_day2 = generate_daily_draft_pool("2026-10-12")

    # Different dates should produce different draft combinations or orderings
    assert [p.species for p in pool_day1] != [p.species for p in pool_day2]


def test_draft_selection_valid():
    pool = generate_daily_draft_pool("2026-10-11")
    chosen = [p.species for p in pool[:6]]

    selected_team = validate_draft_selection(pool, chosen)
    assert len(selected_team) == 6
    assert [p.species for p in selected_team] == chosen


def test_draft_selection_invalid_count():
    pool = generate_daily_draft_pool("2026-10-11")
    with pytest.raises(ValueError) as exc:
        validate_draft_selection(pool, [p.species for p in pool[:5]])  # Only 5
    assert "exactly 6 Pokémon" in str(exc.value)


def test_draft_selection_duplicates():
    pool = generate_daily_draft_pool("2026-10-11")
    duplicate_pick = [pool[0].species] * 6
    with pytest.raises(ValueError) as exc:
        validate_draft_selection(pool, duplicate_pick)
    assert "unique" in str(exc.value)


def test_draft_selection_unoffered_mon():
    pool = generate_daily_draft_pool("2026-10-11")
    picks = [p.species for p in pool[:5]] + ["Mewtwo"]  # Mewtwo not in pool
    with pytest.raises(ValueError) as exc:
        validate_draft_selection(pool, picks)
    assert "not found in the offered draft pool" in str(exc.value)
