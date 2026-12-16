"""Read locally installed Showdown descriptions, without network access."""

import json
import os
from pathlib import Path
import subprocess


def load_knowledge() -> dict:
    root = Path(os.environ.get("SHOWDOWN_DIR", Path(__file__).resolve().parents[2] / ".showdown"))
    script = """
const path = require('path');
const root = process.argv[1];
const result = {};
for (const [kind, exported] of [['moves', 'MovesText'], ['abilities', 'AbilitiesText']]) {
  const data = require(path.join(root, 'dist/data/text', kind + '.js'))[exported];
  result[kind] = Object.fromEntries(Object.entries(data).map(([id, entry]) =>
    [id, entry.desc || entry.shortDesc || 'Effect description unavailable.']));
}
console.log(JSON.stringify(result));
"""
    try:
        result = subprocess.run(["node", "-e", script, str(root.resolve())],
                                capture_output=True, text=True, check=True, timeout=15)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError("PokéLLMon needs local Showdown descriptions. Run scripts/setup_showdown.sh "
                           "or set SHOWDOWN_DIR to a built Showdown checkout.") from exc
