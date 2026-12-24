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
    "demo_mode": True,
    "server": {"host": "127.0.0.1", "port": 8765},
    "refresh": {"state_seconds": 300, "weather_minutes": 30},
    "display": {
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
        "google_enabled": bool(config.get("google", {}).get("enabled")),
    }
