"""Checks that the regression tests for the bugs *found by the property suite* fail on origin/main before their fixes.

Extracts the given base commit (default the commit before the property-tests branch) into a scratch directory and
runs the new regression tests there: the Bradley-Terry convergence test and the guard window check.

    python scripts/prefix_check_real.py 4c27a4f
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
base = sys.argv[1] if len(sys.argv) > 1 else "4c27a4f"
with tempfile.TemporaryDirectory() as tmp:
    archive = subprocess.Popen(["git", "archive", base], cwd=ROOT, stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", tmp], stdin=archive.stdout, check=True)
    archive.wait()
    for rel in ("tests/test_cross_eval_convergence.py", "tests/test_accounts_store_reader.py", "tests/arena_guard_check.js"):
        shutil.copy(ROOT / rel, Path(tmp) / rel)
    env = {**os.environ, "PYTHONPATH": tmp}
    bt = subprocess.run([sys.executable, "-m", "pytest", "tests/test_cross_eval_convergence.py", "-q", "-p", "no:cacheprovider", "--tb=line"], cwd=tmp, env=env, capture_output=True, text=True)
    print("Bradley-Terry convergence on", base, "->", "FAILS (caught)" if bt.returncode else "passes (not caught)", "|", bt.stdout.strip().splitlines()[-1])
    acc = subprocess.run([sys.executable, "-m", "pytest", "tests/test_accounts_store_reader.py", "-q", "-p", "no:cacheprovider", "--tb=line"], cwd=tmp, env=env, capture_output=True, text=True)
    print("accounts reader hex check on", base, "->", "FAILS (caught)" if acc.returncode else "passes (not caught)", "|", acc.stdout.strip().splitlines()[-1])
    guard = subprocess.run(["node", "tests/arena_guard_check.js"], cwd=tmp, capture_output=True, text=True)
    print("guard window floor on", base, "->", "FAILS (caught)" if guard.returncode else "passes (not caught)", "|", (guard.stderr.strip().splitlines() or [""])[0][:120])
