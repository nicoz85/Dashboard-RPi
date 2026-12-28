#!/usr/bin/env python3
"""Backend locale della dashboard: solo libreria standard Python.

Uso:
    python3 app/server.py [--config config.json] [--port 8765]

Ascolta di default su 127.0.0.1: la dashboard è visibile solo dal Pi stesso.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.calendar_data import group_events_by_day
from app.connectivity import ConnectivityService
from app.config import (PROJECT_ROOT, apply_settings, editable_settings,
                        load_config, public_config, sanitized_backup, save_local_config)
from app.display import DisplayControl
from app.holidays import italian_holidays
from app.leave import LeaveService, is_leave_day, tomorrow_line
from app.google_integration import GoogleNotConfigured, fetch_google_events, google_status
from app.tasks import TaskStore
from app.update_runner import is_running as update_is_running
from app.update_runner import launch_update, read_status as read_update_status
from app.lake_air import LakeAirService
from app.weather import WeatherService

STATIC_DIR = PROJECT_ROOT / "static"


def _normalize_place(text: str) -> str:
    import unicodedata
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(plain.casefold().split())


def rank_places(results: list, query: str) -> list[dict]:
    """Ordina i candidati geocoding: nome esatto, Italia, popolazione."""
    wanted = _normalize_place(query)
    candidates = []
    for item in results or []:
        if not isinstance(item, dict):
            continue
        try:
            latitude = float(item["latitude"])
            longitude = float(item["longitude"])
        except (KeyError, TypeError, ValueError):
            continue
        name = str(item.get("name") or query)
        admin1 = str(item.get("admin1") or "")
        country = str(item.get("country") or "")
        country_code = str(item.get("country_code") or "")
        if country_code == "IT" and admin1:
            label = f"{name} ({admin1})"
        elif country:
            label = f"{name} ({country})"
        elif admin1:
            label = f"{name} ({admin1})"
        else:
            label = name
        candidates.append({
            "name": label,
            "latitude": latitude,
            "longitude": longitude,
            "_exact": _normalize_place(name) == wanted,
            "_italy": country_code == "IT",
            "_population": item.get("population") or 0,
        })
    candidates.sort(key=lambda c: (not c["_exact"], not c["_italy"],
                                   -c["_population"]))
    for candidate in candidates:
        for key in ("_exact", "_italy", "_population"):
            candidate.pop(key, None)
    return candidates[:6]


class Dashboard:
    def __init__(self, config: dict, data_dir: Path | None = None):
        self.config = config
        data_dir = data_dir or Path(os.environ.get("DASHBOARD_DATA_DIR", PROJECT_ROOT / "data"))
        self.tasks = TaskStore(data_dir / "tasks.json")
        self.weather = WeatherService(config)
        self.connectivity = ConnectivityService()
        self.lake_air = LakeAirService(config)
        self.leave = LeaveService(config)
        self.data_dir = data_dir
        self.display = DisplayControl(data_dir)

    def calendar(self) -> dict:
        message = None
        if self.config.get("google", {}).get("enabled"):
            try:
                source, events = "google", fetch_google_events(self.config)
            except GoogleNotConfigured as exc:
                source, events, message = "google-not-connected", [], str(exc)
        else:
            # Niente dati demo: se Google non e' collegato, il calendario
            # resta vuoto e lo dichiara, cosi' una perdita di connessione
            # si vede subito invece di essere mascherata.
            source, events = "none", []
            message = "Google non collegato"
        # Festività italiane calcolate in locale, come calendario a sé:
        # compaiono anche senza Google e il filtro può nasconderle.
        # Se l'account Google ha già il suo calendario festività, si
        # disattivano con display.show_italian_holidays: false.
        if self.config.get("display", {}).get("show_italian_holidays", True):
            today = datetime.now(ZoneInfo(self.config["timezone"])).date()
            # Finestra di tre mesi: abbastanza per vedere la prossima
            # festività senza riempire l'agenda di un anno intero.
            events = events + italian_holidays(
                today, today + timedelta(days=90),
                self.config.get("display", {}).get("local_holidays"))
        payload = self._calendar_payload(source, events)
        if message:
            payload["message"] = message
        return payload

    def _calendar_payload(self, source: str, events: list[dict]) -> dict:
        # Elenco dei calendari presenti, per il filtro "Tutti / solo questo"
        # nella pagina Calendario. L'ID resta stabile anche se due calendari
        # hanno lo stesso nome.
        calendars, seen = [], set()
        for event in events:
            cal_id = event.get("calendar_id") or event.get("calendar") or ""
            if cal_id and cal_id not in seen:
                seen.add(cal_id)
                calendars.append({"id": cal_id,
                                  "name": event.get("calendar") or cal_id})
        calendars.sort(key=lambda c: c["name"].lower())
        events = sorted(events, key=lambda e: (str(e.get("start", "")),
                                               e.get("title", "")))
        return {"source": source, "events": events, "calendars": calendars,
                "days": group_events_by_day(events, self.config["timezone"])}

    def leave_payload(self, force: bool = False) -> dict:
        tz = ZoneInfo(self.config["timezone"])
        now = datetime.now(tz)
        leave = self.config.get("leave_reminder", {})
        active = is_leave_day(now.date(), self.config)
        payload = {"active_today": active, "summary": None}
        # Il meteo del tragitto si scarica solo nella fascia serale
        # utile (o su richiesta esplicita, per la prova del popup).
        try:
            hour, minute = [int(x) for x in str(leave.get("time", "19:00")).split(":")]
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            in_window = target - timedelta(minutes=75) <= now <= target + timedelta(minutes=90)
        except (TypeError, ValueError):
            in_window = False
        if leave.get("enabled", True) and (force or (active and in_window)):
            summary = dict(self.leave.summary(now))
            calendar = self.calendar()
            line = tomorrow_line(
                calendar.get("events") or [], self.weather.get(), now,
                calendar.get("source") == "google")
            summary["lines"] = list(summary.get("lines") or []) + [line]
            summary["tomorrow"] = line
            payload["summary"] = summary
        return payload

    def geocode_candidates(self, name: str) -> list[dict]:
        """Nome di luogo -> candidati ordinati, via Open-Meteo.

        Con un solo risultato "Como" diventava "Comore": si chiedono
        piu' candidati e si ordinano con nome esatto e Italia prima,
        poi per popolazione. La scelta finale la fa l'utente dal touch.
        """
        import urllib.parse
        import urllib.request
        url = ("https://geocoding-api.open-meteo.com/v1/search?"
               + urllib.parse.urlencode(
                   {"name": name, "count": 10, "language": "it",
                    "format": "json"}))
        try:
            with urllib.request.urlopen(url, timeout=8) as response:
                results = json.load(response).get("results") or []
        except (OSError, ValueError):
            return []
        return rank_places(results, name)

    def geocode(self, name: str) -> dict | None:
        candidates = self.geocode_candidates(name)
        return candidates[0] if candidates else None

    def places(self) -> dict:
        leave = self.config.get("leave_reminder", {})
        return {
            "from": (leave.get("from") or {}).get("name", ""),
            "to": (leave.get("to") or {}).get("name", ""),
            "weather": self.config.get("location_name", ""),
        }

    def version(self) -> str:
        """Versione installata: commit Git corto e data, es. '0494ff1 · 2026-12-25'."""
        try:
            out = subprocess.run(
                ["git", "-C", str(PROJECT_ROOT), "log", "-1",
                 "--format=%h · %cs"],
                capture_output=True, text=True, timeout=5)
            text = out.stdout.strip()
            return text if out.returncode == 0 and text else "versione sconosciuta"
        except (OSError, subprocess.TimeoutExpired):
            return "versione sconosciuta"

    def update_status(self, force: bool = False) -> dict:
        """Controllo aggiornamenti discreto: confronto con GitHub.

        Cache di un giorno su file locale: niente richieste continue.
        Solo informazione in Config, mai popup o avvisi in home.
        """
        import time as _time
        cache_path = self.data_dir / "update-check.json"
        if not force:
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                if _time.time() - float(cached.get("checked_at", 0)) < 24 * 3600:
                    return cached["result"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        def git(*args):
            out = subprocess.run(["git", "-C", str(PROJECT_ROOT), *args],
                                 capture_output=True, text=True, timeout=10)
            return out.stdout.strip() if out.returncode == 0 else ""
        local = git("rev-parse", "HEAD")
        remote_line = git("ls-remote", "origin", "main")
        remote = remote_line.split()[0] if remote_line else ""
        if not local or not remote:
            result = {"available": None, "ok": False,
                      "message": "Controllo aggiornamenti non riuscito: "
                                 "GitHub non raggiungibile o copia locale "
                                 "senza Git. Riprova più tardi."}
        elif local == remote:
            result = {"available": False, "ok": True,
                      "message": f"Dashboard aggiornata (versione {local[:7]})."}
        else:
            result = {"available": True, "ok": True,
                      "message": "Aggiornamento disponibile su GitHub. "
                                 "Quando vuoi, tocca il pulsante di "
                                 "aggiornamento qui sotto: vedrai le fasi "
                                 "e l'esito senza uscire dalla dashboard."}
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(
                {"checked_at": _time.time(), "result": result},
                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return result

    def update_run_status(self) -> dict:
        """Fase/esito dell'ultimo aggiornamento + ultime righe di registro."""
        return read_update_status(self.data_dir)

    def start_update(self) -> dict:
        """Avvia l'aggiornamento fuori dal servizio, con stato visibile."""
        if update_is_running(self.data_dir):
            current = self.update_run_status()
            return {"ok": True, "running": True,
                    "message": "Aggiornamento gia' in corso: "
                               + current.get("message", ""),
                    "status": current}
        check = self.update_status(force=True)
        if not check.get("available"):
            return {"ok": False, "running": False,
                    "message": check.get("message", "Nessun aggiornamento."),
                    "status": self.update_run_status()}
        port = int(self.config.get("server", {}).get("port", 8765))
        try:
            launched = launch_update(PROJECT_ROOT, self.data_dir, port)
        except OSError as exc:
            from app.update_runner import write_status
            message = ("Aggiornamento non avviato: non riesco a far "
                       "partire lo script sul Raspberry. Esci al desktop "
                       "e tocca «Aggiorna Dashboard», poi "
                       "riapri la dashboard e controlla qui la versione.")
            write_status(self.data_dir, "error", message, ok=False,
                         error=f"{message} ({exc})")
            return {"ok": False, "running": False, "message": message,
                    "status": self.update_run_status()}
        return {"ok": True, "running": True, "mode": launched["mode"],
                "message": "Aggiornamento avviato: segui le fasi qui "
                           "sotto, non chiudere la dashboard.",
                "status": self.update_run_status()}

    def backup(self, restore: bool) -> dict:
        """Backup locale senza segreti: file in home e copia in data/.

        Mai su GitHub: resta solo su questo Raspberry. La chiave TomTom
        e le coordinate precise non sono incluse e vanno reinserite.
        """
        import os as _os
        name = "backup-dashboard-home.json" if "8767" in str(
            self.config.get("server", {}).get("port", "")) else "backup-dashboard.json"
        home_file = Path.home() / name
        data_file = self.data_dir / "backup-configurazione.json"
        if not restore:
            payload = sanitized_backup(self.config)
            self.data_dir.mkdir(parents=True, exist_ok=True)
            home_file.parent.mkdir(parents=True, exist_ok=True)
            for target in (data_file, home_file):
                target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
                try:
                    _os.chmod(target, 0o600)
                except OSError:
                    pass
            return {"ok": True, "message":
                    f"Configurazione salvata in {home_file} (solo su questo "
                    "Raspberry, senza chiavi né coordinate precise). "
                    "Non metterla su GitHub."}
        source = data_file if data_file.exists() else home_file
        if not source.exists():
            return {"ok": False, "message":
                    "Nessun backup trovato: prima tocca Salva configurazione."}
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            restored = payload.get("configurazione") if isinstance(payload, dict) else None
            if not isinstance(restored, dict):
                raise ValueError
        except (OSError, ValueError, json.JSONDecodeError):
            return {"ok": False, "message": "Backup non leggibile: non ho cambiato niente."}
        from app.config import deep_merge
        merged = deep_merge(self.config, restored)
        self.config.clear(); self.config.update(merged)
        save_local_config(self.config)
        return {"ok": True, "message":
                "Configurazione ripristinata dal backup. Chiave TomTom e "
                "coordinate precise, se servono, vanno reinserite."}


    def state(self) -> dict:
        tz = ZoneInfo(self.config["timezone"])
        # Sezioni in parallelo e isolate: una fonte lenta o rotta non
        # deve far sembrare morta tutta la dashboard. In sequenza i
        # timeout meteo/aria/lago/uscita superavano l'attesa frontend
        # (20s) e accendevano il banner con backend vivo.
        sections = {
            "weather": (self.weather.get,
                        {"available": False, "stale": True}),
            "air": (self.lake_air.air,
                    {"available": False, "stale": True}),
            "lake": (self.lake_air.lake,
                     {"available": False, "stale": True}),
            "calendar": (self.calendar,
                         {"source": "none", "events": [],
                          "calendars": [], "days": []}),
            "tasks": (self.tasks.list, []),
            "leave": (self.leave_payload,
                      {"active_today": False, "summary": None}),
            "google": (lambda: google_status(self.config), {}),
        }
        def load(item):
            _name, (fn, fallback) = item
            try:
                return fn()
            except Exception:
                return fallback
        with ThreadPoolExecutor(max_workers=len(sections)) as pool:
            values = list(pool.map(load, sections.items()))
        return {"now": datetime.now(tz).isoformat(),
                "config": public_config(self.config),
                **dict(zip(sections, values))}


