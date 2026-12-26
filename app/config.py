from __future__ import annotations

import copy
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG = {
    "location_name": "Como",
    "latitude": 45.8081,
    "longitude": 9.0852,
    "timezone": "Europe/Rome",
    "language": "it-IT",
    "demo_mode": False,
    "server": {"host": "127.0.0.1", "port": 8765},
    "refresh": {"state_seconds": 300, "weather_minutes": 30},
    "display": {
        # Sfondo: "auto" = e-ink di giorno e nero di notte,
        # "eink" = sempre grigio carta, "nero" = sempre nero.
        "theme": "auto",
        # Luminosita generale del pannello (retroilluminazione).
        "brightness_percent": 100,
        # Scorrimento automatico pagine e tempo di transizione.
        "auto_slide_enabled": False,
        "auto_slide_seconds": 15,
        "auto_home_seconds": 120,
        "show_italian_holidays": True,
        # Festività locali aggiuntive (santi patroni). Per Nico: Como e Milano.
        "local_holidays": [
            {"month": 8, "day": 31, "name": "Sant'Abbondio (patrono di Como)"},
            {"month": 12, "day": 7, "name": "Sant'Ambrogio (patrono di Milano)"},
        ],
        "night_mode": {
            "enabled": True,
            "start": "21:30",
            "end": "07:00",
            "dim_opacity": 0.28,
        },
    },
    # Avviso "Ora di uscire": popup all'ora impostata nei giorni
    # lavorativi, con meteo del tragitto e tempo di percorrenza.
    # Le coordinate di casa NON vanno nel repository: qui c'e' Como
    # centro; nel config.json locale si possono precisare.
    "leave_reminder": {
        "enabled": True,
        "time": "19:00",
        "prewarn_minutes": 15,
        "days": [1, 2, 3, 4, 5],  # 1=lunedi ... 7=domenica
        "snooze_minutes": 15,
        "max_snoozes": 2,
        # Tempo effettivo col traffico: solo con chiave TomTom gratuita
        # nel config.json locale. Senza chiave, nessun tempo mostrato.
        "tomtom_api_key": "",
        "from": {"name": "Cerro Maggiore (IPG Photonics)",
                 "latitude": 45.5978, "longitude": 8.9652},
        "to": {"name": "Como", "latitude": 45.8081, "longitude": 9.0852},
    },
    # Standby serale del pannello: schermo al minimo/spento dalle 20:00,
    # si riaccende toccandolo e torna in standby dopo qualche minuto
    # finche' non arriva l'ora di fine.
    "display_sleep": {
        "enabled": True,
        "start": "20:00",
        "end": "07:00",
        "resleep_minutes": 5,
        "brightness_percent": 5,
    },
    "google": {
        "enabled": False,
        "calendar_ids": ["all"],
        "task_list_id": "@default",
        "credentials_path": "~/.config/dashboard-rpi/google-client-secret.json",
        "token_path": "~/.config/dashboard-rpi/google-token.json",
    },
}


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_config(path: str | Path | None = None) -> dict:
    """Carica config.json se presente; altrimenti usa i default sicuri."""
    config_path = Path(path).expanduser() if path else PROJECT_ROOT / "config.json"
    if not config_path.exists():
        return copy.deepcopy(DEFAULT_CONFIG)
    with config_path.open(encoding="utf-8") as handle:
        user_config = json.load(handle)
    if not isinstance(user_config, dict):
        raise ValueError(f"La configurazione in {config_path} deve essere un oggetto JSON")
    return deep_merge(DEFAULT_CONFIG, user_config)


def public_config(config: dict) -> dict:
    """Solo i valori che servono al frontend; mai percorsi di credenziali."""
    return {
        "location_name": config["location_name"],
        "timezone": config["timezone"],
        "language": config["language"],
        "demo_mode": bool(config["demo_mode"]),
        "refresh": config["refresh"],
        "display": config["display"],
        # Del promemoria uscita servono orari e nomi, non le coordinate
        # precise che l'utente puo' aver messo nel config locale.
        "leave_reminder": {
            k: v for k, v in config.get("leave_reminder", {}).items()
            if k not in ("from", "to", "tomtom_api_key")
        },
        "display_sleep": config.get("display_sleep", {}),
        "google_enabled": bool(config.get("google", {}).get("enabled")),
    }


