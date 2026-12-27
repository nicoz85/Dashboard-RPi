"""Aggiornamento dal touch: stato visibile, registro e avvio protetto.

Il problema da evitare e' l'attesa muta: lo script che scarica da GitHub
e riavvia il servizio ``dashboard-rpi`` gira fuori dal servizio stesso
(unita' transitoria ``systemd-run --user`` quando disponibile, altrimenti
processo distaccato con ``setsid``), cosi' il riavvio non puo' ucciderlo
a meta'. Ogni fase viene scritta in ``data/update-status.json`` e le
ultime righe di ``data/update.log`` sono esposte alla pagina di
manutenzione: Nico vede sempre cosa sta succedendo, in italiano semplice,
senza tastiera.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

STATUS_FILENAME = "update-status.json"
LOG_FILENAME = "update.log"

# Fasi mostrate a schermo, in ordine. Le chiavi sono quelle scritte nel
# file di stato dallo script di aggiornamento.
PHASE_LABELS = {
    "idle": "Nessun aggiornamento in corso",
    "starting": "Preparo l'aggiornamento",
    "downloading": "Scarico da GitHub",
    "restarting": "Riavvio servizio",
    "waiting": "Aspetto che torni",
    "success": "Aggiornamento riuscito",
    "error": "Aggiornamento non riuscito",
}
ACTIVE_PHASES = ("starting", "downloading", "restarting", "waiting")

# Oltre questo silenzio uno stato "in corso" e' considerato interrotto:
# lo scarico ha un timeout di 60 secondi e l'attesa del servizio si
# aggiorna a ogni controllo, quindi 5 minuti senza notizie sono un guasto.
STALE_AFTER_SECONDS = 300

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def status_path(data_dir: Path) -> Path:
    return Path(data_dir) / STATUS_FILENAME


def log_path(data_dir: Path) -> Path:
    return Path(data_dir) / LOG_FILENAME


def write_status(data_dir: Path, phase: str, message: str, *,
                 ok: bool | None = None, error: str | None = None,
                 started_at: float | None = None,
                 version_before: str | None = None,
                 version_after: str | None = None,
                 now: float | None = None) -> dict:
    """Scrive lo stato in modo atomico: chi legge non vede mai meta' file."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    moment = time.time() if now is None else now
    previous = _read_raw(data_dir) or {}
    payload = {
        "phase": phase,
        "label": PHASE_LABELS.get(phase, phase),
        "message": message,
        "ok": ok,
        "error": error,
        "running": phase in ACTIVE_PHASES,
        "started_at": started_at or previous.get("started_at") or moment,
        "updated_at": moment,
        "finished_at": moment if phase in ("success", "error") else None,
        "version_before": version_before or previous.get("version_before"),
        "version_after": version_after or previous.get("version_after"),
    }
    target = status_path(data_dir)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, target)
    return payload


