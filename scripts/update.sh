#!/usr/bin/env bash
# Aggiorna la dashboard dal repository Git e riavvia il servizio.
# Sicuro: usa solo fast-forward, non tocca config.json ne' data/.
#
# Ogni fase viene scritta in data/update-status.json e nel registro
# data/update.log, cosi' la pagina di manutenzione (tre puntini, solo
# touch) mostra sempre cosa sta succedendo: Scarico da GitHub, Riavvio
# servizio, Aspetto che torni, esito. Lo scarico ha un timeout di 60
# secondi: GitHub muto non deve bloccare tutto in silenzio. Il successo
# viene dichiarato solo dopo che /api/health risponde con la nuova
# versione in esecuzione.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
DATA_DIR="${DASHBOARD_DATA_DIR:-$ROOT/data}"
case "$DATA_DIR" in
  /*) ;;
  *) DATA_DIR="$ROOT/$DATA_DIR" ;;
esac
mkdir -p "$DATA_DIR"
STATUS_FILE="$DATA_DIR/update-status.json"
LOG_FILE="$DATA_DIR/update.log"
SERVICE="${DASHBOARD_SERVICE:-dashboard-rpi}"
PORT="${DASHBOARD_PORT:-8765}"
GIT_TIMEOUT="${DASHBOARD_UPDATE_GIT_TIMEOUT_SECONDS:-60}"
HEALTH_TIMEOUT="${DASHBOARD_UPDATE_HEALTH_TIMEOUT_SECONDS:-75}"
HEALTH_POLL="${DASHBOARD_UPDATE_HEALTH_POLL_SECONDS:-2}"
STARTED_AT="$(date +%s)"
VERSION_BEFORE=""
VERSION_AFTER=""
LAST_PHASE=""

# Registro nuovo a ogni tentativo: le ultime righe mostrate in
# manutenzione sono quelle di questo aggiornamento.
: >"$LOG_FILE" 2>/dev/null || true

log() {
  printf '%s\n' "$*" >>"$LOG_FILE" 2>/dev/null || true
  if [ -t 1 ]; then printf '%s\n' "$*"; fi
}

log_file() {
  # Contenuto di un file temporaneo (uscita di Git/systemctl) nel registro.
  [ -s "$1" ] || return 0
  cat "$1" >>"$LOG_FILE" 2>/dev/null || true
  if [ -t 1 ]; then cat "$1"; fi
}

write_status() {
  # $1 fase, $2 messaggio, $3 ok (true/false/vuoto), $4 errore
  local phase="$1" message="$2" ok="${3:-}" error="${4:-}"
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$STATUS_FILE" "$phase" "$message" "$ok" "$error" \
      "$STARTED_AT" "$VERSION_BEFORE" "$VERSION_AFTER" <<'PY' 2>/dev/null || true
import json, os, sys, time
path, phase, message, ok, error, started, before, after = sys.argv[1:9]
labels = {
    "starting": "Preparo l'aggiornamento",
    "downloading": "Scarico da GitHub",
    "restarting": "Riavvio servizio",
    "waiting": "Aspetto che torni",
    "success": "Aggiornamento riuscito",
    "error": "Aggiornamento non riuscito",
}
now = time.time()
payload = {
    "phase": phase,
    "label": labels.get(phase, phase),
    "message": message,
    "ok": True if ok == "true" else False if ok == "false" else None,
    "error": error or None,
    "running": phase in ("starting", "downloading", "restarting", "waiting"),
    "started_at": float(started),
    "updated_at": now,
    "finished_at": now if phase in ("success", "error") else None,
    "version_before": before or None,
    "version_after": after or None,
}
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as handle:
    json.dump(payload, handle, ensure_ascii=False, indent=2)
    handle.write("\n")
os.replace(tmp, path)
PY
  fi
  # Nel registro solo i cambi di fase: il battito dell'attesa aggiorna
  # il JSON senza seppellire le righe utili di Git.
  if [ "$phase" != "$LAST_PHASE" ]; then log "$message"; fi
  LAST_PHASE="$phase"
}

fail() {
  # Errore in italiano semplice: cosa e' successo e cosa toccare dopo.
  write_status "error" "$1" "false" "$1"
  exit 1
}

# Un solo aggiornamento alla volta, anche se partono insieme il pulsante
# nella dashboard e il collegamento sul desktop.
if command -v flock >/dev/null 2>&1; then
  exec 9>"$DATA_DIR/update.lock" || true
  if ! flock -n 9; then
    fail "Un aggiornamento e' gia' in corso: aspetta che finisca, poi controlla qui la versione. Non toccare di nuovo Aggiorna finche' non vedi l'esito."
  fi
fi

write_status "starting" "Preparo l'aggiornamento."

if [ ! -d .git ]; then
  fail "Questa cartella non e' una copia Git: non posso scaricare l'aggiornamento da qui. Esci al desktop e chiedi aiuto per clonare di nuovo il repository; configurazione e attivita' restano dove sono."
fi

VERSION_BEFORE="$(git rev-parse --short HEAD 2>/dev/null || true)"
# Il chmod +x dell'installazione cambia solo i permessi degli script:
# Git non deve trattarlo come modifica che blocca l'aggiornamento.
git config core.fileMode false >/dev/null 2>&1 || true

write_status "downloading" "Scarico da GitHub (al massimo $GIT_TIMEOUT secondi)."
PULL_OUT="$(mktemp)"
trap 'rm -f "$PULL_OUT"' EXIT
export GIT_TERMINAL_PROMPT=0
if command -v timeout >/dev/null 2>&1; then
  timeout --foreground "$GIT_TIMEOUT" git pull --ff-only >"$PULL_OUT" 2>&1
else
  git pull --ff-only >"$PULL_OUT" 2>&1
fi
PULL_RC=$?
log_file "$PULL_OUT"
if [ "$PULL_RC" -ne 0 ]; then
  if [ "$PULL_RC" -eq 124 ]; then
    fail "Scarico da GitHub non riuscito: GitHub non ha risposto entro $GIT_TIMEOUT secondi. Controlla che il Raspberry sia connesso a internet, poi tocca di nuovo «Verifica repository» e «Aggiorna e riavvia»."
  elif grep -qiE 'local changes|would be overwritten|uncommitted|dirty' "$PULL_OUT"; then
    fail "Scarico da GitHub non riuscito: sul Raspberry ci sono modifiche locali che l'aggiornamento potrebbe sovrascrivere, quindi non ho forzato niente. Esci al desktop e chiedi aiuto prima di riprovare."
  elif grep -qiE 'not possible to fast-forward|divergent|non-fast-forward' "$PULL_OUT"; then
    fail "Scarico da GitHub non riuscito: la copia sul Raspberry e quella su GitHub sono andate in direzioni diverse, quindi non ho forzato niente. Esci al desktop e chiedi aiuto prima di riprovare."
  elif grep -qiE 'could not resolve|network|connection|timed out|failed to connect' "$PULL_OUT"; then
    fail "Scarico da GitHub non riuscito: il Raspberry non raggiunge GitHub. Controlla la connessione internet, poi tocca di nuovo «Verifica repository» e «Aggiorna e riavvia»."
  else
    fail "Scarico da GitHub non riuscito. Leggi le ultime righe del registro qui sotto, poi tocca di nuovo «Verifica repository» e riprova; se si ripete, esci al desktop e tocca «Aggiorna Dashboard»."
  fi
fi
chmod +x scripts/*.sh >/dev/null 2>&1 || true
VERSION_AFTER="$(git rev-parse --short HEAD 2>/dev/null || true)"
# Il controllo "aggiornamento disponibile" va rifatto da zero.
rm -f "$DATA_DIR/update-check.json"

# Niente avvio automatico, su ogni percorso (installazione,
# aggiornamento, lancio): disabilita il servizio al boot e rimuovi
# le vecchie voci di autostart, cosi' al riavvio compare il desktop.
systemctl --user disable dashboard-rpi.service >/dev/null 2>&1 || true
rm -f "$HOME/.config/autostart/dashboard-rpi-kiosk.desktop" \
      "$HOME/.config/autostart/dashboard-rpi.desktop"
if [ -f "$HOME/.config/labwc/autostart" ]; then
  grep -v "Dashboard-RPi/scripts/kiosk.sh" "$HOME/.config/labwc/autostart" > "$HOME/.config/labwc/autostart.tmp" || true
  mv "$HOME/.config/labwc/autostart.tmp" "$HOME/.config/labwc/autostart"
fi

RESTARTED=0
if command -v systemctl >/dev/null 2>&1 \
   && systemctl --user list-unit-files "$SERVICE.service" >/dev/null 2>&1; then
  write_status "restarting" "Riavvio servizio $SERVICE."
  RESTART_OUT="$(mktemp)"
  if command -v timeout >/dev/null 2>&1; then
    timeout --foreground 30 systemctl --user restart "$SERVICE.service" \
      >"$RESTART_OUT" 2>&1
  else
    systemctl --user restart "$SERVICE.service" >"$RESTART_OUT" 2>&1
  fi
  RESTART_RC=$?
  log_file "$RESTART_OUT"
  rm -f "$RESTART_OUT"
  if [ "$RESTART_RC" -ne 0 ]; then
    fail "I file sono aggiornati, ma il riavvio del servizio $SERVICE non e' riuscito. Esci al desktop, tocca «Dashboard» per riaprirla; se non si apre, riavvia il Raspberry e controlla qui la versione."
  fi
  RESTARTED=1
else
  log "Servizio $SERVICE non trovato: salto il riavvio automatico."
fi

health_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1
  else
    python3 - "$PORT" <<'PY' >/dev/null 2>&1
import sys, urllib.request
urllib.request.urlopen(
    f"http://127.0.0.1:{sys.argv[1]}/api/health", timeout=2).read()
PY
  fi
}

running_new_version() {
  # Dopo il riavvio deve rispondere la nuova versione, non quella vecchia.
  [ "$RESTARTED" -eq 1 ] || return 0
  [ -n "$VERSION_AFTER" ] || return 0
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "http://127.0.0.1:$PORT/api/settings" 2>/dev/null \
      | grep -q "$VERSION_AFTER"
  else
    python3 - "$PORT" "$VERSION_AFTER" <<'PY' >/dev/null 2>&1
import sys, urllib.request
body = urllib.request.urlopen(
    f"http://127.0.0.1:{sys.argv[1]}/api/settings", timeout=2).read()
raise SystemExit(0 if sys.argv[2].encode() in body else 1)
PY
  fi
}

write_status "waiting" "Aspetto che torni: controllo che la dashboard risponda di nuovo."
WAITED=0
while :; do
  if health_ok && running_new_version; then
    break
  fi
  if [ "$WAITED" -ge "$HEALTH_TIMEOUT" ]; then
    fail "I file sono aggiornati, ma la dashboard non e' tornata entro $HEALTH_TIMEOUT secondi. Esci al desktop e tocca «Dashboard»; se non si apre, riavvia il Raspberry, poi apri i tre puntini e controlla versione e registro."
  fi
  sleep "$HEALTH_POLL"
  WAITED=$((WAITED + HEALTH_POLL))
  # Battito regolare: la pagina sa che siamo vivi e in quale fase.
  write_status "waiting" "Aspetto che torni: la dashboard non risponde ancora, continuo a controllare."
done

if [ "$RESTARTED" -eq 1 ]; then
  write_status "success" "Aggiornamento riuscito: ora e' in esecuzione la versione ${VERSION_AFTER:-nuova}." "true"
else
  write_status "success" "File aggiornati alla versione ${VERSION_AFTER:-nuova}, ma il servizio $SERVICE non e' stato riavviato: chiudi la dashboard dai tre puntini e riaprila dal desktop per usare la nuova versione." "true"
fi
log "Fatto. La dashboard e' aggiornata."
