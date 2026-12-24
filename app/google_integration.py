"""Confine per la futura integrazione Google Calendar + Google Tasks.

Stato attuale: NON collegato. Questo modulo definisce permessi, percorsi e
normalizzazione dei dati, ma non contiene credenziali e non simula un login.
La procedura completa per la fase successiva è in docs/google-setup.md.
"""
from __future__ import annotations

from pathlib import Path

# Permessi minimi previsti:
# - Calendar: sola lettura degli eventi.
# - Tasks: lettura/scrittura solo perché dalla dashboard si potranno
#   spuntare le attività; se Nico preferirà la sola lettura si userà
#   ".../auth/tasks.readonly" e i pulsanti di modifica verranno disattivati.
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/tasks",
]


class GoogleNotConfigured(RuntimeError):
    pass


def google_status(config: dict) -> dict:
    google = config.get("google", {})
    credentials = Path(str(google.get("credentials_path", ""))).expanduser()
    token = Path(str(google.get("token_path", ""))).expanduser()
    enabled = bool(google.get("enabled"))
    return {
        "enabled": enabled,
        "connected": bool(enabled and credentials.exists() and token.exists()),
        "calendar_ids": google.get("calendar_ids", ["all"]),
        "scopes": GOOGLE_SCOPES,
        "message": (
            "Google è abilitato in configurazione ma manca ancora il collegamento OAuth."
            if enabled
            else "Google non ancora collegato: fase successiva."
        ),
    }


def fetch_google_events(config: dict, days: int = 7) -> list[dict]:
    """Da implementare nella fase Google.

    Dovrà: leggere calendar_ids dalla config ("all" = tutti i calendari
    visibili dell'account, altrimenti solo gli ID elencati), interrogare
    ogni calendario selezionato e restituire eventi normalizzati con
    normalize_google_event(). Il token resterà fuori dal repository.
    """
    raise GoogleNotConfigured(google_status(config)["message"])


def normalize_google_event(raw: dict, calendar_name: str = "",
                           calendar_id: str = "") -> dict:
    start = raw.get("start") or {}
    end = raw.get("end") or {}
    all_day = "date" in start
    return {
        "id": raw.get("id", ""),
        "title": raw.get("summary") or "(senza titolo)",
        "start": start.get("date") or start.get("dateTime") or "",
        "end": end.get("date") or end.get("dateTime") or "",
        "all_day": all_day,
        "calendar": calendar_name,
        "calendar_id": calendar_id or calendar_name,
        "location": raw.get("location", ""),
        "source": "google",
    }


def normalize_google_task(raw: dict) -> dict:
    return {
        "id": raw.get("id", ""),
        "title": raw.get("title") or "(senza titolo)",
        "done": raw.get("status") == "completed",
        "due": raw.get("due"),
        "source": "google",
    }
