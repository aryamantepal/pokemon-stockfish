import subprocess
import sys

from arena.fidelity import load_fixture, measure


def test_fidelity_runs_on_fixture():
    r = measure(load_fixture()[:20], samples=4)
    assert r["turns"] == 20
    assert all(0.0 <= r[k] <= 1.0 for k in ("hp", "faints", "order"))
    assert r["turns_per_sec"] > 0


def test_fidelity_cli():
    result = subprocess.run(
        [sys.executable, "-m", "arena.fidelity", "--samples", "2"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert "HP after turn" in result.stdout and "turns/s" in result.stdout
