"""Line counts of tracked code: .py .js .ts .mjs .sh, excluding results/ and docs/. Tests are everything under tests/.

    python results/dead-code-2026-11-30/count_lines.py [REV]

With REV, counts that revision (``git ls-tree`` and ``git show``) instead of the working tree.
"""
import subprocess
import sys
from pathlib import Path

EXT = (".py", ".js", ".ts", ".mjs", ".sh")
rev = sys.argv[1] if len(sys.argv) > 1 else None


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


names = git("ls-tree", "-r", "--name-only", rev).split("\n") if rev else git("ls-files").split("\n")
src = tests = 0
for n in names:
    if not n.endswith(EXT) or n.startswith(("results/", "docs/")):
        continue
    text = git("show", f"{rev}:{n}") if rev else Path(n).read_text()
    lines = len(text.splitlines())
    if n.startswith("tests/"):
        tests += lines
    else:
        src += lines
print(f"non-test {src}\ntests {tests}\ntotal {src + tests}")
