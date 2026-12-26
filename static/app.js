"use strict";
/* Dashboard RPI — frontend vanilla, nessuna dipendenza. */

const $ = (sel) => document.querySelector(sel);
const track = $("#track");
const navButtons = [...document.querySelectorAll("#nav button[data-page]")];
const HASHES = ["#home", "#calendario", "#attivita", "#config"];
let page = Math.max(0, HASHES.indexOf(location.hash));
if (location.hash === "#calendar") page = 1;
if (location.hash === "#tasks") page = 2;

let config = null;
let autoHomeTimer = null;
let lastCalendar = null;
/* Filtro calendario: "all" oppure l'ID di un solo calendario.
   La scelta resta salvata sul dispositivo (PC o Raspberry). */
let calendarFilter = "all";
try { calendarFilter = localStorage.getItem("dashboard-calendar-filter") || "all"; } catch {}

/* ---------------- Navigazione ---------------- */
function goTo(next, { fromUser = true } = {}) {
  page = Math.min(3, Math.max(0, next));
  track.style.transform = `translateX(${-page * 100}vw)`;
  navButtons.forEach((btn, i) => btn.classList.toggle("active", i === page));
  history.replaceState(null, "", HASHES[page]);
  if (fromUser) { restartAutoHome(); scheduleAutoSlide(); }
  $("#scroll-buttons").hidden = page === 0;
}
navButtons.forEach((btn) => btn.addEventListener("click", () => goTo(Number(btn.dataset.page))));
/* Manutenzione dal touch: niente tastiera sul pannello. */
$("#maintenance-open").addEventListener("click", async () => {
  $("#maintenance").hidden = false;
  try {
    const d = await (await fetch("/api/settings", { cache: "no-store" })).json();
    $("#maintenance-version").textContent = "Versione in esecuzione: commit " + (d.version || "sconosciuta");
  } catch { $("#maintenance-version").textContent = "Versione in esecuzione: non leggibile"; }
});
$("#maintenance-check").addEventListener("click", async () => {
  const btn = $("#maintenance-check"), res = $("#maintenance-result");
  btn.disabled = true; btn.textContent = "Verifico…"; res.textContent = "";
  $("#maintenance-update").hidden = true;
  try {
    const data = await (await fetch("/api/check/update", { method: "POST" })).json();
    res.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
    if (data.available) $("#maintenance-update").hidden = false;
  } catch { res.textContent = "✗ Verifica non riuscita: dashboard non raggiungibile."; }
  btn.disabled = false; btn.textContent = "Verifica repository";
});
$("#maintenance-update").addEventListener("click", async () => {
  const btn = $("#maintenance-update"), res = $("#maintenance-result");
  btn.disabled = true; res.textContent = "Avvio aggiornamento e riavvio…";
  const oldVersion = $("#maintenance-version").textContent;
  try {
    const data = await (await fetch("/api/update/run", { method: "POST" })).json();
    if (!data.ok) throw new Error(data.message || "Non avviato");
    res.textContent = "✓ " + data.message;
    const deadline = Date.now() + 90000;
    const poll = async () => {
      try {
        const d = await (await fetch("/api/settings", { cache: "no-store" })).json();
        if (d.version && !oldVersion.includes(d.version.split(" · ")[0])) { location.reload(); return; }
      } catch { /* servizio in riavvio */ }
      if (Date.now() < deadline) setTimeout(poll, 2000);
      else res.textContent = "Aggiornamento in corso da un po': se la dashboard non si ricarica, esci al desktop e riaprila.";
    };
    setTimeout(poll, 3000);
  } catch (err) { res.textContent = "✗ " + err.message; btn.disabled = false; }
});
$("#maintenance-cancel").addEventListener("click", () => { $("#maintenance").hidden = true; });
$("#maintenance-exit").addEventListener("click", async () => {
  $("#maintenance-exit").textContent = "Esco…";
  try { await fetch("/api/kiosk/exit", { method: "POST" }); } catch {}
});
window.addEventListener("hashchange", () => {
  const idx = HASHES.indexOf(location.hash);
  if (idx >= 0 && idx !== page) goTo(idx);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight") goTo(page + 1);
  if (e.key === "ArrowLeft") goTo(page - 1);
  if (e.key === "Home") goTo(0);
});

/* Swipe touch: orizzontale deciso, senza rubare lo scroll verticale. */
let touchStart = null;
$("#viewport").addEventListener("pointerdown", (e) => {
  if (e.target.closest("button, input, a")) return;
  touchStart = { x: e.clientX, y: e.clientY };
});
$("#viewport").addEventListener("pointerup", (e) => {
  if (!touchStart) return;
  const dx = e.clientX - touchStart.x;
  const dy = e.clientY - touchStart.y;
  touchStart = null;
  if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.4) {
    goTo(page + (dx < 0 ? 1 : -1));
  } else {
    restartAutoHome();
  }
});

function restartAutoHome() {
  clearTimeout(autoHomeTimer);
  const seconds = config?.display?.auto_home_seconds ?? 120;
  if (seconds > 0 && page !== 0) {
    autoHomeTimer = setTimeout(() => goTo(0, { fromUser: false }), seconds * 1000);
  }
}

/* Scorrimento automatico pagine (Config → Aspetto): avanza in loop,
   pausa su tocco/navigazione manuale e con popup o Config aperti. */
