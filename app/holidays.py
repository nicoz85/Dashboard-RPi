"""Festività nazionali italiane, calcolate in locale.

Nessuna chiamata di rete e nessuna dipendenza dal calendario
"Festività in Italia" di Google: le date fisse sono note e la
Pasqua si calcola con l'algoritmo di Computus (calendario gregoriano).
Le festività compaiono come un calendario a sé ("Festività italiane"),
così il filtro Tutti / singolo calendario può mostrarle o nasconderle.
Il santo patrono locale si aggiunge da configurazione
(display.local_holidays), perché varia da comune a comune.
"""
from __future__ import annotations

from datetime import date, timedelta

CALENDAR_ID = "festivita-italiane"
CALENDAR_NAME = "Festività italiane"

# (mese, giorno, nome) — festività nazionali a data fissa.
FIXED = [
    (1, 1, "Capodanno"),
    (1, 6, "Epifania"),
    (4, 25, "Festa della Liberazione"),
    (5, 1, "Festa del Lavoro"),
    (6, 2, "Festa della Repubblica"),
    (8, 15, "Ferragosto"),
    (11, 1, "Tutti i Santi"),
    (12, 8, "Immacolata Concezione"),
    (12, 25, "Natale"),
    (12, 26, "Santo Stefano"),
]


def easter_sunday(year: int) -> date:
    """Domenica di Pasqua con l'algoritmo di Computus anonimo."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def italian_holidays(start: date, end: date,
                     local_holidays: list[dict] | None = None) -> list[dict]:
    """Eventi tutto-il-giorno delle festività tra start ed end inclusi."""
    events = []
    for year in range(start.year, end.year + 1):
        days = [(date(year, month, day), name) for month, day, name in FIXED]
        easter = easter_sunday(year)
        days.append((easter, "Pasqua"))
        days.append((easter + timedelta(days=1), "Lunedì dell'Angelo (Pasquetta)"))
        for local in local_holidays or []:
            try:
                days.append((date(year, int(local["month"]), int(local["day"])),
                             str(local["name"])))
            except (KeyError, TypeError, ValueError):
                continue  # voce di configurazione non valida: si salta
        for day, name in sorted(days):
            if start <= day <= end:
                events.append({
                    "id": f"festivita-{day.isoformat()}",
                    "title": name,
                    "start": day.isoformat(),
                    "end": (day + timedelta(days=1)).isoformat(),
                    "all_day": True,
                    "calendar": CALENDAR_NAME,
                    "calendar_id": CALENDAR_ID,
                    "location": "",
                    "source": "holidays",
                })
    return events
