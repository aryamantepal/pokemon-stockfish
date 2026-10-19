#!/usr/bin/env bash
# Lets web traffic reach the Arena server only through Cloudflare, so nobody can
# skip it by using the server's IP. SSH stays open for deploys. Run from your own
# machine with the AWS CLI logged in; rerun if Cloudflare's ranges change.
#
#   deploy/firewall.sh [instance name, default arena]
set -euo pipefail

INSTANCE="${1:-arena}"
v4=$(curl -fsS https://www.cloudflare.com/ips-v4)
v6=$(curl -fsS https://www.cloudflare.com/ips-v6)
[[ -n "$v4" && -n "$v6" ]] || { echo "Got no Cloudflare ranges; firewall unchanged." >&2; exit 1; }
json_list() { printf '%s\n' $1 | sed 's/.*/"&"/' | paste -sd, -; }

# Replaces every open port on the instance with exactly these
aws lightsail put-instance-public-ports --instance-name "$INSTANCE" --port-infos "[
  {\"fromPort\": 22, \"toPort\": 22, \"protocol\": \"tcp\", \"cidrs\": [\"0.0.0.0/0\"], \"ipv6Cidrs\": [\"::/0\"]},
  {\"fromPort\": 80, \"toPort\": 80, \"protocol\": \"tcp\", \"cidrs\": [$(json_list "$v4")], \"ipv6Cidrs\": [$(json_list "$v6")]}
]"
aws lightsail get-instance-port-states --instance-name "$INSTANCE" \
  --query 'portStates[].[fromPort, state, length(cidrs), length(ipv6Cidrs)]' --output table
