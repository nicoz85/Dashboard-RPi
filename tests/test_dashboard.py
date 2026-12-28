import copy
import json
import sys
import tempfile
import threading
import time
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
from app.lake_air import LakeAirService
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



class DashboardErrorNoticeTest(unittest.TestCase):
    """Avviso generale: solo se fallisce anche /api/health."""

    def _files(self):
        root = Path(__file__).resolve().parent.parent
        return (
            (root / "static/index.html").read_text(encoding="utf-8"),
            (root / "static/app.js").read_text(encoding="utf-8"),
            (root / "static/style.css").read_text(encoding="utf-8"),
        )

    def test_generic_text_and_no_external_links(self):
        html, _js, _css = self._files()
        self.assertIn(
            '<h1 id="dashboard-error-title">Dashboard non risponde</h1>',
            html)
        self.assertIn("Il programma sul Raspberry non è raggiungibile", html)
        self.assertIn("Riprovo tra poco, da solo.", html)
        self.assertIn("dati precedenti a schermo, riprovo tra poco", html)
        self.assertIn("dashboard-error-art", html)
        self.assertIn("dashboard-error-cross", html)
        notice = html.split('id="dashboard-error-banner"')[1].split(
            'id="maintenance"')[0]
        self.assertNotIn("http", notice)
        self.assertNotIn("<a ", notice)
        self.assertNotIn("Dashboard RPi", notice)

    def test_screen_vs_banner_and_auto_retry(self):
        _html, js, css = self._files()
        self.assertNotIn("  } catch {\n  }\n}\nloadState();", js)
        self.assertIn("showDashboardError();", js)
        self.assertIn("const DASHBOARD_RETRY_SECONDS = 15;", js)
        self.assertIn("scheduleDashboardRetry();", js)
        self.assertIn("setInterval(loadState, 5 * 60 * 1000)", js)
        self.assertIn("if (!hasLoadedState && !dashboardErrorDismissed)", js)
        self.assertIn("hasLoadedState = true;", js)
        self.assertIn("clearDashboardError();", js)
        self.assertIn("#dashboard-error-banner", css)
        self.assertIn("bottom: var(--nav-h);", css)
        self.assertIn("if (loadStateInFlight) return false;", js)
        self.assertIn("ctrl.abort(), 20000", js)
        # Dati lenti/rotti ma backend vivo: niente banner falso.
        self.assertIn("async function dashboardHealthOk()", js)
        self.assertIn('fetch("/api/health"', js)
        self.assertIn("if (await dashboardHealthOk())", js)
        # Banner cancellato appena /api/state risponde, prima dei
        # disegni; ogni pagina renderizzata isolata.
        self.assertLess(js.index("clearDashboardError();\n    safeRender"),
                        js.index("safeRender(() => renderWeather"))
        self.assertIn("function safeRender(fn)", js)
        self.assertIn("safeRender(() => renderCalendar(state.calendar))", js)

    def test_touch_recovery_config_and_maintenance(self):
        html, js, _css = self._files()
        for element_id in ("dashboard-error-retry",
                           "dashboard-error-banner-retry",
                           "dashboard-error-config",
                           "dashboard-error-maintenance"):
            self.assertIn(f'id="{element_id}"', html)
        self.assertIn("Riprova ora", html)
        self.assertIn("••• Manutenzione", html)
        # Navigazione statica presente da subito, prima dei dati.
        self.assertIn('id="maintenance-open"', html)
        self.assertIn('data-page="3">Config</button>', html)
        self.assertIn("config-retry-settings", js)
        self.assertIn("Config non raggiungibile ora", js)
        self.assertIn("settingsLoadFailed = true", js)
        self.assertIn("Uscita non riuscita: il programma sul Raspberry", js)
        self.assertIn("style.css?v=20261228-puntino", html)
        self.assertIn("app.js?v=20261228-salute", html)



