#!/usr/bin/env bash
# Aggiorna la dashboard da GitHub dal collegamento sul desktop (solo touch,
# niente tastiera) e poi la riapre a tutto schermo.
# In caso di errore mostra una finestra chiudibile col tocco e lascia
# il dettaglio in data/update.log.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p data
LOG="data/update.log"

notify() {
  command -v notify-send >/dev/null 2>&1 && notify-send "Dashboard" "$1" || true
}

notify "Aggiornamento in corso…"
if scripts/update.sh >"$LOG" 2>&1; then
  notify "Dashboard aggiornata."
  exec scripts/kiosk.sh
else
  notify "Aggiornamento non riuscito: vedi data/update.log"
  if command -v zenity >/dev/null 2>&1; then
    zenity --error --title="Aggiornamento dashboard" \
      --text="Aggiornamento non riuscito.\n\n$(tail -n 8 "$LOG")" \
      --ok-label="Chiudi" 2>/dev/null || true
  fi
  exit 1
fi