let autoSlideTimer = null;
function autoSlideBlocked() {
  const configPage = HASHES.indexOf("#config");
  if (page === configPage) return true;
  for (const sel of ["#maintenance", "#leave-popup", "#sleep-overlay", "#place-editor"]) {
    const el = $(sel);
    if (el && !el.hidden) return true;
  }
  return false;
}
function scheduleAutoSlide() {
  clearTimeout(autoSlideTimer);
  if (!config?.display?.auto_slide_enabled) return;
  const seconds = Math.min(120, Math.max(5, config.display.auto_slide_seconds ?? 15));
  autoSlideTimer = setTimeout(() => {
    if (!autoSlideBlocked()) {
      const total = HASHES.length;
      goTo((page + 1) % total, { fromUser: false });
    }
    scheduleAutoSlide();
  }, seconds * 1000);
}

/* ---------------- Orologio e notte ---------------- */
let timeFmt, dateFmt, dayFmt, shortDayFmt;
function setFormatters(timeZone) {
  const tz = timeZone ? { timeZone } : {};
  timeFmt = new Intl.DateTimeFormat("it-IT", { hour: "2-digit", minute: "2-digit", ...tz });
  dateFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long", ...tz });
  dayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "long", day: "numeric", month: "long", ...tz });
  shortDayFmt = new Intl.DateTimeFormat("it-IT", { weekday: "short", day: "numeric", ...tz });
}
setFormatters(null); // prima risposta del backend: fuso del dispositivo
const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);
let lastMinute = "";
function tickClock() {
  const now = new Date();
  const hhmm = timeFmt.format(now);
  if (hhmm !== lastMinute) {
    lastMinute = hhmm;
    $("#clock").textContent = hhmm;
    $("#date-line").textContent = capitalize(dateFmt.format(now));
    applyNightMode(now);
  }
}
function minutesOf(hhmm) {
  const [h, m] = String(hhmm || "0:0").split(":").map(Number);
  return h * 60 + m;
}
function applyNightMode(now = new Date()) {
  const theme = config?.display?.theme ?? "auto";
  const night = config?.display?.night_mode;
  let isNightWindow = false;
  if (night?.enabled) {
    const current = now.getHours() * 60 + now.getMinutes();
    const start = minutesOf(night.start), end = minutesOf(night.end);
    isNightWindow = start <= end ? current >= start && current < end
                                 : current >= start || current < end;
  }
  // Sfondo nero: sempre, oppure di notte in automatico.
  // L'attenuazione resta separata, secondo il suo orario.
  document.body.classList.toggle(
    "night", theme === "nero" || (theme === "auto" && isNightWindow));
  document.body.classList.toggle("dimmed", isNightWindow);
  document.documentElement.style.setProperty("--dim", night?.dim_opacity ?? 0.18);
}
setInterval(tickClock, 1000);
tickClock();

/* ---------------- Rendering ---------------- */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function eventWhen(event, { withDay = false } = {}) {
  if (event.all_day) {
    const day = withDay ? shortDayFmt.format(new Date(event.start + "T12:00:00")) + " · " : "";
    return day + "tutto il giorno";
  }
  const start = new Date(event.start);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const eventDay = new Date(start); eventDay.setHours(0, 0, 0, 0);
  const dayPart = withDay && eventDay > today ? shortDayFmt.format(start) + " · " : "";
  return dayPart + timeFmt.format(start);
}
function eventRow(event, opts = {}) {
  return `<li><span class="when">${esc(eventWhen(event, opts))}</span>` +
    `<span class="what">${esc(event.title)}</span>` +
    (opts.showCalendar && event.calendar
      ? `<span class="where">${esc(event.calendar)}</span>` : "") +
    (event.location ? `<span class="where">${esc(event.location)}</span>` : "") + `</li>`;
}

function renderWeather(weather) {
  if (!weather?.available) {
    $("#weather-temp").textContent = "—°";
    $("#weather-label").textContent = "Meteo non disponibile";
    $("#weather-detail").textContent = "Controllo di nuovo tra poco.";
    return;
  }
  $("#weather-temp").textContent = `${Math.round(weather.temperature)}°`;
  $("#weather-label").textContent = weather.label;
  const sunEl = $("#home-sun");
  if (sunEl) sunEl.textContent = `alba ${weather.sunrise || "—"} · tramonto ${weather.sunset || "—"}`;
  const parts = [];
  if (weather.today_min != null && weather.today_max != null)
    parts.push(`min ${Math.round(weather.today_min)}° · max ${Math.round(weather.today_max)}°`);
  if (weather.feels_like != null) parts.push(`percepiti ${Math.round(weather.feels_like)}°`);
  if (weather.stale) parts.push(weather.fetched_at ? "dati salvati delle " + timeFmt.format(new Date(weather.fetched_at)) : "dati salvati");
  $("#weather-detail").textContent = parts.join("   ·   ");
}

function calendarList(calendar) {
  if (calendar?.calendars?.length) return calendar.calendars;
  const seen = new Map();
  for (const e of calendar?.events ?? []) {
    const id = e.calendar_id || e.calendar;
    if (id && !seen.has(id)) seen.set(id, { id, name: e.calendar || id });
  }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name, "it"));
}

function groupByDay(events) {
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: config?.timezone });
  const groups = new Map();
  const sorted = [...events].sort((a, b) =>
    String(a.start).localeCompare(String(b.start)) || a.title.localeCompare(b.title, "it"));
  for (const e of sorted) {
    const key = e.all_day ? String(e.start).slice(0, 10) : fmt.format(new Date(e.start));
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }
  return [...groups.entries()].sort().map(([date, evts]) => ({ date, events: evts }));
}