class StateHealthTests(unittest.TestCase):
    """Sezioni /api/state in parallelo e isolate, timeout contenuti."""

    def test_state_sections_parallel_and_isolated(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(config, data_dir=Path(tmp))

            def slow(value):
                def load():
                    time.sleep(0.25)
                    return value
                return load

            def broken():
                raise RuntimeError("fonte rotta")

            dashboard.weather.get = slow({"available": True})
            dashboard.lake_air.air = slow({"available": True})
            dashboard.lake_air.lake = broken
            dashboard.calendar = slow({"source": "none", "events": [],
                                       "calendars": [], "days": []})
            dashboard.tasks.list = slow([])
            dashboard.leave_payload = slow({"active_today": False,
                                            "summary": None})
            started = time.monotonic()
            state = dashboard.state()
            elapsed = time.monotonic() - started
            # Cinque sezioni lente da 0,25s: in sequenza >1,25s.
            self.assertLess(elapsed, 0.9)
            self.assertTrue(state["weather"]["available"])
            # La sezione rotta degrada da sola, le altre restano.
            self.assertEqual(state["lake"],
                             {"available": False, "stale": True})
            self.assertIn("config", state)
            self.assertIn("google", state)

    def test_lake_air_timeouts_capped_at_eight_seconds(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        seen = []

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self.payload).encode()

        def opener(request, timeout=None):
            seen.append(timeout)
            if "air-quality" in request.full_url:
                return Response({"current": {"european_aqi": 10}})
            return Response([{"stato": "VA", "valore": "120",
                              "data": "2026-12-28T00:00:00"}])

        service = LakeAirService(config, opener=opener)
        self.assertTrue(service.air()["available"])
        self.assertTrue(service.lake()["available"])
        self.assertEqual(seen, [8, 8])

    def test_leave_summary_loads_in_parallel(self):
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        config["leave_reminder"]["tomtom_api_key"] = "chiave-di-prova"

        class Response:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(self.payload).encode()

        def opener(request, timeout=None):
            time.sleep(0.25)
            if "tomtom" in request.full_url:
                return Response({"routes": [{"summary": {
                    "travelTimeInSeconds": 1800,
                    "lengthInMeters": 30000}}]})
            return Response({"current": {"temperature_2m": 5,
                                         "apparent_temperature": 3,
                                         "weather_code": 1},
                             "hourly": {}})

        service = LeaveService(config, opener=opener)
        started = time.monotonic()
        summary = service.summary(
            datetime(2026, 12, 28, 18, 30,
                     tzinfo=ZoneInfo("Europe/Rome")))
        elapsed = time.monotonic() - started
        # Tre chiamate da 0,25s: in sequenza 0,75s.
        self.assertLess(elapsed, 0.6)
        self.assertTrue(summary["available"])
        self.assertTrue(summary["travel"]["available"])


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

    def test_dot_only_in_bottom_bar_no_label(self):
        root = Path(__file__).resolve().parent.parent
        html = (root / "static/index.html").read_text()
        css = (root / "static/style.css").read_text()
        js = (root / "static/app.js").read_text()
        # Niente scritta Online/Offline/Connessione in alto a destra.
        self.assertNotIn("net-label", html)
        self.assertNotIn("Connessione…", html)
        # Solo puntino, fuori dalla nav (Home la ricostruisce) ma
        # ancorato in fondo a destra della barra pagine.
        self.assertIn('id="net-status" class="checking" role="status"', html)
        self.assertLess(html.index('id="net-status"'), html.index('id="nav"'))
        self.assertIn("bottom: calc((var(--nav-h) - 12px) / 2)", css)
        self.assertIn("#nav { padding-right: 38px; }", css)
        self.assertIn("pointer-events: none", css)
        self.assertIn("#net-status.online { background: #3f9e4d; }", css)
        self.assertIn("#net-status.offline { background: #c0392b; }", css)
        # Controllo vero invariato; stato in title/aria-label.
        self.assertIn('fetch("/api/online"', js)
        self.assertIn("setInterval(refreshNetStatus, 30000)", js)
        self.assertIn('"Connessione internet attiva"', js)
        self.assertIn('el.setAttribute("aria-label", el.title)', js)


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


class UpdateMaintenanceTests(unittest.TestCase):
    """Regressione: aggiornamento dal touch mai muto ne' bloccato."""

    def test_status_file_log_tail_and_stale_detection(self):
        from app.update_runner import read_status, write_status
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            idle = read_status(data)
            self.assertEqual(idle["phase"], "idle")
            self.assertFalse(idle["running"])
            self.assertEqual(idle["log_tail"], [])
            write_status(data, "downloading",
                         "Scarico da GitHub (al massimo 60 secondi).",
                         started_at=1000.0, now=1005.0)
            (data / "update.log").write_text(
                "\n".join(f"riga {i}" for i in range(20)) + "\n")
            status = read_status(data, now=1010.0)
            self.assertEqual(status["phase"], "downloading")
            self.assertEqual(status["label"], "Scarico da GitHub")
            self.assertTrue(status["running"])
            self.assertEqual(status["elapsed_seconds"], 10)
            self.assertEqual(len(status["log_tail"]), 12)
            self.assertEqual(status["log_tail"][-1], "riga 19")
            # Silenzio lungo = interrotto dichiarato, con istruzione touch.
            stale = read_status(data, now=1005.0 + 301)
            self.assertEqual(stale["phase"], "error")
            self.assertFalse(stale["running"])
            self.assertIn("Aggiorna Dashboard", stale["message"])
            write_status(data, "success", "Aggiornamento riuscito.",
                         ok=True, started_at=2000.0, now=2030.0)
            done = read_status(data, now=2100.0)
            self.assertTrue(done["ok"])
            self.assertEqual(done["elapsed_seconds"], 30)
            (data / "update-status.json").write_text("{rotto")
            broken = read_status(data)
            self.assertEqual(broken["phase"], "error")
            self.assertIn("Verifica repository", broken["message"])

    def test_launch_prefers_systemd_run_and_falls_back_detached(self):
        import subprocess as sp
        from app.update_runner import build_launch, launch_update, read_status
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            mode, command, env = build_launch(
                root, data, 8765,
                which=lambda name: "/usr/bin/systemd-run")
            self.assertEqual(mode, "systemd-run")
            self.assertIn("--user", command)
            self.assertIn("--collect", command)
            self.assertTrue(any(c.startswith("--unit=dashboard-rpi-update-")
                                for c in command))
            self.assertIn("--setenv=DASHBOARD_PORT=8765", command)
            self.assertEqual(env["DASHBOARD_SERVICE"], "dashboard-rpi")
            mode, command, _ = build_launch(
                root, data, 8765, which=lambda name: None)
            self.assertEqual(mode, "detached")
            self.assertTrue(command[1].endswith("scripts/update.sh"))
            # systemd-run presente ma guasto: ripiego distaccato, non resa.
            popen_calls = []
            def fake_popen(cmd, **kwargs):
                popen_calls.append((cmd, kwargs))
                return object()
            launched = launch_update(
                root, data, 8765,
                which=lambda name: "/usr/bin/systemd-run",
                run=lambda *a, **k: sp.CompletedProcess(
                    a[0], 1, stdout="", stderr="sessione non raggiungibile"),
                popen=fake_popen)
            self.assertEqual(launched["mode"], "detached")
            self.assertTrue(popen_calls[0][1]["start_new_session"])
            self.assertEqual(read_status(data)["phase"], "starting")
            self.assertIn("systemd-run non riuscito",
                          (data / "update.log").read_text())

    def test_update_status_endpoint(self):
        from app.update_runner import write_status
        config = json.loads(json.dumps(DEFAULT_CONFIG))
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            write_status(data, "error",
                         "Scarico da GitHub non riuscito: riprova.",
                         ok=False)
            (data / "update.log").write_text("prima\nultima riga\n")
            dashboard = Dashboard(config, data_dir=data)
            server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         make_handler(dashboard))
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                with urllib.request.urlopen(base + "/api/update/status") as r:
                    payload = json.load(r)
                self.assertEqual(payload["phase"], "error")
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["log_tail"][-1], "ultima riga")
            finally:
                server.shutdown()

    def test_frontend_and_scripts_show_phases(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "static/app.js").read_text(encoding="utf-8")
        html = (root / "static/index.html").read_text(encoding="utf-8")
        update = (root / "scripts/update.sh").read_text(encoding="utf-8")
        install = (root / "scripts/install.sh").read_text(encoding="utf-8")
        for label in ("Scarico da GitHub", "Riavvio servizio",
                      "Aspetto che torni"):
            self.assertIn(label, js)
            self.assertIn(label, update)
        self.assertIn("/api/update/status", js)
        self.assertIn("UPDATE_TOTAL_SECONDS = 180", js)
        self.assertNotIn("90000", js)  # vecchia attesa muta di 90 secondi
        self.assertIn("button.disabled = false", js)
        self.assertIn("Aggiorna Dashboard", js)
        self.assertIn("maintenance-update-log", html)
        self.assertIn("data/update.log", html)
        self.assertIn('timeout --foreground "$GIT_TIMEOUT" git pull', update)
        self.assertIn("GIT_TIMEOUT_SECONDS:-60", update)
        self.assertIn("/api/health", update)
        self.assertIn("update-status.json", update)
        self.assertIn("KillMode=process", install)

    def _make_clone(self, tmp):
        import os
        import shutil
        import subprocess as sp
        root = Path(__file__).resolve().parent.parent
        origin = Path(tmp) / "origin"
        (origin / "scripts").mkdir(parents=True)
        shutil.copy(root / "scripts/update.sh", origin / "scripts/update.sh")
        (origin / "versione.txt").write_text("uno\n")
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1",
               "HOME": tmp}
        def git(cwd, *args):
            sp.run(["git", "-C", str(cwd), *args], check=True, env=env,
                   capture_output=True, text=True)
        sp.run(["git", "init", "-q", "-b", "main", str(origin)],
               check=True, env=env, capture_output=True)
        git(origin, "config", "user.email", "test@example.invalid")
        git(origin, "config", "user.name", "Test")
        git(origin, "add", ".")
        git(origin, "commit", "-qm", "uno")
        clone = Path(tmp) / "clone"
        sp.run(["git", "clone", "-q", str(origin), str(clone)],
               check=True, env=env, capture_output=True)
        git(clone, "config", "user.email", "test@example.invalid")
        git(clone, "config", "user.name", "Test")
        (origin / "versione.txt").write_text("due\n")
        git(origin, "commit", "-qam", "due")
        head = sp.run(["git", "-C", str(origin), "rev-parse", "--short",
                       "HEAD"], check=True, env=env, capture_output=True,
                      text=True).stdout.strip()
        fakebin = Path(tmp) / "bin"
        fakebin.mkdir()
        (fakebin / "systemctl").write_text(
            "#!/bin/sh\necho \"$@\" >> \"$FAKE_CALLS\"\nexit 0\n")
        (fakebin / "curl").write_text(
            "#!/bin/sh\n"
            "case \"$*\" in\n"
            "  *api/health*) exit \"${FAKE_HEALTH_RC:-0}\" ;;\n"
            "  *api/settings*) git rev-parse --short HEAD ;;\n"
            "esac\nexit 0\n")
        for name in ("systemctl", "curl"):
            (fakebin / name).chmod(0o755)
        run_env = {**env, "PATH": f"{fakebin}:{os.environ['PATH']}",
                   "FAKE_CALLS": str(Path(tmp) / "calls.txt"),
                   "DASHBOARD_PORT": "8765",
                   "DASHBOARD_UPDATE_HEALTH_TIMEOUT_SECONDS": "5",
                   "DASHBOARD_UPDATE_HEALTH_POLL_SECONDS": "1"}
        return clone, head, run_env

    def test_update_script_success_health_and_failures(self):
        import subprocess as sp
        with tempfile.TemporaryDirectory() as tmp:
            clone, head, env = self._make_clone(tmp)
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual((clone / "versione.txt").read_text(), "due\n")
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertEqual(status["phase"], "success")
            self.assertTrue(status["ok"])
            self.assertEqual(status["version_after"], head)
            log = (clone / "data/update.log").read_text()
            for label in ("Scarico da GitHub", "Riavvio servizio",
                          "Aspetto che torni", "Aggiornamento riuscito"):
                self.assertIn(label, log)
            self.assertIn("restart dashboard-rpi.service",
                          Path(env["FAKE_CALLS"]).read_text())
            # Servizio che non torna: errore chiaro, non attesa muta.
            env2 = {**env, "FAKE_HEALTH_RC": "1",
                    "DASHBOARD_UPDATE_HEALTH_TIMEOUT_SECONDS": "2"}
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env2, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 1)
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertEqual(status["phase"], "error")
            self.assertIn("non e' tornata entro 2 secondi",
                          status["message"])
            self.assertIn("Dashboard", status["message"])
            # GitHub muto: il timeout dello scarico diventa un esito.
            fakebin = Path(tmp) / "bin"
            (fakebin / "timeout").write_text(
                "#!/bin/sh\ncase \"$*\" in *git*) exit 124;; esac\n"
                "exec /usr/bin/timeout \"$@\"\n")
            (fakebin / "timeout").chmod(0o755)
            result = sp.run(["bash", "scripts/update.sh"], cwd=clone,
                            env=env, capture_output=True, text=True,
                            timeout=60)
            self.assertEqual(result.returncode, 1)
            status = json.loads(
                (clone / "data/update-status.json").read_text())
            self.assertIn("non ha risposto entro 60 secondi",
                          status["message"])
