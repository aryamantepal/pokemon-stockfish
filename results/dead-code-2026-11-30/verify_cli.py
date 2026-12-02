"""Smoke checks that every kept entry point still starts.

    python results/dead-code-2026-11-30/verify_cli.py

1. ``arena.serve``: for every hosted username (each ``HOSTED_BOTS`` entry in each ``VARIANTS``, copy 1 and copy 2),
   runs ``arena.serve.main`` with the network call replaced and prints the agent class, format, decision clock and
   whether trainer formats are accepted. This loads the real agent through ``load_agent_from_path``.
2. ``arena.run``: for every agent id ``load_agent_from_path`` accepts, plays 1 seeded local-Showdown battle against ``random``.
3. ``--help`` of every public CLI module and ``examples/challenge_bot.py`` import.

It touches no server. Prints one line per check and exits 1 if any failed.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["LANGFUSE_HOST"] = ""

from arena import bots, serve  # noqa: E402

failures = 0


def report(ok: bool, line: str) -> None:
    global failures
    failures += not ok
    print(("ok   " if ok else "FAIL ") + line)


def serve_checks() -> None:
    seen: dict = {}

    async def fake_serve(agent, username, battle_format, team, host, port, max_battles, timeout, results, replays, trainers, accounts):
        seen.update(agent=type(agent).__name__, fmt=battle_format, timeout=timeout, trainers=trainers)

    real = serve.serve
    serve.serve = fake_serve
    try:
        for variant in bots.VARIANTS:
            for name, _spec in bots.HOSTED_BOTS:
                for copy in ("", "2"):
                    username = name + variant.suffix + copy
                    seen.clear()
                    try:
                        serve.main(["--agent", username, "--username", username])
                        report(bool(seen), f"serve {username:14} -> {seen.get('agent')}, {seen.get('fmt')}, {seen.get('timeout')} s, trainers={seen.get('trainers')}")
                    except BaseException as e:  # noqa: BLE001
                        report(False, f"serve {username}: {type(e).__name__}: {e}")
    finally:
        serve.serve = real


def run_checks() -> None:
    ids = ["random", "max-power", "v0-heuristic", "v1-search", "v2-pokechamp", "v2-pokechamp-cpu",
           "agents/pokechamp_nollm/agent.py", "agents/mcts_nollm/agent.py"]
    for agent in ids:
        proc = subprocess.run(
            [sys.executable, "-m", "arena.run", "--challenger", agent, "--benchmark", "random", "--matches", "1", "--seed", "1", "--timeout", "30", "--engine", "local", "--workers", "1"],
            cwd=ROOT, capture_output=True, text=True, env={**os.environ, "LANGFUSE_HOST": ""})
        report(proc.returncode == 0 and "Win Rate" in proc.stdout, f"arena.run --challenger {agent} (exit {proc.returncode})")


def help_checks() -> None:
    for module in ("arena.run", "arena.round_robin", "arena.serve", "arena.cross_eval", "arena.ab", "arena.remote", "arena.fidelity"):
        proc = subprocess.run([sys.executable, "-m", module, "--help"], cwd=ROOT, capture_output=True, text=True)
        report(proc.returncode == 0, f"python -m {module} --help")
    with contextlib.redirect_stdout(io.StringIO()):
        importlib.import_module("examples.challenge_bot") if (ROOT / "examples" / "__init__.py").exists() else None
    proc = subprocess.run([sys.executable, "-c", "import runpy; runpy.run_path('examples/challenge_bot.py', run_name='not_main')"],
                          cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    report(proc.returncode == 0, "examples/challenge_bot.py imports")


if __name__ == "__main__":
    serve_checks()
    run_checks()
    help_checks()
    print(f"{failures} failed")
    sys.exit(1 if failures else 0)