function renderHomeLakeAir(state) {
  const lake = state.lake, air = state.air;
  if (lake?.available) {
    $("#home-lake").textContent = `${Math.round(lake.level_cm)} cm`;
    const trend = lake.trend_24h_cm == null ? "" :
      ` · ${lake.trend_24h_cm > 0 ? "+" : ""}${lake.trend_24h_cm} cm in 24 ore`;
    $("#home-lake-detail").textContent =
      `Stazione ${lake.station}${trend} · Fonte: ARPA Lombardia` +
      (lake.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#home-lake").textContent = "Non disponibile";
    $("#home-lake-detail").textContent =
      "La fonte ARPA Lombardia non risponde ora. Riprovo da solo.";
  }
  if (air?.available) {
    $("#home-air").textContent = `AQI ${air.aqi ?? "—"} · ${air.aqi_label}`;
    $("#home-air-detail").textContent =
      `PM2.5 ${air.pm2_5 ?? "—"} · PM10 ${air.pm10 ?? "—"} · Fonte: Open-Meteo CAMS` +
      (air.stale ? " · ultimo dato salvato" : "");
  } else {
    $("#home-air").textContent = "Non disponibile";
    $("#home-air-detail").textContent =
      "La fonte Open-Meteo non risponde ora. Riprovo da solo.";
  }
}

function renderCalendar(calendar) {
  lastCalendar = calendar;
  const calendars = calendarList(calendar);
  if (calendarFilter !== "all" && !calendars.some((c) => c.id === calendarFilter)) {
    calendarFilter = "all";
  }
  /* Selettore: Tutti + un pulsante per calendario (solo se ce n'è più d'uno). */
  $("#calendar-filter").innerHTML = calendars.length > 1
    ? [{ id: "all", name: "Tutti" }, ...calendars].map((c) =>
        `<button type="button" data-calendar="${esc(c.id)}"` +
        ` class="${c.id === calendarFilter ? "active" : ""}"` +
        ` aria-pressed="${c.id === calendarFilter}">${esc(c.name)}</button>`).join("")
    : "";

  const allEvents = calendar?.events ?? [];
  const events = calendarFilter === "all" ? allEvents
    : allEvents.filter((e) => (e.calendar_id || e.calendar) === calendarFilter);
  const showCalendar = calendarFilter === "all" && calendars.length > 1;

  const now = new Date();

  const todayKey = new Intl.DateTimeFormat("en-CA", { timeZone: config?.timezone }).format(now);
  const days = groupByDay(events);
  const today = days.find((d) => d.date === todayKey);
  $("#today-title").textContent = "Oggi · " + capitalize(dayFmt.format(now));
  $("#today-events").innerHTML = today?.events?.length
    ? today.events.map((e) => eventRow(e, { showCalendar })).join("")
    : `<li class="empty">Giornata libera.</li>`;

  const next = days.filter((d) => d.date > todayKey);
  $("#next-days").innerHTML = next.length
    ? next.map((d) => `<div class="day-group"><div class="day-name">${esc(capitalize(dayFmt.format(new Date(d.date + "T12:00:00"))))}</div>` +
        `<ul class="rows">${d.events.map((e) => eventRow(e, { showCalendar })).join("")}</ul></div>`).join("")
    : `<p class="empty">Niente in programma nei prossimi giorni.</p>`;

  $("#calendar-source").textContent =
    calendar?.source === "google" ? "Google Calendar" :
    calendar?.message ?? "";
}

$("#calendar-filter").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-calendar]");
  if (!button) return;
  calendarFilter = button.dataset.calendar;
  try { localStorage.setItem("dashboard-calendar-filter", calendarFilter); } catch {}
  if (lastCalendar) renderCalendar(lastCalendar);
  restartAutoHome();
});

function renderTasks(tasks) {
  const open = tasks.filter((t) => !t.done);
  $("#tasks-count").textContent = open.length
    ? `${open.length} da fare` : "tutto fatto";
  $("#task-list").innerHTML = tasks.length
    ? tasks.map((t) => `<li class="${t.done ? "done" : ""}" data-id="${esc(t.id)}">
        <button type="button" class="task-check" data-action="toggle" aria-label="Segna come ${t.done ? "da fare" : "fatta"}">${t.done ? "✓" : ""}</button>
        <span class="task-title">${esc(t.title)}</span>
        <button type="button" class="task-del" data-action="delete" aria-label="Elimina attività">×</button>
      </li>`).join("")
    : `<li class="empty">Nessuna attività. Aggiungine una qui sopra.</li>`;
}

/* ---------------- Dati ---------------- */
async function loadState() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(response.status);
    const state = await response.json();
    config = state.config;
    setFormatters(config.timezone); lastMinute = ""; tickClock();
    $("#home-place").textContent = config.location_name;
    $("#demo-badge").hidden = true;
    renderWeather(state.weather);
    leaveState = state.leave;
    if (state.leave?.summary) leaveSummary = state.leave.summary;
    renderHomeLakeAir(state);
    renderCalendar(state.calendar);
    renderTasks(state.tasks);
    applyNightMode();
    restartAutoHome();
    scheduleAutoSlide();
    checkLeave();
    checkSleep();
  } catch {
  }
}
loadState();
setInterval(loadState, 5 * 60 * 1000); // il backend ha la sua cache meteo

/* ---------------- Attività: azioni ---------------- */
async function taskAction(url, options = {}) {
  await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  loadState();
}
$("#task-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = $("#task-input");
  const title = input.value.trim();
  if (!title) return;
  input.value = "";
  taskAction("/api/tasks", { method: "POST", body: JSON.stringify({ title }) });
});
$("#task-list").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-action]");
  if (!button) return;
  const id = button.closest("li").dataset.id;
  if (button.dataset.action === "toggle") taskAction(`/api/tasks/${id}/toggle`, { method: "POST" });
  if (button.dataset.action === "delete") taskAction(`/api/tasks/${id}`, { method: "DELETE" });
});
$("#clear-completed").addEventListener("click", () =>
  taskAction("/api/tasks/clear-completed", { method: "POST" }));

