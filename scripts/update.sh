#!/usr/bin/env bash
# Aggiorna la dashboard dal repository Git e riavvia il servizio.
# Sicuro: usa solo fast-forward, non tocca config.json né data/.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d .git ]; then
  echo "Questa cartella non è un clone Git: impossibile aggiornare automaticamente." >&2
  echo "Clona prima il repository, poi rilancia questo script." >&2
  exit 1
fi

echo "Scarico l'ultima versione…"
git pull --ff-only

if systemctl --user list-unit-files dashboard-rpi.service >/dev/null 2>&1; then
  echo "Riavvio il servizio dashboard-rpi…"
  systemctl --user restart dashboard-rpi.service
fi
echo "Fatto. La dashboard è aggiornata."
