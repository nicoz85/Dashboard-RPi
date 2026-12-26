from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

# Codici meteo WMO usati da Open-Meteo, tradotti in etichette brevi.
WEATHER_LABELS = {
    0: "Sereno",
    1: "Quasi sereno",
    2: "Parzialmente nuvoloso",
    3: "Nuvoloso",
    45: "Nebbia",
    48: "Nebbia con brina",
    51: "Pioviggine leggera",
    53: "Pioviggine",
    55: "Pioviggine intensa",
    56: "Pioviggine gelata",
    57: "Pioviggine gelata",
    61: "Pioggia leggera",
    63: "Pioggia",
    65: "Pioggia intensa",
    66: "Pioggia gelata",
    67: "Pioggia gelata",
    71: "Neve leggera",
    73: "Neve",
    75: "Neve intensa",
    77: "Granuli di neve",
    80: "Rovesci leggeri",
    81: "Rovesci",
    82: "Rovesci intensi",
    85: "Rovesci di neve",
    86: "Rovesci di neve intensi",
    95: "Temporale",
    96: "Temporale con grandine",
    99: "Temporale con grandine",
}


def weather_label(code) -> str:
    try:
        return WEATHER_LABELS.get(int(code), "Meteo variabile")
    except (TypeError, ValueError):
        return "Meteo non disponibile"


def _at(values, index):
    return values[index] if isinstance(values, list) and len(values) > index else None


def parse_open_meteo(payload: dict, timezone: str = "Europe/Rome") -> dict:
    current = payload.get("current") or {}
    daily = payload.get("daily") or {}
    hourly = payload.get("hourly") or {}
    code = current.get("weather_code")
    # Domani mattina (08:00) per la riga "Domani" nel popup serale.
    tomorrow_morning_temp = None
    tomorrow_morning_code = None
    times = hourly.get("time") or []
    if times:
        tomorrow = str(times[0])[:10]
        # primo giorno diverso dal primo = domani; cerca le 08:00
        days = []
        for stamp in times:
            day = str(stamp)[:10]
            if day not in days:
                days.append(day)
        if len(days) > 1:
            target = f"{days[1]}T08:00"
            if target in times:
                i = times.index(target)
                tomorrow_morning_temp = _at(hourly.get("temperature_2m"), i)
                tomorrow_morning_code = _at(hourly.get("weather_code"), i)
    return {
        "available": bool(current),
        "temperature": current.get("temperature_2m"),
        "feels_like": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "wind_kmh": current.get("wind_speed_10m"),
        "code": code,
        "label": weather_label(code),
        "today_min": _first(daily.get("temperature_2m_min")),
        "today_max": _first(daily.get("temperature_2m_max")),
        "tomorrow_min": _at(daily.get("temperature_2m_min"), 1),
        "tomorrow_max": _at(daily.get("temperature_2m_max"), 1),
        "tomorrow_label": weather_label(
            tomorrow_morning_code
            if tomorrow_morning_code is not None
            else _at(daily.get("weather_code"), 1)),
        "tomorrow_morning_temp": tomorrow_morning_temp,
        "sunrise": _time_part(_first(daily.get("sunrise"))),
        "sunset": _time_part(_first(daily.get("sunset"))),
        "observed_at": current.get("time"),
        "timezone": timezone,
        "stale": False,
    }


def _first(values):
    return values[0] if isinstance(values, list) and values else None


def _time_part(value):
    if isinstance(value, str) and "T" in value:
        return value.split("T", 1)[1][:5]
    return value


class WeatherService:
    """Open-Meteo senza chiave API, con cache in memoria e fallback stale."""

    def __init__(self, config: dict, opener=None):
        self.config = config
        self.opener = opener or urllib.request.urlopen
        self._cache: dict | None = None
        self._cached_at = 0.0

    def url(self) -> str:
        params = {
            "latitude": self.config["latitude"],
            "longitude": self.config["longitude"],
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,sunrise,sunset,weather_code",
            "hourly": "temperature_2m,weather_code",
            "timezone": self.config["timezone"],
            "forecast_days": 2,
        }
        return "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params)

    def get(self, force: bool = False) -> dict:
        ttl = max(5, int(self.config["refresh"]["weather_minutes"])) * 60
        now = time.monotonic()
        if not force and self._cache and now - self._cached_at < ttl:
            return self._cache
        try:
            request = urllib.request.Request(
                self.url(), headers={"User-Agent": "dashboard-rpi/0.1 (personal dashboard)"}
            )
            with self.opener(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            weather = parse_open_meteo(payload, self.config["timezone"])
            weather["fetched_at"] = datetime.now(ZoneInfo(self.config["timezone"])).isoformat()
            self._cache = weather
            self._cached_at = now
            return weather
        except Exception as exc:  # rete assente: la dashboard deve restare utile
            if self._cache:
                stale = dict(self._cache)
                stale["stale"] = True
                return stale
            return {
                "available": False,
                "label": "Meteo non disponibile",
                "stale": True,
                "error": type(exc).__name__,
            }
