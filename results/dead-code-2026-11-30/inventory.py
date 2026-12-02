"""Every module, class, function and method with a status and its line coverage, as TSV.

    python results/dead-code-2026-11-30/inventory.py COVERAGE.json VULTURE_WITH_TESTS.txt VULTURE_WITHOUT_TESTS.txt

Status is one of:

* ``live``         reachable from a kept entry point (``reach.py``) and not flagged by vulture
* ``test-only``    the module is reachable only from tests, or vulture finds no use outside ``tests/``
* ``unreferenced`` the module is not imported by anything, or vulture finds no use anywhere, tests included

``COVERAGE.json`` is ``coverage json`` of a full ``coverage run -m pytest``. The vulture files are
``vulture agents arena pkmn_engine scripts examples [tests] --min-confidence 60``. Vulture matches by name, so a
method named like a used one is not flagged: the list under-reports dead code, it does not over-report.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
import reach  # noqa: E402

FLAG = re.compile(r"^([^:]+):(\d+): unused ")


def flagged(path: str) -> set[tuple[str, int]]:
    out = set()
    for line in Path(path).read_text().splitlines():
        m = FLAG.match(line)
        if m:
            out.add((m.group(1), int(m.group(2))))
    return out


def main(cov_json: str, with_tests: str, without_tests: str) -> None:
    raw = json.loads(Path(cov_json).read_text())["files"]
    cov = {}
    for key, value in raw.items():  # coverage may have written absolute paths: keep from the package directory on
        m = re.search(r"(?:^|/)((?:agents|arena|pkmn_engine|scripts|examples)/.*\.py)$", key)
        cov[m.group(1) if m else key] = value
    dead_everywhere, dead_outside_tests = flagged(with_tests), flagged(without_tests)
    mods, graph = reach.build(ROOT)
    live = reach.reach(graph, reach.LIVE_ROOTS)
    from_tests = reach.reach(graph, [m for m in mods if m.startswith("tests")])
    print("status\tkind\tname\tfile\tline\tlines\tcovered_pct")
    for mod, path in sorted(mods.items(), key=lambda kv: str(kv[1])):
        if mod.startswith("tests"):
            continue
        mod_status = "live" if mod in live else ("test-only" if mod in from_tests else "unreferenced")
        c = cov.get(str(path), {})
        executed, missing = set(c.get("executed_lines", [])), set(c.get("missing_lines", []))
        statements = executed | missing

        def pct(lo: int, hi: int) -> str:
            span = {n for n in statements if lo <= n <= hi}
            return f"{100 * len(span & executed) / len(span):.0f}" if span else "-"

        tree = ast.parse((ROOT / path).read_text())
        nlines = len((ROOT / path).read_text().splitlines())
        print(f"{mod_status}\tmodule\t{mod}\t{path}\t1\t{nlines}\t{pct(1, nlines)}")

        def visit(body, prefix: str) -> None:
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    key = (str(path), node.lineno)
                    status = mod_status
                    if status == "live":
                        if key in dead_everywhere:
                            status = "unreferenced"
                        elif key in dead_outside_tests:
                            status = "test-only"
                    kind = "class" if isinstance(node, ast.ClassDef) else ("method" if prefix else "function")
                    n = node.end_lineno - node.lineno + 1
                    print(f"{status}\t{kind}\t{prefix}{node.name}\t{path}\t{node.lineno}\t{n}\t{pct(node.lineno, node.end_lineno)}")
                    if isinstance(node, ast.ClassDef):
                        visit(node.body, f"{prefix}{node.name}.")

        visit(tree.body, "")


if __name__ == "__main__":
    main(*sys.argv[1:4])
