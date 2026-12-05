#!/usr/bin/env bash
# Usage: chaos/latency.sh [milliseconds]   (default 400)
set -euo pipefail
. "$(dirname "$0")/_lib.sh"
ms="${1:-400}"
api -X DELETE "$TOXIPROXY/proxies/postgres/toxics/slow" >/dev/null 2>&1 || true
api -X POST "$TOXIPROXY/proxies/postgres/toxics" \
  -d "{\"name\":\"slow\",\"type\":\"latency\",\"stream\":\"downstream\",\"attributes\":{\"latency\":$ms,\"jitter\":$((ms / 10))}}" >/dev/null
echo "database latency: +${ms} ms on every response"
