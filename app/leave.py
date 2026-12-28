"""Promemoria "Ora di uscire": meteo del tragitto e tempo di percorrenza.

Meteo da Open-Meteo (senza chiave) per partenza e arrivo. Il tempo di
percorrenza si mostra solo se e' quello effettivo col traffico in
tempo reale (TomTom, chiave gratuita nel config locale): un tempo
teorico senza traffico o un valore fisso "di solito" non servono a
decidere, quindi senza chiave non si mostra nessun tempo. Nessun
messaggio motivazionale: solo fatti utili per decidere quando partire.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.holidays import italian_holidays
from app.weather import weather_label


def is_leave_day(day: date, config: dict) -> bool:
    """Vero nei giorni lavorativi impostati, festività escluse."""
    leave = config.get("leave_reminder", {})
    if not leave.get("enabled", True):
        return False
    if day.isoweekday() not in leave.get("days", [1, 2, 3, 4, 5]):
        return False
    local = config.get("display", {}).get("local_holidays")
    return not italian_holidays(day, day, local)


def _hourly_window(payload: dict, now: datetime, hours: int = 2) -> list[dict]:
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    rows = []
    for i, stamp in enumerate(times):
        try:
            when = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=now.tzinfo)
        if now - timedelta(minutes=59) <= when <= now + timedelta(hours=hours):
            rows.append({
                "time": when,
                "rain_probability": _at(hourly.get("precipitation_probability"), i),
                "precipitation": _at(hourly.get("precipitation"), i),
                "gusts_kmh": _at(hourly.get("wind_gusts_10m"), i),
                "code": _at(hourly.get("weather_code"), i),
            })
    return rows


def _at(values, index):
    if isinstance(values, list) and index < len(values):
        return values[index]
    return None


def summarize_point(name: str, payload: dict, now: datetime) -> dict:
    current = payload.get("current") or {}
    window = _hourly_window(payload, now)
    rain_from = None
    max_probability = None
    max_gusts = None
    for row in window:
        prob = row["rain_probability"]
        if prob is not None:
            max_probability = max(max_probability or 0, prob)
        if row["gusts_kmh"] is not None:
            max_gusts = max(max_gusts or 0, row["gusts_kmh"])
        wet = (prob is not None and prob >= 50) or \
            (row["precipitation"] is not None and row["precipitation"] >= 0.2)
        if wet and rain_from is None and row["time"] >= now - timedelta(minutes=30):
            rain_from = row["time"]
    return {
        "name": name,
        "temperature": current.get("temperature_2m"),
        "feels_like": current.get("apparent_temperature"),
        "label": weather_label(current.get("weather_code")),
        "code": current.get("weather_code"),
        "rain_probability_2h": max_probability,
        "rain_from": rain_from.strftime("%H:%M") if rain_from else None,
        "gusts_kmh": max_gusts,
    }


def route_message(departure: dict, arrival: dict, travel: dict,
                  now: datetime) -> list[str]:
    """Righe fattuali per il popup, senza frasi motivazionali."""
    lines = []
    for point in (departure, arrival):
        temp = point.get("temperature")
        temp_text = f"{round(temp)}°" if temp is not None else "—°"
        lines.append(f"{point['name']}: {temp_text}, {point['label'].lower()}")
    rain_times = [p["rain_from"] for p in (departure, arrival) if p.get("rain_from")]
    max_prob = max([p.get("rain_probability_2h") or 0
                    for p in (departure, arrival)], default=0)
    if rain_times:
        lines.append(f"Pioggia probabile dalle {min(rain_times)} "
                     f"(probabilità fino al {round(max_prob)}% nelle prossime 2 ore)")
    elif max_prob >= 30:
        lines.append(f"Possibile pioggia nelle prossime 2 ore "
                     f"(probabilità fino al {round(max_prob)}%)")
    else:
        lines.append("Asciutto nelle prossime 2 ore")
    gusts = max([p.get("gusts_kmh") or 0 for p in (departure, arrival)], default=0)
    if gusts >= 40:
        lines.append(f"Raffiche di vento fino a {round(gusts)} km/h")
    temps = [p["temperature"] for p in (departure, arrival)
             if p.get("temperature") is not None]
    if temps and min(temps) <= 2:
        lines.append("Temperature vicine allo zero: possibile brina")
    if any(p.get("code") in (45, 48) for p in (departure, arrival)):
        lines.append("Nebbia segnalata sul percorso")
    if travel.get("available"):
        eta = now + timedelta(minutes=travel["minutes"])
        lines.append(
            f"Strada ora: {travel['minutes']} min col traffico "
            f"({travel['distance_km']} km). "
            f"Partendo ora, arrivo verso le {eta.strftime('%H:%M')}")
    elif travel.get("configured") and travel.get("error_message"):
        # Errore dichiarato in chiaro, mai codici o messaggi strani.
        lines.append("Tempo di percorrenza non disponibile: "
                     + travel["error_message"] + ".")
    return lines


class LeaveService:
    """Meteo del tragitto + percorso, con cache e fallback dichiarati."""

    def __init__(self, config: dict, opener=None):
        self.config = config
        self.opener = opener or urllib.request.urlopen
        self._weather_cache: dict | None = None
        self._weather_at = 0.0
        self._travel_cache: dict | None = None
        self._travel_at = 0.0

    def _get_json(self, url: str) -> dict:
        request = urllib.request.Request(
            url, headers={"User-Agent": "dashboard-rpi/0.1 (personal dashboard)"})
        with self.opener(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))

    def _point_payload(self, point: dict) -> dict:
        params = {
            "latitude": point["latitude"],
            "longitude": point["longitude"],
            "current": "temperature_2m,apparent_temperature,weather_code",
            "hourly": "precipitation_probability,precipitation,"
                      "wind_gusts_10m,weather_code",
            "timezone": self.config["timezone"],
            "forecast_days": 2,
        }
        return self._get_json(
            "https://api.open-meteo.com/v1/forecast?"
            + urllib.parse.urlencode(params))

    def travel(self) -> dict:
        """Tempo effettivo col traffico (TomTom).

        Senza chiave: non configurato, il popup non mostra tempi.
        Con chiave ma errore di comunicazione: il popup dichiara in
        chiaro perche' il tempo non e' disponibile.
        """
        if self._travel_cache:
            ttl = 10 * 60 if self._travel_cache.get("available") else 2 * 60
            if time.monotonic() - self._travel_at < ttl:
                return self._travel_cache
        leave = self.config["leave_reminder"]
        api_key = (leave.get("tomtom_api_key") or "").strip()
        if not api_key:
            result = {"available": False, "configured": False,
                      "source": "nessuna chiave per il traffico in tempo reale"}
            self._travel_cache = result
            self._travel_at = time.monotonic()
            return result
        start, end = leave["from"], leave["to"]
        locations = (f"{start['latitude']},{start['longitude']}:"
                     f"{end['latitude']},{end['longitude']}")
        params = {"key": api_key, "traffic": "true", "travelMode": "car"}
        url = ("https://api.tomtom.com/routing/1/calculateRoute/"
               + locations + "/json?" + urllib.parse.urlencode(params))
        try:
            payload = self._get_json(url)
            summary = payload["routes"][0]["summary"]
            result = {
                "available": True,
                "configured": True,
                "minutes": round(summary["travelTimeInSeconds"] / 60),
                "distance_km": round(summary["lengthInMeters"] / 1000, 1),
                "source": "TomTom, traffico in tempo reale",
            }
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                message = ("la chiave TomTom non e' valida o non ha il "
                           "permesso per il traffico")
            elif exc.code == 429:
                message = "limite giornaliero gratuito TomTom raggiunto"
            elif exc.code >= 500:
                message = "il servizio TomTom e' momentaneamente non disponibile"
            else:
                message = f"TomTom ha risposto con un errore (codice {exc.code})"
            result = {"available": False, "configured": True,
                      "error_message": message}
        except (urllib.error.URLError, TimeoutError, OSError):
            result = {"available": False, "configured": True,
                      "error_message": "connessione a TomTom non riuscita "
                                       "(rete assente o servizio irraggiungibile)"}
        except (ValueError, KeyError, IndexError, TypeError):
            result = {"available": False, "configured": True,
                      "error_message": "risposta di TomTom non valida"}
        self._travel_cache = result
        self._travel_at = time.monotonic()
        return result

    def summary(self, now: datetime | None = None) -> dict:
        tz = ZoneInfo(self.config["timezone"])
        now = now or datetime.now(tz)
        if self._weather_cache and time.monotonic() - self._weather_at < 15 * 60:
            return self._weather_cache
        leave = self.config["leave_reminder"]
        try:
            # Partenza, arrivo e traffico in parallelo: in sequenza
            # tre timeout da 8s superavano l'attesa frontend di
            # /api/state proprio nella fascia del popup uscita.
            with ThreadPoolExecutor(max_workers=3) as pool:
                departure_future = pool.submit(
                    lambda: summarize_point(
                        leave["from"]["name"],
                        self._point_payload(leave["from"]), now))
                arrival_future = pool.submit(
                    lambda: summarize_point(
                        leave["to"]["name"],
                        self._point_payload(leave["to"]), now))
                travel_future = pool.submit(self.travel)
                departure = departure_future.result()
                arrival = arrival_future.result()
                travel = travel_future.result()
            result = {
                "available": True,
                "departure": departure,
                "arrival": arrival,
                "travel": travel,
                "lines": route_message(departure, arrival, travel, now),
                "updated_at": now.isoformat(),
            }
        except Exception as exc:
            result = {
                "available": False,
                "lines": ["Meteo del tragitto non disponibile ora."],
                "error": type(exc).__name__,
                "updated_at": now.isoformat(),
            }
        self._weather_cache = result
        self._weather_at = time.monotonic()
        return result


def tomorrow_line(events: list, weather: dict, now: datetime,
                  calendar_connected: bool) -> str:
    """Una riga fattuale su domani per il popup serale.

    Primo impegno (se il calendario e' collegato) e meteo del mattino.
    Senza calendario collegato lo dichiara: non finge una giornata libera.
    """
    tomorrow = (now + timedelta(days=1)).date()
    parts = []
    if calendar_connected:
        todays = []
        for event in events or []:
            start = str(event.get("start") or "")
            if start[:10] != tomorrow.isoformat():
                continue
            if event.get("calendar_id") == "festivita-italiane":
                parts.append(str(event.get("title") or "Festività"))
                continue
            todays.append(event)
        timed = [e for e in todays if not e.get("all_day")]
        timed.sort(key=lambda e: str(e.get("start") or ""))
        if timed:
            first = timed[0]
            stamp = str(first.get("start") or "")
            hour = stamp[11:16] if len(stamp) >= 16 else ""
            title = str(first.get("title") or "Impegno")
            parts.append(f"primo impegno {hour} {title}".strip())
        elif todays:
            parts.append(str(todays[0].get("title") or "Impegno tutto il giorno"))
        elif not parts:
            parts.append("nessun impegno in calendario")
    else:
        parts.append("calendario non collegato")
    temp = (weather or {}).get("tomorrow_morning_temp")
    label = (weather or {}).get("tomorrow_label")
    if temp is not None and label:
        parts.append(f"mattino {round(temp)}°, {str(label).lower()}")
    elif label:
        parts.append(f"mattino {str(label).lower()}")
    return "Domani: " + " · ".join(parts) + "."