goTo(page, { fromUser: false });


/* ---------------- Avviso "Ora di uscire" + standby serale ---------------- */
let leaveState = null;
let leaveSummary = null;
const testMode = new URLSearchParams(location.search).get("prova");

function leaveStore() {
  try { return JSON.parse(localStorage.getItem("dashboard-leave") || "{}"); }
  catch { return {}; }
}
function saveLeaveStore(store) {
  try { localStorage.setItem("dashboard-leave", JSON.stringify(store)); } catch {}
}
function dayKey(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: config?.timezone }).format(now);
}
function minutesNow(now = new Date()) {
  return now.getHours() * 60 + now.getMinutes();
}

async function ensureLeaveSummary() {
  if (leaveSummary) return leaveSummary;
  try {
    const response = await fetch("/api/leave?force=1", { cache: "no-store" });
    const payload = await response.json();
    leaveSummary = payload.summary;
  } catch { leaveSummary = null; }
  return leaveSummary;
}

async function showLeavePopup() {
  const cfg = config?.leave_reminder ?? {};
  const store = leaveStore();
  const snoozes = store.date === dayKey() ? (store.snoozes ?? 0) : 0;
  $("#leave-kicker").textContent =
    `${cfg.time ?? "19:00"} · ora di uscire` +
    (snoozes ? ` · rinvio ${snoozes} di ${cfg.max_snoozes ?? 2}` : "");
  $("#leave-title").textContent = snoozes >= (cfg.max_snoozes ?? 2)
    ? "Ultimo avviso: è ora di uscire" : "È ora di uscire";
  const snoozeBtn = $("#leave-snooze");
  snoozeBtn.textContent = `Ancora ${cfg.snooze_minutes ?? 15} minuti`;
  snoozeBtn.disabled = snoozes >= (cfg.max_snoozes ?? 2);
  $("#leave-popup").hidden = false;
  const summary = await ensureLeaveSummary();
  const lines = summary?.lines?.length ? summary.lines
    : ["Meteo del tragitto non disponibile ora."];
  $("#leave-lines").innerHTML = lines.map((l) => `<p>${esc(l)}</p>`).join("");
}

function dismissLeave() {
  const store = leaveStore();
  store.date = dayKey();
  store.dismissed = true;
  if (testMode === "uscita") store.testDismissed = true;
  saveLeaveStore(store);
  $("#leave-popup").hidden = true;
  $("#leave-banner").hidden = true;
}

$("#leave-go").addEventListener("click", dismissLeave);
$("#leave-snooze").addEventListener("click", () => {
  const cfg = config?.leave_reminder ?? {};
  const store = leaveStore();
  if (store.date !== dayKey()) { store.date = dayKey(); store.snoozes = 0; }
  store.snoozes = (store.snoozes ?? 0) + 1;
  store.nextAt = Date.now() + (cfg.snooze_minutes ?? 15) * 60 * 1000;
  saveLeaveStore(store);
  $("#leave-popup").hidden = true;
});
function checkLeave(now = new Date()) {
  if (testMode === "uscita") {
    if ($("#leave-popup").hidden && !leaveStore().testDismissed) showLeavePopup();
    return;
  }
  const cfg = config?.leave_reminder;
  if (!cfg?.enabled || !leaveState?.active_today) return;
  const store = leaveStore();
  if (store.date === dayKey() && store.dismissed) return;
  const target = minutesOf(cfg.time ?? "19:00");
  const current = minutesNow(now);
  const banner = $("#leave-banner");
  if (current >= target - (cfg.prewarn_minutes ?? 15) && current < target) {
    const rain = leaveSummary?.lines?.find((l) => /pioggia|asciutto/i.test(l));
    banner.textContent = `Alle ${cfg.time} avviso uscita.` + (rain ? ` ${rain}.` : "");
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
  const snoozes = store.date === dayKey() ? (store.snoozes ?? 0) : 0;
  const nextAt = store.date === dayKey() ? (store.nextAt ?? 0) : 0;
  if (current >= target && current <= target + 90 &&
      snoozes <= (cfg.max_snoozes ?? 2) && Date.now() >= nextAt &&
      $("#leave-popup").hidden) {
    showLeavePopup();
  }
}

/* Standby: dalle 20:00 schermo nero e retroilluminazione al minimo,
   tocco per riaccendere; se e' ancora fascia serale, dopo qualche
   minuto torna in standby da solo. */
let sleeping = false;
let wakeUntil = 0;

function inSleepWindow(now = new Date()) {
  const cfg = config?.display_sleep;
  if (!cfg?.enabled) return false;
  const current = minutesNow(now);
  const start = minutesOf(cfg.start ?? "20:00");
  const end = minutesOf(cfg.end ?? "07:00");
  return start <= end ? current >= start && current < end
                      : current >= start || current < end;
}

async function displayAction(action) {
  try {
    await fetch("/api/display", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action }),
    });
  } catch { /* anteprima PC: resta la schermata nera software */ }
}

function enterSleep() {
  if (sleeping) return;
  sleeping = true;
  $("#sleep-clock").textContent = timeFmt.format(new Date());
  $("#sleep-overlay").hidden = false;
  displayAction("sleep");
}
function exitSleep() {
  if (!sleeping) return;
  sleeping = false;
  $("#sleep-overlay").hidden = true;
  displayAction("wake");
}
$("#sleep-overlay").addEventListener("pointerdown", () => {
  const cfg = config?.display_sleep ?? {};
  wakeUntil = Date.now() + (cfg.resleep_minutes ?? 5) * 60 * 1000;
  exitSleep();
});

