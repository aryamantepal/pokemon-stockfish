"""``clone_state`` must be a drop-in for ``copy.deepcopy`` on a BattleState."""

import copy
import importlib.util
import sys
from pathlib import Path

import pytest

from pkmn_engine.state import clone_state

DIAG = Path(__file__).resolve().parent.parent / "results" / "pokechamp-leaf-diagnostic-2026-11-20"


def recorded_states(n=40):
    spec = importlib.util.spec_from_file_location("leaf_diag_common_clone", DIAG / "common.py")
    common = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(DIAG))
    try:
        spec.loader.exec_module(common)
    finally:
        sys.path.remove(str(DIAG))
    out = []
    for record in common.load_positions():
        out += [record["state"], record["opp_state"]]
        if len(out) >= n:
            break
    return out


STATES = recorded_states() if (DIAG / "positions.pkl").exists() else []


@pytest.mark.skipif(not STATES, reason="needs the leaf diagnostic's positions.pkl")
@pytest.mark.parametrize("i", range(len(STATES) or 1))
def test_clone_equals_deepcopy_keeps_aliasing_and_is_independent(i):
    s = STATES[i]
    c, d = clone_state(s), copy.deepcopy(s)
    assert c == d
    assert c is not s and c.field is not s.field and c.team is not s.team
    if s.active_pokemon is not None:
        idx = next(k for k, p in enumerate(s.team) if p is s.active_pokemon)
        assert c.active_pokemon is c.team[idx]
    if s.opponent_active is not None:
        matches = [k for k, p in enumerate(s.opponent_revealed_team) if p is s.opponent_active]
        for k in matches:
            assert c.opponent_active is c.opponent_revealed_team[k]
    before = copy.deepcopy(s)
    for p in c.team:
        p.current_hp = 0
        p.boosts["atk"] = 6
        p.stats["spe"] = 1
        for m in p.moves:
            m.current_pp = 0
    c.field.side_conditions["spikes"] = 3
    assert s == before
