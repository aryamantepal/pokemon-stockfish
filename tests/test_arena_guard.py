"""Arena abuse-protection rules.

The rules live in deploy/arena-guard.js because the Showdown process is what
enforces them. Node runs the checks; this module is what CI invokes.
"""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_arena_guard_rules():
    node = shutil.which("node")
    assert node, "node is required to check deploy/arena-guard.js"
    completed = subprocess.run(
        [node, str(ROOT / "tests" / "arena_guard_check.js")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
