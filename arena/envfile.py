"""Load ``KEY=VALUE`` lines from a local env file such as ``.env.local`` into ``os.environ``."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import MutableMapping, Optional

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def parse_env_text(text: str) -> dict[str, str]:
    """Variables in an env file. Comments, blank lines and lines that aren't ``KEY=VALUE`` are skipped.
    A value may be wrapped in single or double quotes. An unquoted value ends at `` #``."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = _LINE.match(line)
        if not match or line.lstrip().startswith("#"):
            continue
        key, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key] = value
    return values


def load_env_file(
    path: str | Path = ".env.local", environ: Optional[MutableMapping[str, str]] = None, override: bool = False
) -> list[str]:
    """Sets the file's variables in ``environ`` (``os.environ``) and returns their names, never their values.

    A variable that is already set wins, so the shell can override the file, unless ``override``.
    A missing file loads nothing."""
    target = os.environ if environ is None else environ
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    loaded = []
    for key, value in parse_env_text(text).items():
        if value == "" or (key in target and not override):
            continue
        target[key] = value
        loaded.append(key)
    return loaded