function checkSleep(now = new Date()) {
  if (testMode === "standby") {
    if (!sleeping && Date.now() > wakeUntil) enterSleep();
    return;
  }
  if (!config?.display_sleep?.enabled) return;
  if (inSleepWindow(now)) {
    if (!sleeping && Date.now() > wakeUntil) enterSleep();
    if (sleeping) $("#sleep-clock").textContent = timeFmt.format(now);
  } else if (sleeping) {
    exitSleep();
  }
}

setInterval(() => { checkLeave(); checkSleep(); }, 20 * 1000);

/* ---------------- Config (impostazioni dal touch) ---------------- */
const CONFIG_DEFS = [
  { group: "Aspetto" },
  { key: "display.theme", label: "Sfondo", type: "choice",
    options: [["auto", "Automatico"], ["eink", "E-ink"], ["nero", "Nero"]] },
  { key: "display.brightness_percent", label: "Luminosità generale (%)",
    type: "int", step: 10, min: 10, max: 100 },
  { key: "display.auto_slide_enabled", label: "Scorrimento automatico pagine", type: "bool" },
  { key: "display.auto_slide_seconds", label: "Tempo di transizione (secondi)",
    type: "int", step: 5, min: 5, max: 120 },
  { group: "Ora di uscire" },
  { key: "leave_reminder.enabled", label: "Avviso di uscita", type: "bool" },
  { key: "leave_reminder.time", label: "Ora di uscita", type: "time", step: 15 },
  { key: "leave_reminder.prewarn_minutes", label: "Preavviso (minuti prima)", type: "int", step: 5, min: 0, max: 60 },
  { key: "leave_reminder.snooze_minutes", label: "Rinvio (minuti)", type: "int", step: 5, min: 5, max: 60 },
  { key: "leave_reminder.max_snoozes", label: "Rinvii massimi", type: "int", step: 1, min: 0, max: 5 },
  { group: "Standby serale" },
  { key: "display_sleep.enabled", label: "Standby serale", type: "bool" },
  { key: "display_sleep.start", label: "Inizio standby", type: "time", step: 15 },
  { key: "display_sleep.end", label: "Fine standby", type: "time", step: 15 },
  { key: "display_sleep.brightness_percent", label: "Luminosità in standby (%)", type: "int", step: 5, min: 0, max: 50 },
  { key: "display_sleep.resleep_minutes", label: "Torna in standby dopo (minuti)", type: "int", step: 1, min: 1, max: 30 },
  { group: "Attenuazione notturna" },
  { key: "display.night_mode.enabled", label: "Attenuazione notturna", type: "bool" },
  { key: "display.night_mode.start", label: "Inizio attenuazione", type: "time", step: 15 },
  { key: "display.night_mode.end", label: "Fine attenuazione", type: "time", step: 15 },
  { key: "display.night_mode.dim_percent", label: "Intensità attenuazione (%)", type: "int", step: 4, min: 0, max: 60 },
  { group: "Generale" },
  { key: "display.auto_home_seconds", label: "Ritorno alla home (secondi, 0 = mai)", type: "int", step: 30, min: 0, max: 600 },
  { key: "display.show_italian_holidays", label: "Festività italiane in calendario", type: "bool" },
];
let settings = null;
let places = {};

