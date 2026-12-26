"""Controllo connessione internet per l'indicatore Online/Offline.

Richiesta leggera a Open-Meteo (fonte gia' usata per il meteo),
con cache di 25 secondi: il frontend interroga ogni 30 secondi
senza martellare la rete. Nessuna chiave, nessun dato personale.
"""
from __future__ import annotations

import threading
import time
import urllib.request

CHECK_URL = "https://api.open-meteo.com/v1/forecast?latitude=45.81&longitude=9.09&current=temperature_2m"
CACHE_SECONDS = 25
TIMEOUT_SECONDS = 4


def _probe(url=CHECK_URL, timeout=TIMEOUT_SECONDS):
    req = urllib.request.Request(url, method="GET",
                                 headers={"User-Agent": "Dashboard/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read(1)
        return 200 <= resp.status < 500


class ConnectivityService:
    def __init__(self, probe=None, clock=time.monotonic):
        self._probe = probe or _probe
        self._clock = clock
        self._lock = threading.Lock()
        self._cached = None
        self._cached_at = 0.0

    def online(self):
        now = self._clock()
        with self._lock:
            if self._cached is not None and now - self._cached_at < CACHE_SECONDS:
                return {"online": self._cached}
        try:
            result = bool(self._probe())
        except Exception:
            result = False
        with self._lock:
            self._cached = result
            self._cached_at = self._clock()
        return {"online": result}
