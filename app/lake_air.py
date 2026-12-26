"""Livello del lago e qualità dell'aria da fonti ufficiali gratuite.

Stesso approccio di Dashboard-Home: lago da open data ARPA Lombardia /
Regione Lombardia (sensore 8386 Valmadrera Malgrate), aria da
Open-Meteo CAMS. Cache in memoria, ultimo dato salvato dichiarato,
mai dati inventati. Nessuna chiave richiesta.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

def _fetch_json(url, timeout=15, opener=None):
    request = urllib.request.Request(
        url, headers={"User-Agent": "Dashboard-RPi/1.0 (uso domestico)"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class LakeAirService:
    """Cache in memoria con fallback dichiarato sugli ultimi dati."""

    def __init__(self, config, opener=None):
        self.config = config
        self.opener = opener
        self._cache = {}

    def _cached(self, key, ttl, loader, force=False):
        now = time.monotonic()
        hit = self._cache.get(key)
        if not force and hit and now - hit[0] < ttl:
            return hit[1]
        try:
            data = loader()
            data["available"] = True
            data["stale"] = False
            data["fetched_at"] = datetime.now(timezone.utc).isoformat()
            self._cache[key] = (now, data)
            return data
        except Exception:
            if hit:
                stale = dict(hit[1])
                stale["stale"] = True
                return stale
            return {"available": False, "stale": True}

    def air(self, force=False):
        def load():
            query = urllib.parse.urlencode({
                "latitude": self.config["latitude"],
                "longitude": self.config["longitude"],
                "timezone": self.config["timezone"],
                "current": ("european_aqi,pm2_5,pm10,ozone,nitrogen_dioxide,"
                            "uv_index,birch_pollen,grass_pollen,olive_pollen,"
                            "ragweed_pollen,alder_pollen,mugwort_pollen"),
            })
            raw = _fetch_json(
                "https://air-quality-api.open-meteo.com/v1/air-quality?" + query,
                opener=self.opener)
            current = raw.get("current") or {}
            aqi = current.get("european_aqi")
            label = ("—" if aqi is None else
                     "Buona" if aqi <= 20 else "Discreta" if aqi <= 40 else
                     "Moderata" if aqi <= 60 else "Scarsa" if aqi <= 80 else
                     "Molto scarsa" if aqi <= 100 else "Pessima")
            pollen = {}
            for key, name in (("birch_pollen", "Betulla"),
                              ("grass_pollen", "Graminacee"),
                              ("olive_pollen", "Olivo"),
                              ("ragweed_pollen", "Ambrosia"),
                              ("alder_pollen", "Ontano"),
                              ("mugwort_pollen", "Artemisia")):
                if current.get(key) is not None:
                    pollen[name] = round(current[key], 1)
            return {"aqi": aqi, "aqi_label": label,
                    "pm2_5": current.get("pm2_5"), "pm10": current.get("pm10"),
                    "ozone": current.get("ozone"),
                    "no2": current.get("nitrogen_dioxide"),
                    "uv": current.get("uv_index"), "pollen": pollen,
                    "observed_at": current.get("time")}
        return self._cached("air", 3600, load, force)

    def lake(self, force=False):
        def load():
            # Open data ufficiale Regione Lombardia / ARPA, sensore
            # 8386 Valmadrera Malgrate, livello idrometrico in cm.
            query = urllib.parse.urlencode({
                "$limit": 200, "idsensore": "8386", "idoperatore": "1",
                "$order": "data DESC"})
            rows = _fetch_json(
                "https://www.dati.lombardia.it/resource/647i-nhxk.json?" + query,
                timeout=25, opener=self.opener)
            rows = [r for r in rows
                    if r.get("stato") == "VA" and float(r["valore"]) > -100]
            if not rows:
                raise ValueError("nessun dato valido")
            value = float(rows[0]["valore"])
            trend = None
            if len(rows) > 100:
                trend = round(value - float(rows[min(144, len(rows) - 1)]["valore"]), 1)
            return {"level_cm": value, "station": "Valmadrera Malgrate",
                    "reading_time_utc": rows[0]["data"], "trend_24h_cm": trend}
        return self._cached("lake", 1800, load, force)