# --- Impostazioni modificabili dal pannello (pagina Config) ---------------
# Lista chiusa: dal touch si toccano solo questi valori. Chiavi TomTom,
# credenziali Google e coordinate non sono mai esposte né modificabili qui.
EDITABLE_SETTINGS = {
    # percorso nel config: (tipo, minimo, massimo)
    "leave_reminder.enabled": ("bool", None, None),
    "leave_reminder.time": ("time", None, None),
    "leave_reminder.prewarn_minutes": ("int", 0, 60),
    "leave_reminder.snooze_minutes": ("int", 5, 60),
    "leave_reminder.max_snoozes": ("int", 0, 5),
    "display_sleep.enabled": ("bool", None, None),
    "display_sleep.start": ("time", None, None),
    "display_sleep.end": ("time", None, None),
    "display_sleep.brightness_percent": ("int", 0, 50),
    "display_sleep.resleep_minutes": ("int", 1, 30),
    "display.night_mode.enabled": ("bool", None, None),
    "display.night_mode.start": ("time", None, None),
    "display.night_mode.end": ("time", None, None),
    "display.night_mode.dim_percent": ("int", 0, 60),
    "display.theme": ("choice", ("auto", "eink", "nero"), None),
    "display.brightness_percent": ("int", 10, 100),
    "display.auto_slide_enabled": ("bool", None, None),
    "display.auto_slide_seconds": ("int", 5, 120),
    "display.auto_home_seconds": ("int", 0, 600),
    "display.show_italian_holidays": ("bool", None, None),
}


def _get_path(config: dict, dotted: str):
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _set_path(config: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    node = config
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def editable_settings(config: dict) -> dict:
    """Valori correnti delle impostazioni da pannello, in forma piatta."""
    values = {}
    for dotted in EDITABLE_SETTINGS:
        if dotted == "display.night_mode.dim_percent":
            opacity = _get_path(config, "display.night_mode.dim_opacity")
            values[dotted] = round((opacity or 0) * 100)
        else:
            values[dotted] = _get_path(config, dotted)
    return values


def apply_settings(config: dict, updates: dict) -> dict:
    """Valida e applica le modifiche dal pannello; solleva ValueError."""
    if not isinstance(updates, dict) or not updates:
        raise ValueError("Nessuna impostazione da salvare.")
    for dotted, value in updates.items():
        if dotted not in EDITABLE_SETTINGS:
            raise ValueError(f"Impostazione non modificabile: {dotted}")
        kind, low, high = EDITABLE_SETTINGS[dotted]
        if kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{dotted}: serve vero/falso.")
        elif kind == "time":
            parts = str(value).split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts):
                raise ValueError(f"{dotted}: ora non valida.")
            hour, minute = int(parts[0]), int(parts[1])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"{dotted}: ora non valida.")
            value = f"{hour:02d}:{minute:02d}"
        elif kind == "choice":
            if value not in low:
                raise ValueError(f"{dotted}: scelta non valida.")
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{dotted}: serve un numero intero.")
            if not (low <= value <= high):
                raise ValueError(f"{dotted}: fuori intervallo ({low}–{high}).")
        if dotted == "display.night_mode.dim_percent":
            _set_path(config, "display.night_mode.dim_opacity", value / 100)
        else:
            _set_path(config, dotted, value)
    return editable_settings(config)


def save_local_config(config: dict, path: str | Path | None = None) -> Path:
    """Salva nel config.json locale preservando tutto il resto (chiavi incluse)."""
    import os
    import tempfile

    config_path = Path(path).expanduser() if path else PROJECT_ROOT / "config.json"
    existing = {}
    if config_path.exists():
        try:
            existing = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    merged = deep_merge(existing if isinstance(existing, dict) else {}, config)
    fd, tmp = tempfile.mkstemp(dir=str(config_path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(merged, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, config_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return config_path


# --- Backup configurazione (solo locale, mai su GitHub) -------------------
_SECRET_KEYS = {"tomtom_api_key", "api_key", "token", "password", "secret",
                "credentials_path", "token_path", "latitude", "longitude"}

def sanitized_backup(config: dict) -> dict:
    """Copia per backup senza segreti né coordinate precise.

    La chiave TomTom e le coordinate dei luoghi NON entrano nel backup:
    al ripristino vanno reinserite. Il file resta solo sul dispositivo.
    """
    def clean(node):
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items()
                    if k not in _SECRET_KEYS}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return copy.deepcopy(node)
    backup = clean(config)
    backup.pop("google", None)
    return {"tipo": "backup-configurazione-dashboard", "versione": 1,
            "configurazione": backup}