def make_handler(dashboard: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        server_version = "DashboardRPI/0.1"

        def log_message(self, fmt, *args):  # log essenziali, niente rumore
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        # --- risposte helper -------------------------------------------------
        def send_json(self, payload, status=200):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 65536:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        # --- GET -------------------------------------------------------------
        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/health":
                return self.send_json({"ok": True})
            if path == "/api/update/status":
                return self.send_json(dashboard.update_run_status())
            if path == "/api/online":
                return self.send_json(dashboard.connectivity.online())
            if path == "/api/settings":
                return self.send_json({"settings": editable_settings(dashboard.config),
                                       "version": dashboard.version(),
                                       "places": dashboard.places()})
            if path == "/api/state":
                return self.send_json(dashboard.state())
            if path == "/api/weather":
                return self.send_json(dashboard.weather.get())
            if path == "/api/calendar":
                return self.send_json(dashboard.calendar())
            if path == "/api/tasks":
                return self.send_json({"tasks": dashboard.tasks.list()})
            if path == "/api/leave":
                force = parse_qs(urlparse(self.path).query).get("force") == ["1"]
                return self.send_json(dashboard.leave_payload(force=force))
            if path in ("/", "/index.html"):
                return self.serve_file(STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                candidate = (STATIC_DIR / path.removeprefix("/static/")).resolve()
                if STATIC_DIR.resolve() in candidate.parents and candidate.is_file():
                    return self.serve_file(candidate)
            return self.send_json({"error": "Non trovato"}, 404)

        def serve_file(self, file_path: Path):
            body = file_path.read_bytes()
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        # --- scritture attività ---------------------------------------------
        def do_POST(self):
            path = urlparse(self.path).path
            try:
                if path == "/api/settings/place/search":
                    payload = self.read_json()
                    name = " ".join(str(payload.get("name", "")).split())[:80]
                    if not name:
                        return self.send_json({"error": "Scrivi un nome."}, 400)
                    candidates = dashboard.geocode_candidates(name)
                    if not candidates:
                        return self.send_json({"error":
                            f"Luogo '{name}' non trovato. Controlla il nome e riprova."}, 404)
                    return self.send_json({"candidates": candidates})
                if path == "/api/settings/place":
                    payload = self.read_json()
                    which = payload.get("which")
                    name = " ".join(str(payload.get("name", "")).split())[:80]
                    chosen = payload.get("place")
                    if which not in ("from", "to", "weather") or (not name and not chosen):
                        return self.send_json({"error": "Luogo non valido."}, 400)
                    if isinstance(chosen, dict):
                        try:
                            place = {
                                "name": " ".join(str(chosen["name"]).split())[:80],
                                "latitude": float(chosen["latitude"]),
                                "longitude": float(chosen["longitude"]),
                            }
                            if not place["name"] or not (-90 <= place["latitude"] <= 90
                                                         and -180 <= place["longitude"] <= 180):
                                raise ValueError
                        except (KeyError, TypeError, ValueError):
                            return self.send_json({"error": "Luogo non valido."}, 400)
                    else:
                        place = dashboard.geocode(name)
                    if place is None:
                        return self.send_json({"error":
                            f"Luogo '{name}' non trovato. Controlla il nome e riprova."}, 404)
                    if which == "weather":
                        dashboard.config["location_name"] = place["name"]
                        dashboard.config["latitude"] = place["latitude"]
                        dashboard.config["longitude"] = place["longitude"]
                        dashboard.weather._cache = None
                    else:
                        dashboard.config["leave_reminder"][which] = place
                        dashboard.leave._travel_cache = None
                        dashboard.leave._weather_cache = None
                    save_local_config(dashboard.config)
                    return self.send_json({"place": place})
                if path == "/api/check/tomtom":
                    dashboard.leave._travel_cache = None  # prova vera, non cache
                    travel = dashboard.leave.travel()
                    if travel.get("available"):
                        message = (f"TomTom funziona: {travel['minutes']} minuti, "
                                   f"{travel['distance_km']} km col traffico di adesso.")
                        return self.send_json({"ok": True, "message": message})
                    if not travel.get("configured"):
                        return self.send_json({"ok": False, "message":
                            "Nessuna chiave TomTom configurata su questo dispositivo."})
                    return self.send_json({"ok": False, "message":
                        "TomTom non risponde: " + travel.get("error_message", "errore sconosciuto") + "."})
                if path == "/api/check/update":
                    return self.send_json(dashboard.update_status(force=True))
                if path == "/api/check/weather":
                    weather = dashboard.weather.get(force=True)
                    place = dashboard.config.get("location_name", "")
                    if weather.get("available") and not weather.get("stale"):
                        temp = weather.get("temperature")
                        temp_text = f"{round(temp)}°" if temp is not None else "—°"
                        return self.send_json({"ok": True, "message":
                            f"Meteo funziona: {place} {temp_text}, "
                            f"{str(weather.get('label', '')).lower()} "
                            f"(dati Open-Meteo appena scaricati)."})
                    if weather.get("available"):
                        return self.send_json({"ok": False, "message":
                            "Meteo non aggiornato: Open-Meteo non "
                            "raggiungibile, mostro l'ultimo dato salvato."})
                    return self.send_json({"ok": False, "message":
                        "Meteo non disponibile: Open-Meteo non "
                        "raggiungibile (rete assente o servizio giù)."})
                if path == "/api/update/run":
                    # Lo script gira fuori da questo servizio
                    # (systemd-run --user o processo distaccato): il
                    # riavvio di dashboard-rpi non puo' ucciderlo.
                    # Fasi ed esito: GET /api/update/status.
                    return self.send_json(dashboard.start_update())
                if path == "/api/check/air":
                    air = dashboard.lake_air.air(force=True)
                    if air.get("available") and not air.get("stale"):
                        return self.send_json({"ok": True, "message":
                            f"Aria funziona: indice {air.get('aqi')} "
                            f"({str(air.get('aqi_label','')).lower()}) "
                            f"(Open-Meteo CAMS)."})
                    return self.send_json({"ok": False, "message":
                        "Qualità aria non aggiornata: fonte Open-Meteo "
                        "non raggiungibile ora."})
                if path == "/api/check/lake":
                    lake = dashboard.lake_air.lake(force=True)
                    if lake.get("available") and not lake.get("stale"):
                        return self.send_json({"ok": True, "message":
                            f"Livello lago funziona: {round(lake.get('level_cm'))} cm "
                            f"a {lake.get('station')} (ARPA Lombardia)."})
                    return self.send_json({"ok": False, "message":
                        "Livello lago non aggiornato: fonte ARPA non "
                        "raggiungibile ora."})
                if path == "/api/check/google":
                    status = google_status(dashboard.config)
                    if status["connected"]:
                        return self.send_json({"ok": True, "message":
                            "Google collegato: credenziali e token presenti sul dispositivo."})
                    return self.send_json({"ok": False, "message": status["message"]})

                if path in ("/api/backup/save", "/api/backup/restore"):
                    return self.send_json(dashboard.backup(path.endswith("restore")))
                if path == "/api/settings":
                    updates = self.read_json()
                    settings = apply_settings(dashboard.config, updates)
                    save_local_config(dashboard.config)
                    if "display.brightness_percent" in updates:
                        dashboard.display.set_brightness(
                            int(dashboard.config["display"]["brightness_percent"]))
                    return self.send_json({"settings": settings})
                if path == "/api/kiosk/exit":
                    # Solo locale (backend su 127.0.0.1): chiude Chromium kiosk
                    # per tornare al desktop senza tastiera, dal touch.
                    def close_browser():
                        for name in ("chromium", "chromium-browser", "chrome"):
                            subprocess.run(["pkill", "-x", name], check=False)
                    threading.Timer(0.5, close_browser).start()
                    return self.send_json({"ok": True})
                if path == "/api/display":
                    action = self.read_json().get("action")
                    sleep_cfg = dashboard.config.get("display_sleep", {})
                    if action == "sleep":
                        return self.send_json(dashboard.display.sleep(
                            int(sleep_cfg.get("brightness_percent", 5))))
                    if action == "wake":
                        return self.send_json(dashboard.display.wake(
                            int(dashboard.config.get("display", {})
                                .get("brightness_percent", 100))))
                    return self.send_json({"error": "Azione non valida"}, 400)
                if path == "/api/tasks":
                    task = dashboard.tasks.add(self.read_json().get("title", ""))
                    return self.send_json({"task": task}, 201)
                if path == "/api/tasks/clear-completed":
                    removed = dashboard.tasks.clear_completed()
                    return self.send_json({"removed": removed})
                match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)/toggle", path)
                if match:
                    current = next(t for t in dashboard.tasks.list() if t["id"] == match.group(1))
                    task = dashboard.tasks.update(match.group(1), done=not current["done"])
                    return self.send_json({"task": task})
            except StopIteration:
                return self.send_json({"error": "Attività non trovata"}, 404)
            except (ValueError, json.JSONDecodeError) as exc:
                return self.send_json({"error": str(exc)}, 400)
            return self.send_json({"error": "Non trovato"}, 404)

        def do_PATCH(self):
            match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)", urlparse(self.path).path)
            if not match:
                return self.send_json({"error": "Non trovato"}, 404)
            try:
                payload = self.read_json()
                task = dashboard.tasks.update(
                    match.group(1), done=payload.get("done"), title=payload.get("title"))
                return self.send_json({"task": task})
            except KeyError:
                return self.send_json({"error": "Attività non trovata"}, 404)
            except (ValueError, json.JSONDecodeError) as exc:
                return self.send_json({"error": str(exc)}, 400)

        def do_DELETE(self):
            match = re.fullmatch(r"/api/tasks/([A-Za-z0-9_-]+)", urlparse(self.path).path)
            if not match:
                return self.send_json({"error": "Non trovato"}, 404)
            try:
                dashboard.tasks.delete(match.group(1))
                return self.send_json({"ok": True})
            except KeyError:
                return self.send_json({"error": "Attività non trovata"}, 404)

    return Handler


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dashboard RPI — backend locale")
    parser.add_argument("--config", help="Percorso di config.json")
    parser.add_argument("--host", help="Indirizzo di ascolto (default dalla config)")
    parser.add_argument("--port", type=int, help="Porta (default dalla config)")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    host = args.host or config["server"]["host"]
    port = args.port or int(config["server"]["port"])
    server = ThreadingHTTPServer((host, port), make_handler(Dashboard(config)))
    print(f"Dashboard RPI in ascolto su http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nChiusura.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
