#!/usr/bin/env bash
# Cuts every connection to PostgreSQL until chaos/heal.sh runs.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"
api -X POST "$TOXIPROXY/proxies/postgres" -d '{"enabled":false}' >/dev/null
echo "database outage: the proxy is disabled"
