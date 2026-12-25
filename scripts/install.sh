#!/usr/bin/env bash
# Installa la dashboard su Raspberry Pi OS.
# Idempotente: si può rilanciare senza perdere configurazione o attività.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

echo "== Dashboard RPI: installazione in $PROJECT_DIR"

command -v python3 >/dev/null || { echo "Python 3 non trovato." >&2; exit 1; }
python3 - <<'PY'
import sys
if sys.version_info < (3, 9):
    raise SystemExit("Serve Python 3.9 o successivo (Raspberry Pi OS recente va bene).")
PY

# 1) Configurazione locale (mai sovrascritta se esiste già)
if [ ! -f config.json ]; then
  cp config.example.json config.json
  echo "Creato config.json dai valori di esempio (Como, Europe/Rome, dati demo)."
else
  echo "config.json esistente: lo lascio com'è."
fi
mkdir -p data

# 2) Servizio systemd utente per il backend
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/dashboard-rpi.service" <<EOF
[Unit]
Description=Dashboard RPI (backend locale)
After=network-online.target

[Service]
WorkingDirectory=$PROJECT_DIR
ExecStart=/usr/bin/python3 $PROJECT_DIR/app/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now dashboard-rpi.service
echo "Servizio dashboard-rpi attivo su http://127.0.0.1:8765"

# Il servizio utente parte al login grafico; con linger parte anche senza login.
if command -v loginctl >/dev/null 2>&1; then
  loginctl enable-linger "$USER" 2>/dev/null || \
    echo "Nota: per avviare senza login esegui: sudo loginctl enable-linger $USER"
fi

# 3) Avvio automatico del kiosk al login grafico
chmod +x scripts/*.sh
AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"
cat > "$AUTOSTART_DIR/dashboard-rpi-kiosk.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dashboard RPI Kiosk
Exec=$PROJECT_DIR/scripts/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF

# Raspberry Pi OS recente usa labwc (Wayland): registra anche lì, una sola volta.
LABWC_AUTOSTART="$HOME/.config/labwc/autostart"
if [ -d "$HOME/.config/labwc" ]; then
  touch "$LABWC_AUTOSTART"
  if ! grep -q "dashboard_RPI/scripts/kiosk.sh\|dashboard-rpi.*kiosk" "$LABWC_AUTOSTART"; then
    echo "$PROJECT_DIR/scripts/kiosk.sh &" >> "$LABWC_AUTOSTART"
  fi
fi

# 3b) Collegamento sul desktop per lanciare la dashboard dal touch,
# senza terminale (utile dopo essere usciti dal kiosk con i tre puntini).
DESKTOP_DIR="$HOME/Desktop"
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_DIR/Dashboard.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dashboard
Comment=Apri la dashboard a tutto schermo
Exec=$PROJECT_DIR/scripts/kiosk.sh
Icon=chromium-browser
Terminal=false
Categories=Utility;
EOF
chmod +x "$DESKTOP_DIR/Dashboard.desktop"
cat > "$DESKTOP_DIR/Aggiorna-Dashboard.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Aggiorna Dashboard
Comment=Scarica l'ultima versione da GitHub e riapri la dashboard
Exec=$PROJECT_DIR/scripts/update-desktop.sh
Icon=system-software-update
Terminal=false
Categories=Utility;
EOF
chmod +x "$DESKTOP_DIR/Aggiorna-Dashboard.desktop"
echo "Collegamenti 'Dashboard' e 'Aggiorna Dashboard' creati sul desktop."

# 4) Permessi retroilluminazione per lo standby serale (20:00 -> tocco).
# Senza questa regola la dashboard usa solo la schermata nera software.
if [ -d /sys/class/backlight ] && [ -n "$(ls /sys/class/backlight 2>/dev/null)" ]; then
  if echo 'SUBSYSTEM=="backlight", ACTION=="add|change", RUN+="/bin/chgrp video /sys/class/backlight/%k/brightness /sys/class/backlight/%k/bl_power", RUN+="/bin/chmod 664 /sys/class/backlight/%k/brightness /sys/class/backlight/%k/bl_power"' \
      | sudo tee /etc/udev/rules.d/99-dashboard-backlight.rules >/dev/null 2>&1; then
    sudo udevadm control --reload-rules 2>/dev/null || true
    sudo udevadm trigger --subsystem-match=backlight 2>/dev/null || true
    sudo usermod -aG video "$USER" 2>/dev/null || true
    echo "Permessi retroilluminazione impostati (gruppo video; attivi dal prossimo login)."
  else
    echo "Nota: permessi retroilluminazione non impostati; lo standby usera' la schermata nera software."
  fi
fi

if ! command -v chromium-browser >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1; then
  echo "Attenzione: Chromium non trovato. Installalo con:"
  echo "  sudo apt update && sudo apt install -y chromium-browser"
fi

echo
echo "Installazione completata."
echo "- Riavvia il Pi per vedere la dashboard a tutto schermo, oppure lancia ora:"
echo "    $PROJECT_DIR/scripts/kiosk.sh"
echo "- Per aggiornare in futuro basta:"
echo "    $PROJECT_DIR/scripts/update.sh"