function shiftTime(value, deltaMinutes) {
  const [h, m] = String(value || "00:00").split(":").map(Number);
  const total = ((h * 60 + m + deltaMinutes) % 1440 + 1440) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

async function saveSetting(key, value) {
  $("#config-status").textContent = "Salvo…";
  try {
    const res = await fetch("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [key]: value }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Salvataggio non riuscito");
    settings = data.settings;
    $("#config-status").textContent = "Salvato ✓";
    renderConfig();
    loadState();
  } catch (err) {
    $("#config-status").textContent = `Errore: ${err.message}`;
  }
}

function renderConfig() {
  const list = $("#config-list");
  if (!settings) { list.innerHTML = '<p class="empty">Caricamento…</p>'; return; }
  list.innerHTML = "";
  const themeDef = CONFIG_DEFS.find((d) => d.key === "display.theme");
  if (themeDef) {
    const h = document.createElement("h2");
    h.className = "config-group"; h.textContent = "Aspetto";
    list.appendChild(h);
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = themeDef.label; row.appendChild(label);
    const group = document.createElement("div");
    group.className = "config-choice";
    for (const [optionValue, optionLabel] of themeDef.options) {
      const btn = document.createElement("button"); btn.type = "button";
      btn.className = "toggle" + (settings[themeDef.key] === optionValue ? " on" : "");
      btn.textContent = optionLabel;
      btn.addEventListener("click", () => {
        if (settings[themeDef.key] !== optionValue) {
          saveSetting(themeDef.key, optionValue);
        }
      });
      group.appendChild(btn);
    }
    row.appendChild(group);
    list.appendChild(row);
    const brightDef = CONFIG_DEFS.find(
      (d) => d.key === "display.brightness_percent");
    if (brightDef) {
      const brow = document.createElement("div"); brow.className = "config-row";
      const blabel = document.createElement("span");
      blabel.className = "config-label"; blabel.textContent = brightDef.label;
      brow.appendChild(blabel);
      const bvalue = settings[brightDef.key] ?? 100;
      const minus = document.createElement("button"); minus.type = "button";
      minus.textContent = "−";
      minus.setAttribute("aria-label", "Diminuisci luminosità");
      const val = document.createElement("span"); val.className = "config-value";
      val.textContent = bvalue;
      const plus = document.createElement("button"); plus.type = "button";
      plus.textContent = "+";
      plus.setAttribute("aria-label", "Aumenta luminosità");
      const change = (dir) => {
        const next = Math.min(brightDef.max,
                              Math.max(brightDef.min, bvalue + dir * brightDef.step));
        if (next !== bvalue) saveSetting(brightDef.key, next);
      };
      minus.addEventListener("click", () => change(-1));
      plus.addEventListener("click", () => change(1));
      brow.append(minus, val, plus);
      list.appendChild(brow);
    }

    // Scorrimento automatico pagine, sotto Aspetto.
    const slideRow = document.createElement("div"); slideRow.className = "config-row";
    const slideLabel = document.createElement("span"); slideLabel.className = "config-label";
    slideLabel.textContent = "Scorrimento automatico pagine"; slideRow.appendChild(slideLabel);
    const slideBtn = document.createElement("button"); slideBtn.type = "button";
    const slideOn = !!settings["display.auto_slide_enabled"];
    slideBtn.className = "toggle" + (slideOn ? " on" : "");
    slideBtn.textContent = slideOn ? "Attivo" : "Spento";
    slideBtn.addEventListener("click", () =>
      saveSetting("display.auto_slide_enabled", !slideOn));
    slideRow.appendChild(slideBtn);
    list.appendChild(slideRow);
    const secsRow = document.createElement("div"); secsRow.className = "config-row";
    const secsLabel = document.createElement("span"); secsLabel.className = "config-label";
    secsLabel.textContent = "Tempo di transizione (secondi)"; secsRow.appendChild(secsLabel);
    const secsValue = settings["display.auto_slide_seconds"] ?? 15;
    const secsMinus = document.createElement("button"); secsMinus.type = "button";
    secsMinus.textContent = "−";
    secsMinus.setAttribute("aria-label", "Diminuisci tempo di transizione");
    const secsVal = document.createElement("span"); secsVal.className = "config-value";
    secsVal.textContent = secsValue;
    const secsPlus = document.createElement("button"); secsPlus.type = "button";
    secsPlus.textContent = "+";
    secsPlus.setAttribute("aria-label", "Aumenta tempo di transizione");
    const changeSecs = (dir) => {
      const next = Math.min(120, Math.max(5, secsValue + dir * 5));
      if (next !== secsValue) saveSetting("display.auto_slide_seconds", next);
    };
    secsMinus.addEventListener("click", () => changeSecs(-1));
    secsPlus.addEventListener("click", () => changeSecs(1));
    secsRow.append(secsMinus, secsVal, secsPlus);
    list.appendChild(secsRow);
  }

  const backupTitle = document.createElement("h2");
  backupTitle.className = "config-group"; backupTitle.textContent = "Salvataggio impostazioni";
  list.appendChild(backupTitle);
  const backupNote = document.createElement("div");
  backupNote.className = "config-check-result";
  backupNote.textContent = "Il backup resta solo su questo Raspberry, senza chiavi né coordinate precise: la chiave TomTom, se presente, andrà reinserita. Non va mai messo su GitHub o repository pubblici.";
  list.appendChild(backupNote);
  const backupRow = document.createElement("div"); backupRow.className = "config-row";
  const backupLabel = document.createElement("span"); backupLabel.className = "config-label";
  backupLabel.textContent = "Configurazione"; backupRow.appendChild(backupLabel);
  const backupResult = document.createElement("div"); backupResult.className = "config-check-result";
  for (const [label, path] of [["Salva configurazione", "/api/backup/save"], ["Ripristina", "/api/backup/restore"]]) {
    const b = document.createElement("button"); b.type = "button"; b.className = "toggle";
    b.textContent = label;
    b.addEventListener("click", async () => {
      b.disabled = true; backupResult.textContent = "Un momento…";
      try {
        const data = await (await fetch(path, { method: "POST" })).json();
        backupResult.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
        if (data.ok && path.endsWith("restore")) { await loadSettings(); loadState(); }
      } catch { backupResult.textContent = "✗ Operazione non riuscita: dashboard non raggiungibile."; }
      b.disabled = false;
    });
    backupRow.appendChild(b);
  }
  list.append(backupRow, backupResult);
  const checksTitle = document.createElement("h2");
  checksTitle.className = "config-group"; checksTitle.textContent = "Verifiche";
  list.appendChild(checksTitle);
  for (const check of [
    { path: "/api/check/tomtom", label: "Chiave TomTom (traffico)" },
    { path: "/api/check/weather", label: "Meteo (Open-Meteo)" },
    { path: "/api/check/lake", label: "Livello del lago (ARPA Lombardia)" },
    { path: "/api/check/air", label: "Qualità dell'aria (Open-Meteo CAMS)" },
    { path: "/api/check/google", label: "Collegamento Google" },
    { path: "/api/check/update", label: "Aggiornamenti dashboard" },
  ]) {
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = check.label; row.appendChild(label);
    const btn = document.createElement("button"); btn.type = "button";
    btn.className = "toggle"; btn.textContent = "Verifica";
    const result = document.createElement("div"); result.className = "config-check-result";
    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    actionBtn.className = "toggle on";
    actionBtn.textContent = "Aggiorna ora";
    actionBtn.hidden = true;
    actionBtn.addEventListener("click", async () => {
      actionBtn.disabled = true;
      result.textContent = "Avvio aggiornamento…";
      const oldVersion = $("#config-status").textContent;
      try {
        const res = await fetch("/api/update/run", { method: "POST" });
        const data = await res.json();
        if (!data.ok) throw new Error(data.message || "Non avviato");
        result.textContent = "✓ " + data.message;
        // Il servizio si riavvia: aspetto che torni con versione nuova
        // e ricarico la pagina, senza chiudere la dashboard.
        const deadline = Date.now() + 90000;
        const poll = async () => {
          try {
            const r = await fetch("/api/settings", { cache: "no-store" });
            const d = await r.json();
            if (d.version && !oldVersion.includes(d.version.split(" · ")[0])) {
              location.reload();
              return;
            }
          } catch { /* servizio in riavvio */ }
          if (Date.now() < deadline) setTimeout(poll, 2000);
          else result.textContent =
            "Aggiornamento in corso da un po': se la dashboard non si " +
            "ricarica, esci con ••• e riaprila dal desktop.";
        };
        setTimeout(poll, 3000);
      } catch (err) {
        result.textContent = `✗ ${err.message}`;
        actionBtn.disabled = false;
      }
    });
    btn.addEventListener("click", async () => {
      btn.textContent = "Verifico…"; result.textContent = "";
      actionBtn.hidden = true;
      try {
        const res = await fetch(check.path, { method: "POST" });
        const data = await res.json();
        result.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
        if (check.path === "/api/check/update" && data.available) {
          actionBtn.hidden = false;
        }
      } catch {
        result.textContent = "✗ Verifica non riuscita: dashboard non raggiungibile.";
      }
      btn.textContent = "Verifica";
    });
    row.appendChild(btn);
    list.append(row, result, actionBtn);
  }
  const placesTitle = document.createElement("h2");
  placesTitle.className = "config-group"; placesTitle.textContent = "Luoghi";
  list.appendChild(placesTitle);
  for (const place of [
    { which: "from", label: "Partenza (lavoro)" },
    { which: "to", label: "Arrivo (casa)" },
    { which: "weather", label: "Meteo home" },
  ]) {
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = `${place.label}: ${places[place.which] || "—"}`;
    const btn = document.createElement("button"); btn.type = "button";
    btn.className = "toggle"; btn.textContent = "Cambia";
    btn.addEventListener("click", () => openPlaceEditor(place));
    row.append(label, btn);
    list.appendChild(row);
  }
  for (const def of CONFIG_DEFS) {
    if (def.key === "display.theme" || def.key === "display.brightness_percent" || def.key === "display.auto_slide_enabled" || def.key === "display.auto_slide_seconds" || def.group === "Aspetto") continue;
    if (def.group) {
      const h = document.createElement("h2");
      h.className = "config-group"; h.textContent = def.group;
      list.appendChild(h); continue;
    }
    const row = document.createElement("div"); row.className = "config-row";
    const label = document.createElement("span"); label.className = "config-label";
    label.textContent = def.label; row.appendChild(label);
    const value = settings[def.key];
    if (def.type === "choice") {
      const group = document.createElement("div");
      group.className = "config-choice";
      for (const [optionValue, optionLabel] of def.options) {
        const btn = document.createElement("button"); btn.type = "button";
        btn.className = "toggle" + (value === optionValue ? " on" : "");
        btn.textContent = optionLabel;
        btn.addEventListener("click", () => {
          if (value !== optionValue) saveSetting(def.key, optionValue);
        });
        group.appendChild(btn);
      }
      row.appendChild(group);
    } else if (def.type === "bool") {
      const btn = document.createElement("button"); btn.type = "button";
      btn.className = "toggle" + (value ? " on" : "");
      btn.textContent = value ? "Attivo" : "Spento";
      btn.addEventListener("click", () => saveSetting(def.key, !value));
      row.appendChild(btn);
    } else {
      const minus = document.createElement("button"); minus.type = "button";
      minus.textContent = "−"; minus.setAttribute("aria-label", `Diminuisci ${def.label}`);
      const val = document.createElement("span"); val.className = "config-value";
      val.textContent = value;
      const plus = document.createElement("button"); plus.type = "button";
      plus.textContent = "+"; plus.setAttribute("aria-label", `Aumenta ${def.label}`);
      const change = (dir) => {
        const next = def.type === "time"
          ? shiftTime(value, dir * def.step)
          : Math.min(def.max, Math.max(def.min, value + dir * def.step));
        if (next !== value) saveSetting(def.key, next);
      };
      minus.addEventListener("click", () => change(-1));
      plus.addEventListener("click", () => change(1));
      row.append(minus, val, plus);
    }
    list.appendChild(row);
  }
}

async function loadSettings() {
  try {
    const res = await fetch("/api/settings");
    const data = await res.json();
    settings = data.settings;
    places = data.places || {};
    if (data.version) {
      $("#config-status").textContent = `Versione ${data.version}`;
    }
  } catch { settings = null; }
  renderConfig();
}
loadSettings();

/* Pulsanti ▲▼: scorrono la lista della pagina corrente.
   Tocco singolo = un passo; tenendo premuto scorre in continuo. */
function currentScroller() {
  if (page === 1) return $("#next-days");
  if (page === 2) return $("#task-list");
  if (page === 3) return $("#config-list");
  return null;
}
function bindScrollButton(id, delta) {
  const btn = $(id);
  let timer = null;
  const step = () => currentScroller()?.scrollBy({ top: delta, behavior: "smooth" });
  btn.addEventListener("pointerdown", (e) => {
    e.preventDefault(); step();
    timer = setInterval(step, 350);
  });
  for (const ev of ["pointerup", "pointerleave", "pointercancel"]) {
    btn.addEventListener(ev, () => clearInterval(timer));
  }
}
bindScrollButton("#scroll-up", -260);
bindScrollButton("#scroll-down", 260);

/* Scorrimento trascinando il dito, implementato a mano: sul pannello
   touch Chromium puo' ricevere eventi "mouse" invece che touch, e in
   quel caso lo scorrimento nativo trascinando non parte. Qui il
   trascinamento verticale muove direttamente la lista. */
for (const selector of ["#next-days", "#today-events", "#task-list", "#config-list"]) {
  const el = $(selector);
  if (!el) continue;
  let drag = null;
  el.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, input, a")) return;
    drag = { y: e.clientY, top: el.scrollTop, moved: false };
  });
  el.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dy = e.clientY - drag.y;
    if (Math.abs(dy) > 6) drag.moved = true;
    if (drag.moved) el.scrollTop = drag.top - dy;
  });
  for (const ev of ["pointerup", "pointercancel", "pointerleave"]) {
    el.addEventListener(ev, () => { drag = null; });
  }
}

