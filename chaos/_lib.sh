#!/usr/bin/env bash
# Shared helpers: the Toxiproxy API is published on the loopback interface.
TOXIPROXY="${TOXIPROXY_URL:-http://127.0.0.1:8474}"

api() {
  curl -fsS -H 'Content-Type: application/json' "$@"
}
