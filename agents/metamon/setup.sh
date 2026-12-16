#!/usr/bin/env bash
# Builds a separate Python environment for Metamon (UT-Austin-RPL/metamon, MIT) and downloads a
# checkpoint's weights (Apache-2.0, huggingface.co/jakegrigsby/metamon). Nothing goes into the repo:
# Metamon pins its own poke-env fork, amago and torch, so it cannot share the repo's .venv.
#
#   agents/metamon/setup.sh                 # venv + source + Minikazam weights (19 MB)
#   METAMON_MODEL=Abra agents/metamon/setup.sh   # a different checkpoint (Abra is 230 MB)
#
# Then play it (a Showdown server and a served bot must be running, see play.py):
#   ~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --opponent Mewtwo --battles 200
#   ~/.cache/metamon-eval/venv/bin/python -I agents/metamon/play.py --format gen9ou \
#       --team-dir arena/teams/gen9ou --opponent MewtwoOU --battles 100
set -euo pipefail

HOME_DIR="${METAMON_HOME:-$HOME/.cache/metamon-eval}"
COMMIT="${METAMON_COMMIT:-0a00a759c9a4382a2877088d828302ec294a05a5}"
MODEL="${METAMON_MODEL:-Minikazam}"

command -v uv >/dev/null || { echo "uv is required (https://docs.astral.sh/uv/)" >&2; exit 1; }
mkdir -p "$HOME_DIR/src" "$HOME_DIR/cache"

if [ ! -f "$HOME_DIR/src/pyproject.toml" ]; then
  curl -sL "https://codeload.github.com/UT-Austin-RPL/metamon/tar.gz/$COMMIT" | tar xz -C "$HOME_DIR/src" --strip-components=1
fi
[ -d "$HOME_DIR/venv" ] || uv venv --python 3.11 "$HOME_DIR/venv"
uv pip install --python "$HOME_DIR/venv/bin/python" -e "$HOME_DIR/src"

# Download the weights now so play.py does not stall on the first battle.
METAMON_CACHE_DIR="$HOME_DIR/cache" "$HOME_DIR/venv/bin/python" -I -c "
from metamon.rl.pretrained import get_pretrained_model
m = get_pretrained_model('$MODEL')
print(m.get_path_to_checkpoint(m.default_checkpoint))
"
echo "Metamon is ready in $HOME_DIR"