/* Cambio luogo: si scrive il nome, il Pi cerca i candidati e
   l'utente tocca quello giusto (Como, non Comore). */
let placeWhich = null;
function showPlaceKeyboard(show) {
  $("#place-keyboard").style.display = show ? "" : "none";
  $("#place-results").hidden = show;
  $("#place-search").textContent = show ? "Cerca" : "Modifica nome";
}
function openPlaceEditor(place) {
  placeWhich = place.which;
  $("#place-title").textContent = place.label;
  $("#place-input").value = places[place.which] || "";
  $("#place-result").textContent = "";
  $("#place-results").innerHTML = "";
  showPlaceKeyboard(true);
  $("#place-editor").hidden = false;
  // Niente focus automatico: in kiosk la tastiera di sistema non
  // compare per un focus da codice. Sotto c'e' la tastiera propria.
}
$("#place-cancel").addEventListener("click", () => { $("#place-editor").hidden = true; });
async function savePlace(place) {
  $("#place-result").textContent = "Salvo…";
  try {
    const res = await fetch("/api/settings/place", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ which: placeWhich, place }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Salvataggio non riuscito");
    $("#place-result").textContent = `✓ Salvato: ${data.place.name}`;
    await loadSettings();
    loadState();
    setTimeout(() => { $("#place-editor").hidden = true; }, 900);
  } catch (err) {
    $("#place-result").textContent = `✗ ${err.message}`;
  }
}
$("#place-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$("#place-results").hidden) { showPlaceKeyboard(true); return; }
  const name = $("#place-input").value.trim();
  if (!name) return;
  $("#place-result").textContent = "Cerco…";
  try {
    const res = await fetch("/api/settings/place/search", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Ricerca non riuscita");
    const box = $("#place-results");
    box.innerHTML = "";
    for (const candidate of data.candidates) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "place-result-btn";
      btn.textContent = candidate.name;
      btn.addEventListener("click", () => savePlace(candidate));
      box.appendChild(btn);
    }
    $("#place-result").textContent = "Tocca il luogo giusto:";
    showPlaceKeyboard(false);
  } catch (err) {
    $("#place-result").textContent = `✗ ${err.message}`;
  }
});


