#!/usr/bin/env bash
# Removes every fault.
set -euo pipefail
. "$(dirname "$0")/_lib.sh"
api -X POST "$TOXIPROXY/proxies/postgres" -d '{"enabled":true}' >/dev/null
api -X DELETE "$TOXIPROXY/proxies/postgres/toxics/slow" >/dev/null 2>&1 || true
echo "all faults removed"
