"""TYPED: ``mypy --strict`` over pkmn_engine, arena, agents and scripts, as a ratchet.

Every file that passes today must keep passing, and a file with errors may not get more. The baseline
(``mypy_baseline.json``, errors per file) lists the files that do not pass yet. Fix some and lower the numbers with
``python tests/formal/test_mypy_baseline.py --update``. Skipped without mypy.
"""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).with_name("mypy_baseline.json")
PACKAGES = ["pkmn_engine", "arena", "agents", "scripts"]


def run_mypy() -> Counter:
    proc = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", "--ignore-missing-imports", "--follow-imports=silent", "--no-error-summary", "--no-pretty", *PACKAGES],
        capture_output=True, text=True, cwd=ROOT,
    )
    counts: Counter = Counter()
    for line in proc.stdout.splitlines():
        m = re.match(r"^([^:]+\.py):\d+: error:", line)
        if m:
            counts[m.group(1)] += 1
    return counts


def test_mypy_strict_does_not_regress():
    pytest.importorskip("mypy")
    baseline = json.loads(BASELINE.read_text())
    counts = run_mypy()
    worse = {f: (counts[f], baseline.get(f, 0)) for f in counts if counts[f] > baseline.get(f, 0)}
    assert not worse, f"more mypy --strict errors than the baseline (now, baseline): {worse}"
    assert sum(baseline.values()) > 0 and "pkmn_engine/state.py" not in baseline  # the core engine files are clean


if __name__ == "__main__":
    if "--update" in sys.argv:
        BASELINE.write_text(json.dumps(dict(sorted(run_mypy().items())), indent=1) + "\n")
        print(f"wrote {BASELINE}")
