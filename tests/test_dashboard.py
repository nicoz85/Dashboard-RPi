import copy
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.calendar_data import demo_events, group_events_by_day
from app.config import (DEFAULT_CONFIG, apply_settings, deep_merge,
                        load_config, public_config)
from app.google_integration import google_status, normalize_google_event, normalize_google_task
from app.display import DisplayControl
from app.holidays import easter_sunday, italian_holidays
from app.leave import (LeaveService, is_leave_day, route_message,
                       summarize_point, tomorrow_line)
from app.server import Dashboard, make_handler, rank_places
from app.tasks import TaskStore
from app.weather import parse_open_meteo, weather_label

OPEN_METEO_FIXTURE = {
    "current": {
        "time": "2026-12-24T19:30",
        "temperature_2m": 8.4,
        "apparent_temperature": 6.1,
        "relative_humidity_2m": 72,
        "weather_code": 61,
        "wind_speed_10m": 9.0,
    },
    "daily": {
        "temperature_2m_min": [3.2],
        "temperature_2m_max": [10.5],
        "sunrise": ["2026-12-24T08:03"],
        "sunset": ["2026-12-24T16:43"],
    },
}


class ConfigTests(unittest.TestCase):
    def test_deep_merge_keeps_defaults(self):
        merged = deep_merge(DEFAULT_CONFIG, {"location_name": "Lecco",
                                             "display": {"auto_home_seconds": 60}})
        self.assertEqual(merged["location_name"], "Lecco")
        self.assertEqual(merged["display"]["auto_home_seconds"], 60)
        self.assertTrue(merged["display"]["night_mode"]["enabled"])

    def test_theme_setting_choices(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.assertEqual(config["display"]["theme"], "auto")
        values = apply_settings(config, {"display.theme": "nero"})
        self.assertEqual(values["display.theme"], "nero")
        values = apply_settings(config, {"display.theme": "eink"})
        self.assertEqual(values["display.theme"], "eink")
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.theme": "rosso"})

    def test_place_ranking_exact_name_and_italy_first(self):
        results = [
            {"name": "Comore", "country": "Comore", "country_code": "KM",
             "latitude": -11.87, "longitude": 43.87, "population": 850000},
            {"name": "Como", "admin1": "Lombardia", "country": "Italia",
             "country_code": "IT", "latitude": 45.8081,
             "longitude": 9.0852, "population": 83000},
            {"name": "Como", "country": "Stati Uniti", "country_code": "US",
             "latitude": 34.0, "longitude": -83.0, "population": 100},
        ]
        ranked = rank_places(results, "Como")
        self.assertEqual(ranked[0]["name"], "Como (Lombardia)")
        self.assertEqual(ranked[0]["latitude"], 45.8081)
        self.assertEqual(ranked[-1]["name"], "Comore (Comore)")

    def test_general_brightness_setting_and_wake_level(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        values = apply_settings(config, {"display.brightness_percent": 40})
        self.assertEqual(values["display.brightness_percent"], 40)
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.brightness_percent": 5})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "backlight" / "panel"
            device.mkdir(parents=True)
            (device / "max_brightness").write_text("200")
            (device / "brightness").write_text("200")
            (device / "bl_power").write_text("0")
            control = DisplayControl(root / "data", root / "backlight")
            control.set_brightness(40)
            self.assertEqual((device / "brightness").read_text(), "80")
            control.sleep(5)
            self.assertEqual((device / "brightness").read_text(), "10")
            control.wake(40)
            self.assertEqual((device / "brightness").read_text(), "80")


    def test_auto_slide_settings(self):
        config = copy.deepcopy(DEFAULT_CONFIG)
        self.assertFalse(config["display"]["auto_slide_enabled"])
        self.assertEqual(config["display"]["auto_slide_seconds"], 15)
        values = apply_settings(config, {
            "display.auto_slide_enabled": True,
            "display.auto_slide_seconds": 30})
        self.assertTrue(values["display.auto_slide_enabled"])
        self.assertEqual(values["display.auto_slide_seconds"], 30)
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.auto_slide_seconds": 2})
        with self.assertRaises(ValueError):
            apply_settings(config, {"display.auto_slide_seconds": 300})

    def test_tomorrow_line_first_event_and_morning_weather(self):
        tz = ZoneInfo("Europe/Rome")
        now = datetime(2026, 12, 28, 19, 0, tzinfo=tz)  # lunedi sera
        events = [
            {"title": "Riunione team", "start": "2026-12-29T09:30:00+01:00",
             "all_day": False, "calendar_id": "lavoro"},
            {"title": "Dentista", "start": "2026-12-29T08:00:00+01:00",
             "all_day": False, "calendar_id": "personale"},
        ]
        weather = {"tomorrow_morning_temp": 4.6, "tomorrow_label": "Sereno"}
        line = tomorrow_line(events, weather, now, True)
        self.assertEqual(
            line, "Domani: primo impegno 08:00 Dentista · mattino 5°, sereno.")
        line = tomorrow_line([], weather, now, False)
        self.assertIn("calendario non collegato", line)
        line = tomorrow_line([], weather, now, True)
        self.assertIn("nessun impegno in calendario", line)

    def test_public_config_hides_credential_paths(self):
        public = public_config(load_config("/nonexistent/config.json"))
        self.assertNotIn("credentials_path", json.dumps(public))
        self.assertEqual(public["timezone"], "Europe/Rome")


class WeatherTests(unittest.TestCase):
    def test_parse_open_meteo_fixture(self):
        weather = parse_open_meteo(OPEN_METEO_FIXTURE)
        self.assertTrue(weather["available"])
        self.assertEqual(weather["label"], "Pioggia leggera")
        self.assertEqual(weather["today_max"], 10.5)
        self.assertEqual(weather["sunset"], "16:43")

    def test_unknown_code(self):
        self.assertEqual(weather_label(12345), "Meteo variabile")
        self.assertEqual(weather_label(None), "Meteo non disponibile")


class TaskTests(unittest.TestCase):
    def test_crud_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tasks.json"
            store = TaskStore(path)
            task = store.add("  Comprare   il pane ")
            self.assertEqual(task["title"], "Comprare il pane")
            store.update(task["id"], done=True)
            # Rilettura da disco: la persistenza deve sopravvivere al riavvio.
            reopened = TaskStore(path)
            self.assertTrue(reopened.list()[0]["done"])
            self.assertEqual(reopened.clear_completed(), 1)
            self.assertEqual(reopened.list(), [])

    def test_empty_title_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / "tasks.json")
            with self.assertRaises(ValueError):
                store.add("   ")


class CalendarTests(unittest.TestCase):
    def test_demo_events_grouped_by_day(self):
        now = datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("Europe/Rome"))
        groups = group_events_by_day(demo_events("Europe/Rome", now=now))
        self.assertEqual(groups[0]["date"], "2026-12-24")
        self.assertGreaterEqual(len(groups[0]["events"]), 3)
        self.assertTrue(any(e["all_day"] for g in groups for e in g["events"]))

    def test_google_normalization(self):
        timed = normalize_google_event(
            {"id": "1", "summary": "Riunione",
             "start": {"dateTime": "2027-01-10T10:00:00+01:00"},
             "end": {"dateTime": "2027-01-10T11:00:00+01:00"}}, "Lavoro")
        self.assertFalse(timed["all_day"])
        self.assertEqual(timed["calendar"], "Lavoro")
        self.assertEqual(timed["calendar_id"], "Lavoro")
        with_id = normalize_google_event(
            {"id": "3", "summary": "X",
             "start": {"dateTime": "2027-01-10T10:00:00+01:00"},
             "end": {"dateTime": "2027-01-10T11:00:00+01:00"}},
            "Lavoro", "lavoro@example.com")
        self.assertEqual(with_id["calendar_id"], "lavoro@example.com")
        all_day = normalize_google_event(
            {"id": "2", "summary": "Festa", "start": {"date": "2027-01-11"},
             "end": {"date": "2027-01-12"}})
        self.assertTrue(all_day["all_day"])
        task = normalize_google_task({"id": "t", "title": "X", "status": "completed"})
        self.assertTrue(task["done"])

    def test_italian_holidays(self):
        from datetime import date
        self.assertEqual(easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(easter_sunday(2027), date(2027, 3, 28))
        holidays = italian_holidays(date(2026, 12, 24), date(2027, 1, 31))
        titles = {h["title"]: h["start"] for h in holidays}
        self.assertEqual(titles["Natale"], "2026-12-25")
        self.assertEqual(titles["Santo Stefano"], "2026-12-26")
        self.assertEqual(titles["Capodanno"], "2027-01-01")
        self.assertEqual(titles["Epifania"], "2027-01-06")
        self.assertTrue(all(h["all_day"] and
                            h["calendar_id"] == "festivita-italiane"
                            for h in holidays))
        full_year = italian_holidays(date(2027, 1, 1), date(2027, 12, 31))
        self.assertEqual(len(full_year), 12)  # 10 fisse + Pasqua + Pasquetta
        local = [{"month": 8, "day": 31,
                  "name": "Sant'Abbondio (patrono di Como)"},
                 {"month": 13, "day": 40, "name": "Voce non valida"}]
        with_local = italian_holidays(date(2027, 8, 1), date(2027, 9, 30),
                                      local)
        self.assertEqual([(h["start"], h["title"]) for h in with_local],
                         [("2027-08-15", "Ferragosto"),
                          ("2027-08-31", "Sant'Abbondio (patrono di Como)")])
        # Il default di configurazione include i patroni di Como e Milano.
        defaults = {(h["month"], h["day"])
                    for h in DEFAULT_CONFIG["display"]["local_holidays"]}
        self.assertEqual(defaults, {(8, 31), (12, 7)})

    def test_google_not_connected_by_default(self):
        status = google_status(DEFAULT_CONFIG)
        self.assertFalse(status["connected"])


class LeaveReminderTests(unittest.TestCase):
    def test_active_only_on_workdays_not_holidays(self):
        from datetime import date
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.assertTrue(is_leave_day(date(2026, 12, 28), config))   # lunedi
        self.assertFalse(is_leave_day(date(2026, 12, 26), config))  # sabato
        self.assertFalse(is_leave_day(date(2027, 1, 1), config))    # Capodanno
        self.assertFalse(is_leave_day(date(2027, 12, 7), config))   # Sant'Ambrogio
        config["leave_reminder"]["enabled"] = False
        self.assertFalse(is_leave_day(date(2026, 12, 28), config))

    def test_route_weather_summary_and_message(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now = datetime(2026, 12, 28, 19, 0, tzinfo=ZoneInfo("Europe/Rome"))
        payload = {
            "current": {"temperature_2m": 7.2, "apparent_temperature": 5.0,
                        "weather_code": 3},
            "hourly": {
                "time": ["2026-12-28T19:00", "2026-12-28T20:00",
                         "2026-12-28T21:00"],
                "precipitation_probability": [10, 70, 80],
                "precipitation": [0.0, 0.4, 0.6],
                "wind_gusts_10m": [12, 45, 30],
                "weather_code": [3, 61, 61],
            },
        }
        departure = summarize_point("Cerro Maggiore", payload, now)
        self.assertEqual(departure["rain_from"], "20:00")
        self.assertEqual(departure["rain_probability_2h"], 80)
        arrival = dict(departure, name="Como", temperature=6.0,
                       rain_from=None, rain_probability_2h=20, gusts_kmh=10)
        lines = route_message(
            departure, arrival,
            {"available": True, "minutes": 43, "distance_km": 30.5},
            now=now)
        text = " ".join(lines)
        self.assertIn("Pioggia probabile dalle 20:00", text)
        self.assertIn("Raffiche di vento fino a 45 km/h", text)
        self.assertIn("Strada ora: 43 min col traffico", text)
        self.assertIn("arrivo verso le 19:43", text)
        # Senza chiave, nessun tempo e nessun messaggio.
        lines = route_message(departure, arrival,
                              {"available": False, "configured": False}, now=now)
        self.assertNotIn("Strada", " ".join(lines))
        self.assertNotIn("min", " ".join(lines))
        # Con chiave ma errore TomTom, messaggio chiaro dichiarato.
        lines = route_message(departure, arrival, {
            "available": False, "configured": True,
            "error_message": "connessione a TomTom non riuscita "
                             "(rete assente o servizio irraggiungibile)"}, now=now)
        self.assertIn("Tempo di percorrenza non disponibile: "
                      "connessione a TomTom non riuscita", " ".join(lines))

    def test_tomtom_errors_are_plain_language(self):
        import urllib.error
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        config["leave_reminder"]["tomtom_api_key"] = "chiave-di-prova"

        def forbidden(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden",
                                         None, None)
        result = LeaveService(config, opener=forbidden).travel()
        self.assertFalse(result["available"])
        self.assertIn("chiave TomTom non e' valida", result["error_message"])

        def offline(request, timeout=None):
            raise urllib.error.URLError("rete assente")
        result = LeaveService(config, opener=offline).travel()
        self.assertIn("connessione a TomTom non riuscita",
                      result["error_message"])

        config["leave_reminder"]["tomtom_api_key"] = ""
        result = LeaveService(config, opener=offline).travel()
        self.assertFalse(result["configured"])
        self.assertNotIn("error_message", result)

    def test_display_sleep_and_wake_with_fake_backlight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backlight"
            device = root / "rpi_backlight"
            device.mkdir(parents=True)
            (device / "brightness").write_text("200")
            (device / "max_brightness").write_text("255")
            (device / "bl_power").write_text("0")
            control = DisplayControl(Path(tmp) / "data", backlight_root=root)
            result = control.sleep(brightness_percent=5)
            self.assertTrue(result["hardware"])
            self.assertEqual((device / "brightness").read_text(), "13")
            result = control.wake()
            self.assertTrue(result["hardware"])
            self.assertEqual((device / "brightness").read_text(), "200")
            self.assertEqual((device / "bl_power").read_text(), "0")
            missing = DisplayControl(Path(tmp) / "data",
                                     backlight_root=Path(tmp) / "vuoto")
            self.assertFalse(missing.sleep()["hardware"])


class HttpSmokeTests(unittest.TestCase):
    def test_endpoints_and_task_flow(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(config, data_dir=Path(tmp))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(dashboard))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urllib.request.urlopen(base + "/api/health") as resp:
                    self.assertTrue(json.load(resp)["ok"])
                with urllib.request.urlopen(base + "/") as resp:
                    self.assertIn("Calendario", resp.read().decode())
                request = urllib.request.Request(
                    base + "/api/tasks", method="POST",
                    data=json.dumps({"title": "Prova"}).encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    task = json.load(resp)["task"]
                request = urllib.request.Request(
                    f"{base}/api/tasks/{task['id']}/toggle", method="POST", data=b"{}",
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    self.assertTrue(json.load(resp)["task"]["done"])
                with urllib.request.urlopen(base + "/api/leave") as resp:
                    self.assertIn("active_today", json.load(resp))
                request = urllib.request.Request(
                    base + "/api/display", method="POST",
                    data=json.dumps({"action": "sleep"}).encode(),
                    headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request) as resp:
                    self.assertIn("hardware", json.load(resp))
                with urllib.request.urlopen(base + "/api/calendar") as resp:
                    payload = json.load(resp)
                    self.assertEqual(payload["source"], "none")
                    # Il filtro "Tutti / solo questo calendario" ha bisogno
                    # dell'elenco calendari e dell'ID su ogni evento.
                    self.assertGreaterEqual(len(payload["calendars"]), 1)
                    self.assertTrue(all(e.get("calendar_id")
                                        for e in payload["events"]))
                    self.assertIn("festivita-italiane",
                                  {c["id"] for c in payload["calendars"]})
            finally:
                server.shutdown()


if __name__ == "__main__":
    unittest.main()


class ConnectivityTest(unittest.TestCase):
    def test_online_offline_and_cache(self):
        from app.connectivity import ConnectivityService
        calls = []
        svc = ConnectivityService(probe=lambda: calls.append(1) or True)
        self.assertEqual(svc.online(), {"online": True})
        self.assertEqual(svc.online(), {"online": True})
        self.assertEqual(len(calls), 1)  # cache: niente martellamento
        svc2 = ConnectivityService(probe=lambda: (_ for _ in ()).throw(OSError()))
        self.assertEqual(svc2.online(), {"online": False})


class BackupSanitizeTests(unittest.TestCase):
    def test_backup_excludes_secrets_and_coordinates(self):
        from app.config import sanitized_backup
        cfg = {"display": {"theme": "nero"},
               "leave_reminder": {"tomtom_api_key": "SEGRETO",
                                  "to": {"name": "Casa", "latitude": 1, "longitude": 2}},
               "google": {"token_path": "/x"}}
        text = str(sanitized_backup(cfg))
        self.assertNotIn("SEGRETO", text)
        self.assertNotIn("latitude", text)
        self.assertIn("nero", text)