/* Tastiera a schermo per il cambio luogo: sul pannello touch la
   tastiera di sistema in modalita' kiosk non compare in modo
   affidabile, quindi la dashboard porta la sua. */
(function buildPlaceKeyboard() {
  const rows = [
    "1234567890",
    "QWERTYUIOP",
    "ASDFGHJKL",
    "ZXCVBNM",
    "ÀÈÉÌÒÙ'-",
  ];
  const keyboard = $("#place-keyboard");
  const input = $("#place-input");
  const insert = (text) => {
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    input.value = (input.value.slice(0, start) + text +
                   input.value.slice(end)).slice(0, 80);
    const pos = Math.min(start + text.length, input.value.length);
    input.focus();
    input.setSelectionRange(pos, pos);
  };
  const makeKey = (label, action, className = "") => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "place-key " + className;
    btn.textContent = label;
    btn.setAttribute("aria-label", label === "⌫" ? "Cancella" : label);
    btn.addEventListener("pointerdown", (e) => e.preventDefault());
    btn.addEventListener("click", action);
    return btn;
  };
  for (const row of rows) {
    const div = document.createElement("div");
    div.className = "place-key-row";
    for (const ch of row) div.appendChild(makeKey(ch, () => insert(ch)));
    keyboard.appendChild(div);
  }
  const bottom = document.createElement("div");
  bottom.className = "place-key-row";
  bottom.append(
    makeKey("Spazio", () => insert(" "), "wide"),
    makeKey("⌫", () => {
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? input.value.length;
      if (start !== end) {
        input.value = input.value.slice(0, start) + input.value.slice(end);
        input.focus(); input.setSelectionRange(start, start);
      } else if (start > 0) {
        input.value = input.value.slice(0, start - 1) + input.value.slice(start);
        input.focus(); input.setSelectionRange(start - 1, start - 1);
      }
    }, "wide"),
    makeKey("Cancella tutto", () => { input.value = ""; input.focus(); }, "wide"),
  );
  keyboard.appendChild(bottom);
  if (testMode === "luogo") {
    openPlaceEditor({ which: "from", label: "Partenza (lavoro)" });
  }
})();

/* Indicatore Online/Offline: controllo backend ogni 30 secondi,
   piu' reazione immediata agli eventi online/offline del browser. */
async function refreshNetStatus() {
  const el = $("#net-status");
  if (!el) return;
  try {
    const data = await (await fetch("/api/online", { cache: "no-store" })).json();
    el.className = data.online ? "online" : "offline";
    el.querySelector(".net-label").textContent = data.online ? "Online" : "Offline";
  } catch {
    el.className = "offline";
    el.querySelector(".net-label").textContent = "Offline";
  }
}
refreshNetStatus();
setInterval(refreshNetStatus, 30000);
window.addEventListener("online", refreshNetStatus);
window.addEventListener("offline", refreshNetStatus);
