#!/usr/bin/env bash
# Builds Pokémon Showdown's web client into .showdown-client/ so you can play
# against a served agent in the browser on a local server (no internet login).
#
#   scripts/setup_showdown_client.sh                # build once
#   scripts/setup_showdown_client.sh serve          # build if needed, then serve on :8080
#
# Then open http://localhost:8080/testclient-new.html?~~localhost:8000
#
# The client normally gets every login vouched for by play.pokemonshowdown.com,
# which browsers block from any other site. Our servers run with --no-security and
# accept names without that, so we patch the client to fall back to it. We also
# patch the test client to use a secure websocket when the page is served over
# https (the hosted Arena, behind Cloudflare). The patches are also published in
# our public fork of the client (deploy/README.md).
set -euo pipefail

CLIENT_REPO="https://github.com/smogon/pokemon-showdown-client.git"
CLIENT_COMMIT="${CLIENT_COMMIT:-74056bbbb55d6ce15f9dd254186b94a51fe94b14}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${SHOWDOWN_CLIENT_DIR:-$ROOT/.showdown-client}"
PORT="${PORT:-8080}"

# Bump when the patches change: a build is only reused if it was made, successfully,
# from the current patches
PATCH_VERSION=2
STAMP="$DEST/.arena-patch-version"
if [ "$(cat "$STAMP" 2>/dev/null)" != "$PATCH_VERSION" ]; then
  rm -f "$STAMP"
  command -v node >/dev/null || { echo "node is required (https://nodejs.org)" >&2; exit 1; }
  [ -d "$DEST/.git" ] || git clone --filter=blob:none "$CLIENT_REPO" "$DEST"
  git -C "$DEST" fetch --quiet origin "$CLIENT_COMMIT" 2>/dev/null || git -C "$DEST" fetch --quiet origin
  git -C "$DEST" checkout --quiet --force --detach "$CLIENT_COMMIT"

  # Patches (see header)
  node - "$DEST/play.pokemonshowdown.com" <<'JS'
const fs = require('fs');
const path = require('path');
const loginOld = "\t\tif (!assertion) {\n\t\t\tPS.alert(TL`Error logging in.`);\n\t\t\treturn;\n\t\t}";
const portOld = "\t\t\t\t\t\tport: (m[3] && parseInt(m[3].substr(1))) || 8000\n";
// The https patch relies on this: a set httpport makes the client use https/wss
const protocolRule = "protocol: 'http' | 'https' = Config.defaultserver.httpport ? 'https' : 'http';";
const patches = [
  ['src/client-main.ts', loginOld, "\t\tif (!assertion) {\n" +
    "\t\t\t// Our --no-security server: log in without the public login server\n" +
    "\t\t\tthis.loggingIn = null;\n\t\t\tPS.send(`/trn ${name},0,`);\n\t\t\tthis.update({success: true});\n\t\t\treturn;\n\t\t}\n" +
    loginOld], // keep the original: the build fails if a UI string disappears
  ['testclient-new.html', portOld,
    "\t\t\t\t\t\t// Served over https (behind Cloudflare): wss on 443; a set httpport makes the client use https\n" +
    "\t\t\t\t\t\tport: location.protocol === 'https:' ? 443 : (m[3] && parseInt(m[3].substr(1))) || 8000,\n" +
    "\t\t\t\t\t\thttpport: location.protocol === 'https:' ? 80 : undefined\n"],
];
if (!fs.readFileSync(path.join(process.argv[2], 'src/client-main.ts'), 'utf8').includes(protocolRule)) {
  throw new Error('the client no longer picks https from httpport; update the https patch in setup_showdown_client.sh');
}
for (const [file, old, replacement] of patches) {
  const full = path.join(process.argv[2], file);
  const src = fs.readFileSync(full, 'utf8');
  if (!src.includes(old)) throw new Error(`${file} changed; update the patch in setup_showdown_client.sh`);
  fs.writeFileSync(full, src.replace(old, replacement));
}
JS

  rm -f "$DEST/play.pokemonshowdown.com/js/client-main.js"  # so a failed build can't pass for a good one
  (cd "$DEST" && npm install --no-audit --no-fund && ./build full) || {
    # The build's last step fetches news with php; everything we need is built before it
    [ -f "$DEST/play.pokemonshowdown.com/js/client-main.js" ] || exit 1
  }
  echo "$PATCH_VERSION" > "$STAMP"
fi

echo "Client ready. Open http://localhost:$PORT/testclient-new.html?~~localhost:8000"
if [ "${1:-}" = "serve" ]; then
  cd "$DEST/play.pokemonshowdown.com" && exec npx --yes http-server -a 127.0.0.1 -p "$PORT" -c-1 -s
fi