def _read_raw(data_dir: Path) -> dict | None:
    try:
        payload = json.loads(status_path(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def log_tail(data_dir: Path, lines: int = 12) -> list[str]:
    """Ultime righe del registro, ripulite e accorciate per il pannello."""
    try:
        raw = log_path(data_dir).read_bytes()[-65536:]
    except OSError:
        return []
    text = raw.decode("utf-8", errors="replace")
    cleaned = []
    for line in text.splitlines():
        line = _ANSI_RE.sub("", line).rstrip()
        if line.strip():
            cleaned.append(line[:220])
    return cleaned[-lines:]


def read_status(data_dir: Path, now: float | None = None) -> dict:
    """Stato per la pagina di manutenzione: fase, esito, errore, registro."""
    data_dir = Path(data_dir)
    moment = time.time() if now is None else now
    raw = _read_raw(data_dir)
    if raw is None:
        if status_path(data_dir).exists():
            payload = {
                "phase": "error", "ok": False, "running": False,
                "message": "Il file di stato dell'aggiornamento non e' "
                           "leggibile. Tocca «Verifica repository» e, se "
                           "serve, riprova l'aggiornamento.",
                "error": "File data/update-status.json non leggibile.",
                "started_at": None, "updated_at": None,
                "finished_at": None,
                "version_before": None, "version_after": None,
            }
        else:
            payload = {
                "phase": "idle", "ok": None, "running": False,
                "message": "Nessun aggiornamento eseguito finora da "
                           "questa dashboard.",
                "error": None, "started_at": None, "updated_at": None,
                "finished_at": None,
                "version_before": None, "version_after": None,
            }
    else:
        payload = dict(raw)
        phase = payload.get("phase") or "idle"
        payload["phase"] = phase
        payload["running"] = phase in ACTIVE_PHASES
        updated = payload.get("updated_at")
        if (payload["running"] and isinstance(updated, (int, float))
                and moment - updated > STALE_AFTER_SECONDS):
            # Lo script e' morto senza scrivere l'esito (per esempio
            # ucciso dal riavvio del servizio): dillo, non restare muto.
            payload.update({
                "phase": "error", "ok": False, "running": False,
                "message": "Aggiornamento interrotto: nessuna notizia da "
                           f"{int(moment - updated)} secondi. Esci al "
                           "desktop con «Esci al desktop», tocca "
                           "«Aggiorna Dashboard», poi riapri la "
                           "dashboard e controlla qui la versione.",
                "error": "Stato fermo oltre "
                         f"{STALE_AFTER_SECONDS} secondi.",
            })
    payload["label"] = PHASE_LABELS.get(payload["phase"], payload["phase"])
    started = payload.get("started_at")
    end = payload.get("finished_at") or moment
    payload["elapsed_seconds"] = (
        max(0, int(end - started))
        if isinstance(started, (int, float)) else None)
    payload["log_tail"] = log_tail(data_dir)
    payload["log_file"] = "data/" + LOG_FILENAME
    return payload


def is_running(data_dir: Path, now: float | None = None) -> bool:
    return bool(read_status(data_dir, now=now).get("running"))


def build_launch(project_root: Path, data_dir: Path, port: int,
                 which=shutil.which, now: float | None = None):
    """Comando per avviare lo script fuori dal servizio dashboard-rpi.

    Preferenza: unita' transitoria ``systemd-run --user`` (cgroup suo:
    ``systemctl --user restart dashboard-rpi`` non la tocca). Ripiego:
    processo distaccato con nuova sessione (``setsid``), che con
    ``KillMode=process`` nel servizio sopravvive comunque al riavvio.
    Restituisce (modalita', comando, ambiente_extra).
    """
    project_root = Path(project_root)
    data_dir = Path(data_dir)
    script = project_root / "scripts" / "update.sh"
    log_file = log_path(data_dir)
    env = {
        "DASHBOARD_PORT": str(port),
        "DASHBOARD_SERVICE": "dashboard-rpi",
        "DASHBOARD_DATA_DIR": str(data_dir),
    }
    systemd_run = which("systemd-run")
    if systemd_run:
        stamp = time.strftime("%Y%m%d%H%M%S",
                              time.localtime(time.time() if now is None else now))
        unit = f"dashboard-rpi-update-{stamp}-{os.getpid()}"
        # La shell di appoggio manda tutto nel registro visibile dal
        # touch; lo script scrive comunque fasi ed esito nel JSON.
        wrapper = (
            'exec >>"$1" 2>&1; cd "$2" || exit 1; '
            'exec /bin/bash "$3"')
        command = [
            systemd_run, "--user", "--collect",
            f"--unit={unit}",
            "--description=Aggiornamento Dashboard",
            f"--setenv=DASHBOARD_PORT={port}",
            "--setenv=DASHBOARD_SERVICE=dashboard-rpi",
            f"--setenv=DASHBOARD_DATA_DIR={data_dir}",
            "/bin/bash", "-c", wrapper, "dashboard-rpi-update",
            str(log_file), str(project_root), str(script),
        ]
        return "systemd-run", command, env
    return "detached", ["/bin/bash", str(script)], env


def launch_update(project_root: Path, data_dir: Path, port: int, *,
                  which=shutil.which, run=subprocess.run,
                  popen=subprocess.Popen) -> dict:
    """Avvia l'aggiornamento e registra subito la prima fase.

    Se ``systemd-run`` c'e' ma fallisce (per esempio sessione utente non
    raggiungibile), si ripiega sul processo distaccato invece di
    arrendersi: l'utente ha solo il touch.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    # Registro nuovo a ogni tentativo: le righe mostrate sono quelle di
    # questo aggiornamento, non di uno vecchio.
    try:
        log_path(data_dir).write_text(
            "Avvio aggiornamento dalla dashboard…\n", encoding="utf-8")
    except OSError:
        pass
    write_status(data_dir, "starting",
                 "Preparo l'aggiornamento: avvio lo scarico da GitHub.",
                 started_at=started)
    mode, command, env = build_launch(project_root, data_dir, port,
                                      which=which, now=started)
    full_env = {**os.environ, **env}
    if mode == "systemd-run":
        try:
            result = run(command, capture_output=True, text=True,
                         timeout=15, env=full_env)
            if result.returncode == 0:
                return {"ok": True, "mode": mode, "started_at": started}
            detail = (result.stderr or result.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            detail = str(exc)
        # Ripiego distaccato, dichiarato nel registro.
        try:
            with open(log_path(data_dir), "a", encoding="utf-8") as log:
                log.write("Avvio protetto con systemd-run non riuscito "
                          f"({detail[:200]}): uso il processo "
                          "distaccato.\n")
        except OSError:
            pass
        mode, command, env = build_launch(
            project_root, data_dir, port, which=lambda _name: None,
            now=started)
    log_handle = open(log_path(data_dir), "ab")
    try:
        popen(command, stdout=log_handle, stderr=subprocess.STDOUT,
              stdin=subprocess.DEVNULL, start_new_session=True,
              close_fds=True, cwd=str(project_root), env=full_env)
    finally:
        log_handle.close()
    return {"ok": True, "mode": mode, "started_at": started}
