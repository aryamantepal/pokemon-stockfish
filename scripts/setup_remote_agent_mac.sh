#!/usr/bin/env bash
# Sets up this Mac to host a remote agent (PokeChamp by default) on the Arena, and keeps it running.
#
#   scripts/setup_remote_agent_mac.sh                 # install or update PokeChamp, then (re)start it
#   scripts/setup_remote_agent_mac.sh --check         # only report what is missing
#   AGENT=agents/x/agent.py USERNAME=X scripts/setup_remote_agent_mac.sh
#
# Re-running is safe, and it is also how to update: it pulls the latest main, makes the venv, installs Showdown's simulator (the agent's lookahead
# engine), checks .env.local, then installs a launchd agent that starts at login, restarts after
# a crash and keeps the Mac awake while it runs. See "Hosting a remote agent" in deploy/README.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENT="${AGENT:-agents/pokechamp/agent.py}"
USERNAME="${USERNAME:-PokeChamp}"
SLUG="$(echo "$USERNAME" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"
LABEL="com.aryamantepal.arena-$SLUG"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
SECRET_VAR="ARENA_SECRET_$(echo "$USERNAME" | tr '[:lower:]' '[:upper:]' | tr -cd 'A-Z0-9')"
CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

problems=0
fail() { echo "  ✗ $1" >&2; problems=$((problems + 1)); }
ok() { echo "  ✓ $1"; }

echo "Checking $ROOT"
[ "$(uname -s)" = "Darwin" ] || { echo "This script is for macOS." >&2; exit 1; }
command -v python3 >/dev/null && ok "python3 $(python3 -V 2>&1 | cut -d' ' -f2)" || fail "python3 is missing (brew install python)"
command -v node >/dev/null && ok "node $(node -v)" || fail "node is missing (brew install node); without it the agent looks ahead on the rough fast sim"
[ -f "$ROOT/$AGENT" ] && ok "agent $AGENT" || fail "no agent file at $AGENT"

env_value() { [ -f "$ROOT/.env.local" ] && sed -n "s/^$1=//p" "$ROOT/.env.local" | tail -1 || true; }
if [ -f "$ROOT/.env.local" ]; then
  ok ".env.local"
  secret="$(env_value "$SECRET_VAR")"
  [ "${#secret}" -ge 32 ] && ok "$SECRET_VAR" || fail "$SECRET_VAR is missing or under 32 characters (from sudo deploy/arena-secret.sh $USERNAME on the server)"
  provider="$(env_value POKECHAMP_PROVIDER)"; provider="${provider:-mistral}"
  key_var="$(echo "$provider" | tr '[:lower:]' '[:upper:]')_API_KEY"
  [ "$provider" = ollama ] || { [ -n "$(env_value "$key_var")" ] && ok "$key_var (provider $provider)" || fail "$key_var is missing from .env.local (provider $provider)"; }
  [ -n "$(env_value LANGFUSE_PUBLIC_KEY)" ] && ok "Langfuse tracing" || echo "  - Langfuse not set: no traces (optional)"
else
  fail ".env.local is missing (cp .env.example .env.local, then fill it in)"
fi

if [ "$CHECK_ONLY" = 1 ]; then
  [ "$problems" = 0 ] && echo "Ready." || echo "$problems problem(s)."
  exit "$problems"
fi
[ "$problems" = 0 ] || { echo "Fix the problems above, then run this again." >&2; exit 1; }

echo "Installing"
if [ -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
  git -C "$ROOT" switch --quiet main && git -C "$ROOT" pull --quiet --ff-only && ok "code at $(git -C "$ROOT" log --oneline -1)"
else
  echo "  - local changes in $ROOT: not pulling (commit or discard them to update)"
fi
[ -x "$ROOT/.venv/bin/python" ] || python3 -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install --quiet --upgrade pip
"$ROOT/.venv/bin/pip" install --quiet -r "$ROOT/requirements.txt"
ok "Python packages"
"$ROOT/scripts/setup_showdown.sh" >/dev/null
ok "Showdown's simulator in .showdown/"
mkdir -p "$ROOT/logs"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-is</string>
    <string>$ROOT/.venv/bin/python</string>
    <string>-m</string>
    <string>arena.remote</string>
    <string>--agent</string>
    <string>$AGENT</string>
    <string>--username</string>
    <string>$USERNAME</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONPATH</key><string>$ROOT</string>
    <key>PATH</key><string>$(dirname "$(command -v node)"):/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$ROOT/logs/arena-remote.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/arena-remote.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
ok "launchd agent $LABEL (starts at login, restarts after a crash)"

cat <<EOF

$USERNAME is starting. Follow it with:
  tail -f $ROOT/logs/arena-remote.log
Restart: launchctl kickstart -k gui/$(id -u)/$LABEL
Stop:    launchctl bootout gui/$(id -u)/$LABEL

So the Mac doesn't sleep: keep it plugged in with the lid open, and turn on System Settings >
Battery > Options > "Prevent automatic sleeping on power adapter when the display is off".
caffeinate keeps it awake otherwise while the agent runs.
EOF
