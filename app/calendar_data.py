from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


def demo_events(timezone: str = "Europe/Rome", now: datetime | None = None) -> list[dict]:
    """Eventi fittizi relativi a oggi, solo per valutare layout e leggibilità."""
    tz = ZoneInfo(timezone)
    today = (now or datetime.now(tz)).astimezone(tz).date()

    def at(day_offset: int, hour: int, minute: int = 0) -> str:
        return datetime.combine(today + timedelta(days=day_offset), time(hour, minute), tz).isoformat()

    return [
        _event("demo-1", "Colazione lenta", at(0, 8, 30), at(0, 9, 15), "Personale"),
        _event("demo-2", "Passeggiata sul lago", at(0, 17, 30), at(0, 18, 30), "Personale"),
        _event("demo-3", "Cena con amici", at(0, 20, 0), at(0, 22, 0), "Sociale"),
        _event("demo-4", "Mercato", at(1, 9, 0), at(1, 10, 0), "Personale"),
        _event("demo-5", "Chiamata programmata", at(1, 15, 0), at(1, 15, 30), "Calendario"),
        _event("demo-6", "Giornata libera", _date(today + timedelta(days=3)), _date(today + timedelta(days=4)), "Personale", all_day=True),
        _event("demo-7", "Trekking in montagna", at(5, 8, 0), at(5, 16, 0), "Personale"),
    ]


def _date(value) -> str:
    return value.isoformat()


def _event(event_id, title, start, end, calendar, all_day=False):
    return {
        "id": event_id,
        "title": title,
        "start": start,
        "end": end,
        "all_day": all_day,
        "calendar": calendar,
        "calendar_id": calendar.lower().replace(" ", "-"),
        "location": "",
        "source": "demo",
    }


def sort_events(events: list[dict]) -> list[dict]:
    return sorted(events, key=lambda event: (str(event.get("start", "")), event.get("title", "")))


def group_events_by_day(events: list[dict], timezone: str = "Europe/Rome") -> list[dict]:
    tz = ZoneInfo(timezone)
    groups: dict[str, list[dict]] = {}
    for event in sort_events(events):
        start = str(event.get("start", ""))
        if event.get("all_day") or "T" not in start:
            day = start[:10]
        else:
            try:
                day = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(tz).date().isoformat()
            except ValueError:
                day = start[:10]
        groups.setdefault(day, []).append(event)
    return [{"date": day, "events": groups[day]} for day in sorted(groups)]
