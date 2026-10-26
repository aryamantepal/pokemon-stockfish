#!/usr/bin/env bash
# Sets up a local Pokémon Showdown server (the Arena's referee) in .showdown/.
#
#   scripts/setup_showdown.sh            # clone + install at the pinned commit
#   SHOWDOWN_COMMIT=<sha> scripts/setup_showdown.sh   # override the pin
#
# Re-running is safe: an existing checkout is moved to the pinned commit.
set -euo pipefail

SHOWDOWN_REPO="https://github.com/smogon/pokemon-showdown.git"
SHOWDOWN_COMMIT="${SHOWDOWN_COMMIT:-3a766f2cfb5e51c1e428cfe87d0dba91a8f01640}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${SHOWDOWN_DIR:-$ROOT/.showdown}"

command -v node >/dev/null || { echo "node is required (https://nodejs.org)" >&2; exit 1; }
command -v npm >/dev/null || { echo "npm is required" >&2; exit 1; }

if [ ! -d "$DEST/.git" ]; then
  git clone --filter=blob:none "$SHOWDOWN_REPO" "$DEST"
fi

git -C "$DEST" fetch --quiet origin "$SHOWDOWN_COMMIT" 2>/dev/null || git -C "$DEST" fetch --quiet origin
git -C "$DEST" checkout --quiet --detach "$SHOWDOWN_COMMIT"

(cd "$DEST" && npm install --no-audit --no-fund)

# The Arena's extra formats (the long-timer Random Battle); Showdown loads this file next to formats.ts.
cp "$ROOT/deploy/showdown-custom-formats.ts" "$DEST/config/custom-formats.ts"

# A default config is required to start; copying it is what Showdown does on first run.
[ -f "$DEST/config/config.js" ] || cp "$DEST/config/config-example.js" "$DEST/config/config.js"

cat <<MSG

Pokémon Showdown is installed at $DEST (commit ${SHOWDOWN_COMMIT:0:10}).

Start it (leave this running in its own terminal):
  cd "$DEST" && node pokemon-showdown start --no-security

Then run a tournament on it:
  python -m arena.run --engine showdown --challenger v0-heuristic --benchmark random --matches 20
MSG
