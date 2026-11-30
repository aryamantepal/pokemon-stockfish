"""Module reachability: which Python modules can a live entry point import, transitively.

    python results/dead-code-2026-11-30/reach.py [--root DIR] [--json]

Parses every tracked .py file with ``ast`` and follows ``import`` and ``from ... import`` statements,
including the lazy ones inside functions. Also follows string references to ``agents/<x>/agent.py``
(the file-path loader in ``arena.runner``) and the agent keywords ``arena.runner.load_agent_from_path``
resolves. Prints each module as live (reachable from a LIVE root), test-only (reachable only from
tests), or unreferenced.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

# Everything the hosted Arena, the remote runner, and the public submission interface import.
LIVE_ROOTS = [
    "arena.bots", "arena.serve", "arena.trainers", "arena.remote", "arena.remote_agents", "arena.llm",
    "arena.run", "arena.round_robin", "arena.cross_eval", "arena.ab", "arena.local", "arena.runner",
    "examples.challenge_bot", "pkmn_engine", "agents.pokechamp.agent",
    # the agent ids arena.runner.load_agent_from_path resolves
    "agents.random.agent", "agents.max_power.agent", "agents.v0_heuristic.agent", "agents.v1_search.agent",
    "agents.arceus.agent", "agents.arceus_cpu.agent", "agents.pokechamp_nollm.agent",
    # kept by instruction: other work is changing it
    "agents.mcts_nollm.agent",
]
PATH_STRING = re.compile(r"agents/([a-z0-9_]+)/agent\.py")


def tracked_py(root: Path) -> list[Path]:
    out = subprocess.run(["git", "ls-files", "*.py"], cwd=root, capture_output=True, text=True, check=True).stdout
    return [Path(p) for p in out.split() if not p.startswith("results/")]


def module_name(path: Path) -> str:
    parts = list(path.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def build(root: Path) -> tuple[dict[str, Path], dict[str, set[str]]]:
    mods = {module_name(p): p for p in tracked_py(root)}
    graph: dict[str, set[str]] = {m: set() for m in mods}
    for m, p in mods.items():
        src = (root / p).read_text()
        tree = ast.parse(src)
        is_pkg = p.name == "__init__.py"
        pkg = m if is_pkg else m.rpartition(".")[0]
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    up = pkg.split(".")[: len(pkg.split(".")) - (node.level - 1)]
                    base = ".".join(up + ([base] if base else []))
                targets = [base] + [f"{base}.{a.name}" for a in node.names]
            for t in targets:
                # a package import also runs every parent package's __init__
                parts = t.split(".")
                for i in range(1, len(parts) + 1):
                    cand = ".".join(parts[:i])
                    if cand in mods and cand != m:
                        graph[m].add(cand)
        for hit in PATH_STRING.findall(src):
            cand = f"agents.{hit}.agent"
            if cand in mods:
                graph[m].add(cand)
    return mods, graph


def reach(graph: dict[str, set[str]], roots: list[str]) -> set[str]:
    seen: set[str] = set()
    stack = [r for r in roots if r in graph]
    while stack:
        m = stack.pop()
        if m in seen:
            continue
        seen.add(m)
        stack.extend(graph[m])
    return seen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    mods, graph = build(root)
    live = reach(graph, LIVE_ROOTS)
    test_roots = [m for m in mods if m.startswith("tests")]
    from_tests = reach(graph, test_roots)
    rows = []
    for m in sorted(mods):
        if m.startswith("tests"):
            continue
        lines = len((root / mods[m]).read_text().splitlines())
        status = "live" if m in live else ("test-only" if m in from_tests else "unreferenced")
        rows.append((m, str(mods[m]), lines, status))
    if args.json:
        json.dump(rows, sys.stdout, indent=1)
        return
    for m, p, n, s in rows:
        print(f"{s:13} {n:5} {p}")


if __name__ == "__main__":
    main()
