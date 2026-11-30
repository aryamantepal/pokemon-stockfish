"""Runs the bug regression tests (tests/property/test_bugs.py) against the code as it was before each fix.

For each fixed bug it extracts the fix commit's parent into a scratch directory (``git archive``, no worktree),
copies in the test file, and runs the one test there. The test must FAIL on the pre-fix code and pass now.

    python scripts/prefix_check.py            # all bugs
    python scripts/prefix_check.py '#119'     # one

Results: FAILS (an assertion or crash on the old behaviour: the test catches the bug), PASSES (the test does not
catch it), or ERROR (the test could not run there, e.g. an API the fix introduced). Set SHOWDOWN_DIR for the
simulator tests.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# bug -> (fix commit on main, tests in tests/property/test_bugs.py that pin it)
BUGS = {
    "#66": ("7f1f6fd", ["test_bug_66_heuristic_bot_counts_accuracy_once", "test_bug_66_loader_takes_the_class_defined_in_the_file_not_one_it_imports"]),
    "#74": ("45e2b18", ["test_bug_74_a_lowercase_tera_type_does_not_crash_the_simulator"]),
    "#75": ("802b039", ["test_bug_75_an_opponent_with_unrevealed_moves_is_not_harmless_in_the_ko_race"]),
    "#114": ("f7f02e0", ["test_bug_114_a_move_named_with_extra_words_is_still_found", "test_bug_114_the_longer_of_two_overlapping_names_wins"]),
    "#118": ("9eea573", ["test_bug_118_concurrent_adds_lose_nothing_and_leave_no_temp_files"]),
    "#119": ("bc164be", ["test_bug_119_unknown_pp_is_legal_and_zero_pp_is_not"]),
    "#122": ("f1392a1", ["test_bug_122_a_bare_move_name_is_the_plain_move_not_the_tera_move"]),
    "#128": ("cc3b2d5", ["test_bug_128_a_stepped_view_has_one_entry_for_the_opponents_active_and_it_is_the_live_object"]),
    "#129": ("65a4b99", ["test_bug_129_an_opponent_move_with_unknown_pp_is_played_not_defaulted"]),
}


def run(bug: str, commit: str, tests: list[str]) -> list[tuple[str, str]]:
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        archive = subprocess.Popen(["git", "archive", f"{commit}^"], cwd=ROOT, stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", tmp], stdin=archive.stdout, check=True)
        archive.wait()
        (Path(tmp) / "tests" / "property").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "property" / "test_bugs.py", Path(tmp) / "tests" / "property" / "test_bugs.py")
        shutil.copy(ROOT / "tests" / "conftest.py", Path(tmp) / "tests" / "conftest.py")
        env = {**os.environ, "PYTHONPATH": tmp}
        for test in tests:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", f"tests/property/test_bugs.py::{test}", "-q", "-x", "-p", "no:cacheprovider", "--tb=line"],
                cwd=tmp, env=env, capture_output=True, text=True,
            )
            text = proc.stdout + proc.stderr
            if proc.returncode == 0:
                verdict = "PASSES (not caught)" if " passed" in text and "skipped" not in text else "SKIPPED"
            elif re.search(r"ImportError|ModuleNotFoundError|unexpected keyword|has no attribute|cannot import", text) and "AssertionError" not in text:
                verdict = "ERROR (API absent before the fix): " + (re.findall(r"(\w+Error[^\n]{0,80})", text) or ["?"])[0]
            else:
                verdict = "FAILS (caught)"
            out.append((test, verdict))
    return out


def main() -> None:
    wanted = sys.argv[1:] or list(BUGS)
    for bug in wanted:
        commit, tests = BUGS[bug]
        for test, verdict in run(bug, commit, tests):
            print(f"{bug:5} {commit} {test}: {verdict}", flush=True)


if __name__ == "__main__":
    main()
