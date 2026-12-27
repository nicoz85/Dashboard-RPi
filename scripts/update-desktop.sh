#!/usr/bin/env bash
# Aggiorna la dashboard da GitHub dal collegamento sul desktop (solo touch,
# niente tastiera) e poi la riapre a tutto schermo.
# Fasi, esito e registro finiscono in data/update-status.json e
# data/update.log: riaprendo la dashboard, i tre puntini li mostrano.
# In caso di errore mostra anche una finestra chiudibile col tocco.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
mkdir -p data
LOG="data/update.log"

notify() {
  command -v notify-send >/dev/null 2>&1 && notify-send "Dashboard" "$1" || true
}

notify "Aggiornamento in corso: scarico da GitHub e riavvio il servizio…"
# Niente redirezione qui: update.sh scrive da solo registro e stato,
# senza righe doppie.
if bash scripts/update.sh; then
  notify "Dashboard aggiornata."
  exec bash scripts/kiosk.sh
else
  notify "Aggiornamento non riuscito: apri la dashboard, tre puntini, per leggere l'esito."
  if command -v zenity >/dev/null 2>&1; then
    zenity --error --title="Aggiornamento dashboard" \
      --text="Aggiornamento non riuscito.\n\n$(tail -n 8 "$LOG" 2>/dev/null)" \
      --ok-label="Chiudi" 2>/dev/null || true
  fi
  exit 1
fi
