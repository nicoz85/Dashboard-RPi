#!/usr/bin/env bash
# Avvia la dashboard in locale (PC o Raspberry Pi) per anteprima.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 app/server.py "$@"
