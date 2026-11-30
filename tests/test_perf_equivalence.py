"""Speed-ups must change no result: the hot paths, run on fixed positions with fixed seeds, match outputs recorded
from the code before they were optimised (``scripts/perf_golden.py``, ``tests/golden/perf_golden.json``).

Covers ``DeterministicEngine.step`` (hash of every post-turn state, over every legal action against every reply, with
one engine so RNG consumption order counts), ``SearchBot.evaluate_state``, ``SearchBot`` and ``Arceus`` decisions and
the values behind them, ``ShowdownSimEngine.step_many``, and seeded whole battles (fast sim, and local Showdown for
Mewtwo and Arceus). To re-record after a change meant to alter results: ``python scripts/perf_golden.py record``.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from pkmn_engine.showdown_sim import available

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("perf_golden", ROOT / "scripts" / "perf_golden.py")
perf_golden = importlib.util.module_from_spec(spec)
sys.modules["perf_golden"] = perf_golden
spec.loader.exec_module(perf_golden)

HEAVY = 6  # positions the slow Showdown-backed agent runs cover here; the golden file has all 16 (a prefix, see compute)
GOLDEN = json.loads((ROOT / "tests" / "golden" / "perf_golden.json").read_text())
needs_showdown = pytest.mark.skipif(not available(), reason="needs node and a built Showdown (scripts/setup_showdown.sh)")


@pytest.fixture(scope="module")
def results():
    return perf_golden.compute(perf_golden.load_positions(), battles=False, heavy=HEAVY)


@pytest.mark.parametrize("key", ["det_step", "evaluate_state", "evaluate_positions", "det_rng_after", "searchbot_det"])
def test_fast_sim_paths_match_the_golden_outputs(results, key):
    assert json.loads(json.dumps(results[key])) == GOLDEN[key]


@needs_showdown
@pytest.mark.parametrize("key", ["showdown_step_many", "searchbot_showdown", "arceus"])
def test_showdown_paths_match_the_golden_outputs(results, key):
    got = json.loads(json.dumps(results[key]))
    want = GOLDEN[key][:HEAVY] if key in ("searchbot_showdown", "arceus") else GOLDEN[key]
    assert got == want


def test_seeded_fast_sim_battles_replay_identically():
    assert json.loads(json.dumps(perf_golden._fast_battles())) == GOLDEN["battles_fast"]


@needs_showdown
def test_seeded_local_showdown_battles_replay_identically():
    assert json.loads(json.dumps(perf_golden._local_battles())) == GOLDEN["battles_showdown"]
