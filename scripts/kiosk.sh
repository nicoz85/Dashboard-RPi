#!/usr/bin/env bash
# Apre la dashboard a tutto schermo in Chromium (modalità kiosk).
set -euo pipefail
URL="${DASHBOARD_URL:-http://127.0.0.1:8765}"

# Avvia il backend solo ora, su richiesta: niente avvio automatico.
systemctl --user start dashboard-rpi.service >/dev/null 2>&1 || true

# Aspetta che il backend risponda (massimo ~30 secondi).
for _ in $(seq 1 30); do
  if curl -fs "$URL/api/health" >/dev/null 2>&1; then break; fi
  sleep 1
done

BROWSER=""
for candidate in chromium-browser chromium google-chrome; do
  if command -v "$candidate" >/dev/null 2>&1; then BROWSER="$candidate"; break; fi
done
if [ -z "$BROWSER" ]; then
  echo "Chromium non trovato. Installalo con: sudo apt install chromium-browser" >&2
  exit 1
fi

# Su X11 disattiva screen saver e spegnimento schermo; su Wayland è un no-op.
if [ -n "${DISPLAY:-}" ] && command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset -dpms || true
  xset s noblank || true
fi

# Profilo dedicato: se Chromium e' gia' aperto (per esempio dal desktop),
# senza un profilo separato la nuova finestra eredita quella esistente e
# --kiosk viene ignorato, con la dashboard non a tutto schermo.
PROFILE_DIR="$HOME/.config/dashboard-rpi/chromium"
mkdir -p "$PROFILE_DIR"

exec "$BROWSER" \
  --kiosk \
  --user-data-dir="$PROFILE_DIR" \
  --password-store=basic \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --overscroll-history-navigation=0 \
  --check-for-update-interval=31536000 \
  --app="$URL"
