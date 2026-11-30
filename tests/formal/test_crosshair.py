"""PROVED (bounded) with CrossHair: symbolic execution of real repo functions over the preconditions in crosshair_targets.py.

CrossHair reports "Confirmed over all paths" when it has explored every execution path for all inputs satisfying the
precondition, which is a proof for that input range; an error line is a counterexample. Anything else (a timeout)
fails this test too, so a target can never silently drop from "proved" to "not checked". Skipped without crosshair.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import THOROUGH

pytest.importorskip("crosshair")
HERE = Path(__file__).parent
ROOT = HERE.parents[1]
TARGETS = HERE / "crosshair_targets.py"


def test_crosshair_confirms_every_target_over_all_paths():
    wanted = len(re.findall(r"^def ", TARGETS.read_text(), re.M))
    proc = subprocess.run(
        [sys.executable, "-m", "crosshair", "check", f"--per_condition_timeout={60 if THOROUGH else 8}", "--report_all", str(TARGETS)],
        capture_output=True, text=True, cwd=ROOT, env={"PYTHONPATH": f"{ROOT}:{HERE}", "PATH": __import__("os").environ["PATH"]},
    )
    out = proc.stdout + proc.stderr
    assert "error:" not in out, f"CrossHair found a counterexample:\n{out}"
    confirmed = out.count("Confirmed over all paths")
    assert confirmed == wanted, f"{confirmed}/{wanted} targets confirmed over all paths:\n{out}"
