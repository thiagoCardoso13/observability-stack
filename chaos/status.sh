#!/usr/bin/env bash
set -euo pipefail
. "$(dirname "$0")/_lib.sh"
api "$TOXIPROXY/proxies/postgres"
echo
