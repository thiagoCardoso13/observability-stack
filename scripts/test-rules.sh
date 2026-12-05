#!/usr/bin/env bash
# Checks the generated rules are current, lint-clean and pass the unit tests. Needs Python 3 with PyYAML and Docker.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
PROM_IMAGE="prom/prometheus:v3.16.0"

"$PY" slo/generate.py --check
docker run --rm --entrypoint promtool -v "$PWD/slo:/slo:ro" "$PROM_IMAGE" check rules /slo/generated/slo-rules.yaml
docker run --rm --entrypoint promtool -v "$PWD/slo:/slo:ro" "$PROM_IMAGE" test rules /slo/tests/burn-rate.test.yaml
