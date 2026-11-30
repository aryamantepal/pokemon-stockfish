"""Data invariants, checked exhaustively (every lineup, every type pair) and against Showdown's own data.

The type chart and every trainer's stats are compared with what Pokémon Showdown computes (needs Node and a
built Showdown, ``pkmn_engine.showdown_sim.available``); the dex and lineup checks need nothing.
"""

import json
import subprocess
from pathlib import Path

import pytest

from pkmn_engine.bosses import (EV_TOTAL, MAX_EVS, STAT_KEYS, _dex, calculate_stats, focused_evs, get_boss,
                                list_bosses, showdown_team)
from pkmn_engine.data.type_chart import TYPE_CHART
from pkmn_engine.showdown_sim import SHOWDOWN_DIR, available

ORACLE = Path(__file__).with_name("showdown_oracle.js")
needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


def oracle(command, payload=None):
    proc = subprocess.run(["node", str(ORACLE), str(SHOWDOWN_DIR), command], input=json.dumps(payload or {}),
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


@needs_showdown
def test_type_chart_equals_showdowns_for_all_324_pairs():
    """EXHAUSTIVE (18 x 18) against Showdown's typechart: every multiplier, including the neutral ones missing from our table."""
    truth = oracle("typechart")
    types = sorted(TYPE_CHART)
    from pkmn_engine.data.type_chart import get_type_multiplier

    for atk in types:
        for dfn in types:
            assert get_type_multiplier(atk, [dfn]) == truth[atk][dfn], (atk, dfn)


def all_lineups():
    return [(b, level) for b in list_bosses() for level in (None, 50, 100)]


@needs_showdown
def test_every_trainer_pokemon_has_the_stats_showdown_computes():
    """EXHAUSTIVE over every lineup and level rule (8 x 3 teams): HP, types and each stat equal Showdown's."""
    payload = {f"{b}:{level}": showdown_team(b, level) for b, level in all_lineups()}
    truth = oracle("stats", payload)
    checked = 0
    for b, level in all_lineups():
        boss = get_boss(b)
        for mon, real in zip(boss.team, truth[f"{b}:{level}"]):
            lvl = level or mon.level
            entry = next(e for e in boss.sets if e["species"] == real["species"] and e["level"] == mon.level)
            from pkmn_engine.bosses import _per_stat

            base = _dex()["species"][real["species"]]["baseStats"]
            evs = focused_evs(base, mon.moves) if boss.rules.get("evs") == "focused" else _per_stat(boss.rules.get("evs"), 0)
            mine = calculate_stats(base, lvl, _per_stat(boss.rules.get("ivs"), 31), evs)
            assert mine["hp"] == real["maxhp"], (b, level, real["species"])
            assert {k: v for k, v in mine.items() if k != "hp"} == real["stats"], (b, level, real["species"])
            assert [t.lower() for t in real["types"]] == list(mon.types)
            assert [m.id for m in mon.moves] == real["moves"]
            checked += 1
    assert checked > 100


def test_every_lineup_is_valid_against_the_dex():
    """EXHAUSTIVE over every boss: species and moves exist, no move Gen 9 removed, legal level and EVs."""
    dex = _dex()
    for boss_id in list_bosses():
        boss = get_boss(boss_id)
        assert 1 <= len(boss.team) <= 6
        for entry, mon in zip(boss.sets, boss.team):
            assert entry["species"] in dex["species"]
            assert 1 <= entry["level"] <= 100 and mon.level == entry["level"]
            assert 1 <= len(entry["moves"]) <= 4 and len(entry["moves"]) == len(set(entry["moves"]))
            for m in entry["moves"]:
                assert m in dex["moves"], (boss_id, m)
                assert not dex["moves"][m].get("past"), f"{boss_id} uses {m}, which Gen 9 removed (substitute it)"
            assert mon.current_hp == mon.max_hp == mon.stats["hp"] >= 1
            assert all(v >= 1 for v in mon.stats.values())
            evs = focused_evs(dex["species"][entry["species"]]["baseStats"], mon.moves)
            assert sum(evs.values()) == EV_TOTAL and max(evs.values()) <= MAX_EVS and min(evs.values()) >= 0
        for sub in boss.substitutions:
            assert any(e["species"] == sub["pokemon"] and sub["used"] in e["moves"] and sub["original"] not in e["moves"] for e in boss.sets), (boss_id, sub)


def test_the_dex_is_internally_consistent():
    dex = _dex()
    types = set(TYPE_CHART)
    for name, sp in dex["species"].items():
        assert 1 <= len(sp["types"]) <= 2 and set(sp["types"]) <= types
        assert set(sp["baseStats"]) == set(STAT_KEYS) and all(1 <= v <= 255 for v in sp["baseStats"].values())
    for name, mv in dex["moves"].items():
        assert mv["type"] in types and mv["category"] in ("physical", "special", "status")
        assert (mv["category"] == "status") == (mv["basePower"] == 0) or mv["basePower"] == 0
        assert mv["accuracy"] is True or 0 < mv["accuracy"] <= 1
        assert mv["pp"] >= 1


def test_showdown_team_export_round_trips_the_lineup():
    for boss_id in list_bosses():
        boss = get_boss(boss_id)
        for level in (None, 50, 100):
            text = showdown_team(boss_id, level)
            blocks = [b for b in text.strip().split("\n\n")]
            assert len(blocks) == len(boss.team)
            for block, entry in zip(blocks, boss.sets):
                lines = block.splitlines()
                assert lines[0].startswith(entry["species"])
                assert f"Level: {level or entry['level']}" in lines
                assert [l[2:] for l in lines if l.startswith("- ")] == entry["moves"]
