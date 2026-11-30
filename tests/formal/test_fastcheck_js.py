"""TESTED (fast-check, in JavaScript) and cross-language differential tests for deploy/*.js.

``guard_fastcheck.js`` holds the properties; this runs it. It needs Node and fast-check
(``npm install --no-save fast-check`` in the repo root) and skips without them. The differential
tests check that the Python and JavaScript copies of ``toId`` and the login proof agree.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from arena.bots import to_id
from arena.remote import login_proof
from conftest import THOROUGH

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
needs_fc = pytest.mark.skipif(not (ROOT / "node_modules" / "fast-check").exists(), reason="needs `npm install --no-save fast-check`")


@needs_node
@needs_fc
def test_fast_check_properties_of_the_guard_accounts_and_remote_code():
    env = {**os.environ, "FC_RUNS": "3000" if THOROUGH else "300"}
    proc = subprocess.run(["node", str(HERE / "guard_fastcheck.js")], capture_output=True, text=True, env=env, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr[-3000:]
    counts = json.loads(proc.stdout)
    assert len(counts) >= 15 and all(n >= 300 for n in counts.values())


def drive(kind, items):
    proc = subprocess.run(["node", str(HERE / "model_driver.js")], input=json.dumps({"kind": kind, "config": {}, "traces": items}),
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


@needs_node
@settings(max_examples=400 if THOROUGH else 120)
@given(st.lists(st.one_of(st.text(max_size=20), st.text(alphabet="aAzZ09 .-_'İKſ", max_size=12)), min_size=1, max_size=30))
def test_python_and_javascript_fold_names_the_same_way(names):
    assert [to_id(n) for n in names] == drive("toid", names)


@needs_node
@settings(max_examples=60)
@given(st.lists(st.tuples(st.text(min_size=1, max_size=70), st.text(min_size=1, max_size=40), st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=18)), min_size=1, max_size=20))
def test_python_and_javascript_compute_the_same_login_proof(triples):
    assert [login_proof(*t) for t in triples] == drive("proof", [list(t) for t in triples])
