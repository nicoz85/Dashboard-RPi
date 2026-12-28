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
/* Avviso generale "Dashboard non risponde": solo se anche il
   controllo salute /api/health fallisce. Una fonte dati lenta o
   una pagina che non si disegna non dichiarano morta la dashboard:
   dati precedenti restano a schermo e si riprova ogni 15 secondi
   (il giro normale resta ogni 5 minuti). Se il programma e' vivo
   ma non e' ancora arrivato nessun dato, niente schermata d'errore:
   si riprova da soli. */
const DASHBOARD_RETRY_SECONDS = 15;
let hasLoadedState = false;
let dashboardError = false;
let dashboardErrorDismissed = location.hash === "#config";
let dashboardRetryTimer = null;
let loadStateInFlight = false;
/* Filtro calendario: "all" oppure l'ID di un solo calendario.
   La scelta resta salvata sul dispositivo (PC o Raspberry). */
let calendarFilter = "all";
try { calendarFilter = localStorage.getItem("dashboard-calendar-filter") || "all"; } catch {}

/* ---------- Aggiornamento dal touch: fasi visibili, niente attesa muta ----------
   Lo script scrive fase ed esito in data/update-status.json; qui li
   leggiamo da /api/update/status ogni secondo e mostriamo i secondi
   trascorsi. Attesa totale 180 secondi: scaduta, il pulsante torna
   attivo e l'istruzione dice esattamente cosa toccare. */
const UPDATE_TOTAL_SECONDS = 180;
const UPDATE_PHASE_LABELS = {
  starting: "Preparo l'aggiornamento",
  downloading: "Scarico da GitHub",
  restarting: "Riavvio servizio",
  waiting: "Aspetto che torni",
  success: "Aggiornamento riuscito",
  error: "Aggiornamento non riuscito",
  idle: "Nessun aggiornamento in corso",
};
let updatePolling = false;
const sleepMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function secondsText(n) { return n === 1 ? "1 secondo" : n + " secondi"; }
function renderUpdateLog(logEl, lines) {
  if (!logEl) return;
  const pre = logEl.querySelector("pre");
  if (!lines || !lines.length) { logEl.hidden = true; return; }
  if (pre) pre.textContent = lines.join("\n");
  logEl.hidden = false;
  // Ultime righe subito visibili, le precedenti scorrono col dito.
  if (pre) requestAnimationFrame(() => { pre.scrollTop = pre.scrollHeight; });
}
function updatePhaseText(status, elapsed, unreachable) {
  const label = (status && (status.label || UPDATE_PHASE_LABELS[status.phase]))
    || UPDATE_PHASE_LABELS.starting;
  let detail = (status && status.message) || "";
  if (detail.startsWith(label)) {
    detail = detail.slice(label.length).replace(/^[\s:.\u2014-]+/, "");
    if (detail) detail = detail.charAt(0).toUpperCase() + detail.slice(1);
  }
  let text = label + " \u00b7 " + secondsText(elapsed);
  if (unreachable) {
    text += " \u2014 la dashboard non risponde: \u00e8 normale durante il "
      + "riavvio, continuo a controllare.";
  } else if (detail) {
    text += " \u2014 " + detail;
  }
  return text;
}
async function fetchUpdateStatus() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 2500);
  try {
    const res = await fetch("/api/update/status",
      { cache: "no-store", signal: ctrl.signal });
    if (!res.ok) throw new Error("stato non disponibile");
    return await res.json();
  } finally { clearTimeout(timer); }
}
async function pollDashboardUpdate({ button, result, logEl }) {
  const startedAt = Date.now();
  let lastStatus = null;
  while (true) {
    const elapsed = Math.floor((Date.now() - startedAt) / 1000);
    if (elapsed >= UPDATE_TOTAL_SECONDS) break;
    let unreachable = false;
    try {
      lastStatus = await fetchUpdateStatus();
    } catch { unreachable = true; }
    const nowElapsed = Math.floor((Date.now() - startedAt) / 1000);
    if (lastStatus) renderUpdateLog(logEl, lastStatus.log_tail);
    if (!unreachable && lastStatus && lastStatus.phase === "success") {
      result.textContent = "\u2713 " + lastStatus.message
        + " Ricarico la pagina tra 4 secondi per mostrare la nuova versione.";
      await sleepMs(4000);
      location.reload();
      return;
    }
    if (!unreachable && lastStatus && lastStatus.phase === "error") {
      result.textContent = "\u2717 " + lastStatus.message
        + "\nIl pulsante di aggiornamento \u00e8 di nuovo attivo: puoi "
        + "riprovare da qui, oppure uscire al desktop e toccare "
        + "\u00abAggiorna Dashboard\u00bb.";
      button.disabled = false;
      return;
    }
    result.textContent = updatePhaseText(
      unreachable && lastStatus && lastStatus.phase !== "waiting"
        ? { phase: "waiting", label: UPDATE_PHASE_LABELS.waiting }
        : lastStatus,
      nowElapsed, unreachable);
    await sleepMs(1000);
  }
  // Scadenza: mai pulsante bloccato in silenzio.
  try {
    lastStatus = await fetchUpdateStatus();
    renderUpdateLog(logEl, lastStatus.log_tail);
  } catch { /* dashboard ancora gi\u00f9: vale l'istruzione qui sotto */ }
  const lastPhase = lastStatus
    ? (lastStatus.label || UPDATE_PHASE_LABELS[lastStatus.phase] || "sconosciuta")
    : "sconosciuta";
  result.textContent = "\u2717 Sono passati " + UPDATE_TOTAL_SECONDS
    + " secondi e non ho ancora un esito (ultima fase vista: " + lastPhase
    + "). Il pulsante \u00e8 di nuovo attivo: tocca di nuovo la verifica "
    + "degli aggiornamenti; se dice che la dashboard \u00e8 aggiornata, "
    + "chiudi e riapri Dashboard dal desktop, se segnala ancora "
    + "l'aggiornamento riprova da qui. Se la dashboard non risponde "
    + "pi\u00f9, esci al desktop e tocca \u00abAggiorna Dashboard\u00bb; "
    + "se anche cos\u00ec non torna, riavvia il Raspberry.";
  button.disabled = false;
}
async function startDashboardUpdate({ button, result, logEl }) {
  if (updatePolling) return;
  updatePolling = true;
  button.disabled = true;
  const startedAt = Date.now();
  result.textContent = updatePhaseText(
    { phase: "starting", message: "Avvio lo scarico da GitHub." }, 0, false);
  const ticker = setInterval(() => {
    result.textContent = updatePhaseText(
      { phase: "starting", message: "Avvio lo scarico da GitHub." },
      Math.floor((Date.now() - startedAt) / 1000), false);
  }, 1000);
  try {
    const data = await (await fetch("/api/update/run",
      { method: "POST" })).json();
    clearInterval(ticker);
    if (data.status) renderUpdateLog(logEl, data.status.log_tail);
    if (!data.ok) throw new Error(data.message || "Aggiornamento non avviato.");
    await pollDashboardUpdate({ button, result, logEl });
  } catch (err) {
    clearInterval(ticker);
    result.textContent = "\u2717 " + err.message
      + "\nIl pulsante \u00e8 di nuovo attivo: puoi riprovare, oppure "
      + "uscire al desktop e toccare \u00abAggiorna Dashboard\u00bb.";
    button.disabled = false;
  } finally { updatePolling = false; }
}
async function showLastUpdateStatus(result, logEl, button) {
  try {
    const status = await fetchUpdateStatus();
    renderUpdateLog(logEl, status.log_tail);
    if (!status || status.phase === "idle") return status;
    if (status.running) {
      if (!updatePolling && button) {
        updatePolling = true;
        button.disabled = true;
        pollDashboardUpdate({ button, result, logEl })
          .finally(() => { updatePolling = false; });
      }
      return status;
    }
    const mark = status.phase === "success" ? "\u2713 " : "\u2717 ";
    const when = status.elapsed_seconds != null
      ? " (durata " + secondsText(status.elapsed_seconds) + ")" : "";
    result.textContent = mark + status.message + when;
    return status;
  } catch { return null; }
}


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
  // Ultimo esito e registro sempre visibili dal touch; se un
  // aggiornamento e' in corso, riprendo a seguirne le fasi.
  if (!updatePolling) {
    showLastUpdateStatus($("#maintenance-result"),
      $("#maintenance-update-log"), $("#maintenance-update"));
  }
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
$("#maintenance-update").addEventListener("click", () => {
  startDashboardUpdate({ button: $("#maintenance-update"),
    result: $("#maintenance-result"), logEl: $("#maintenance-update-log") });
});
$("#maintenance-cancel").addEventListener("click", () => { $("#maintenance").hidden = true; });
$("#maintenance-exit").addEventListener("click", async () => {
  const btn = $("#maintenance-exit");
  btn.disabled = true; btn.textContent = "Esco…";
  try {
    const res = await fetch("/api/kiosk/exit", { method: "POST" });
    if (!res.ok) throw new Error("uscita non riuscita");
  } catch {
    btn.disabled = false; btn.textContent = "Esci al desktop";
    $("#maintenance-result").textContent =
      "✗ Uscita non riuscita: il programma sul Raspberry non " +
      "risponde. Riprova tra poco; se resta così, riavvia il Raspberry.";
  }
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
  for (const sel of ["#maintenance", "#leave-popup", "#sleep-overlay", "#place-editor", "#dashboard-error"]) {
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
function setDashboardRetryBusy(busy) {
  for (const sel of ["#dashboard-error-retry",
                     "#dashboard-error-banner-retry"]) {
    const btn = $(sel);
    if (!btn) continue;
    btn.disabled = busy;
    btn.textContent = busy ? "Riprovo…" : "Riprova ora";
  }
}
function scheduleDashboardRetry() {
  clearTimeout(dashboardRetryTimer);
  dashboardRetryTimer = setTimeout(
    () => { loadState(); }, DASHBOARD_RETRY_SECONDS * 1000);
}
function showDashboardError() {
  dashboardError = true;
  const screen = $("#dashboard-error");
  const banner = $("#dashboard-error-banner");
  if (!hasLoadedState && !dashboardErrorDismissed) {
    screen.hidden = false; banner.hidden = true;
  } else {
    // Dati precedenti (o Config aperta dall'utente): banner discreto,
    // le pagine sotto restano leggibili e toccabili.
    screen.hidden = true; banner.hidden = false;
  }
  document.body.classList.toggle(
    "dashboard-banner-visible", !banner.hidden);
  scheduleDashboardRetry();
}
function clearDashboardError() {
  dashboardError = false;
  dashboardErrorDismissed = false;
  clearTimeout(dashboardRetryTimer);
  $("#dashboard-error").hidden = true;
  $("#dashboard-error-banner").hidden = true;
  document.body.classList.remove("dashboard-banner-visible");
}
function dismissDashboardErrorScreen() {
  if (!dashboardError || hasLoadedState) return;
  dashboardErrorDismissed = true;
  $("#dashboard-error").hidden = true;
  $("#dashboard-error-banner").hidden = false;
  document.body.classList.add("dashboard-banner-visible");
}
$("#dashboard-error-retry").addEventListener("click", () => loadState());
$("#dashboard-error-banner-retry").addEventListener(
  "click", () => loadState());
$("#dashboard-error-config").addEventListener("click", () => {
  dismissDashboardErrorScreen();
  goTo(HASHES.indexOf("#config"));
  // Config non deve restare bloccata da /api/state: le impostazioni
  // si ricaricano per conto loro.
  loadSettings();
});
$("#dashboard-error-maintenance").addEventListener("click", () => {
  const maint = $("#maintenance-open");
  if (maint) maint.click();
  else $("#maintenance").hidden = false;
});

async function dashboardHealthOk() {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 2500);
  try {
    const res = await fetch("/api/health",
      { cache: "no-store", signal: ctrl.signal });
    return res.ok;
  } catch { return false; }
  finally { clearTimeout(timer); }
}
function safeRender(fn) {
  // Una pagina rotta non deve accendere il banner generale.
  try { fn(); } catch { /* le altre pagine restano vive */ }
}
async function loadState() {
  if (loadStateInFlight) return false;
  loadStateInFlight = true;
  if (dashboardError) setDashboardRetryBusy(true);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 20000);
  try {
    const response = await fetch("/api/state",
      { cache: "no-store", signal: ctrl.signal });
    if (!response.ok) throw new Error(response.status);
    const state = await response.json();
    config = state.config;
    // Backend ha risposto: banner via subito, prima dei disegni.
    hasLoadedState = true;
    clearDashboardError();
    safeRender(() => { setFormatters(config.timezone); lastMinute = ""; tickClock(); });
    safeRender(() => { $("#home-place").textContent = config.location_name; });
    safeRender(() => { $("#demo-badge").hidden = true; });
    safeRender(() => renderWeather(state.weather));
    leaveState = state.leave;
    if (state.leave?.summary) leaveSummary = state.leave.summary;
    safeRender(() => renderHomeLakeAir(state));
    safeRender(() => renderCalendar(state.calendar));
    safeRender(() => renderTasks(state.tasks));
    safeRender(applyNightMode);
    safeRender(restartAutoHome);
    safeRender(scheduleAutoSlide);
    safeRender(checkLeave);
    safeRender(checkSleep);
    return true;
  } catch {
    // Dati lenti/rotti ma programma vivo: niente banner falso.
    if (await dashboardHealthOk()) {
      clearDashboardError();
      scheduleDashboardRetry();
    } else {
      showDashboardError();
    }
    return false;
  } finally {
    clearTimeout(timer);
    loadStateInFlight = false;
    setDashboardRetryBusy(false);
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
let settingsLoadFailed = false;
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
  if (!settings) {
    if (settingsLoadFailed) {
      list.innerHTML =
        '<p class="empty">Config non raggiungibile ora: il programma ' +
        'sul Raspberry non risponde. Riprovo tra poco, oppure tocca ' +
        'Riprova ora.</p>' +
        '<button type="button" id="config-retry-settings" ' +
        'class="config-retry-btn">Riprova ora</button>';
      $("#config-retry-settings").addEventListener("click", () => {
        loadSettings(); loadState();
      });
    } else {
      list.innerHTML = '<p class="empty">Caricamento…</p>';
    }
    return;
  }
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
    const updateLog = document.createElement("div");
    updateLog.className = "update-log config-update-log";
    updateLog.hidden = true;
    updateLog.innerHTML = '<div class="update-log-title">'
      + 'Ultime righe del registro (data/update.log)</div><pre></pre>';
    actionBtn.addEventListener("click", () => {
      startDashboardUpdate({ button: actionBtn, result, logEl: updateLog });
    });
    btn.addEventListener("click", async () => {
      btn.textContent = "Verifico…"; result.textContent = "";
      actionBtn.hidden = true;
      try {
        const res = await fetch(check.path, { method: "POST" });
        const data = await res.json();
        result.textContent = (data.ok ? "✓ " : "✗ ") + data.message;
        if (check.path === "/api/check/update") {
          if (data.available) actionBtn.hidden = false;
          // Registro dell'ultimo aggiornamento anche in Config.
          try {
            const st = await fetchUpdateStatus();
            renderUpdateLog(updateLog, st.log_tail);
          } catch { /* il messaggio di verifica resta quello valido */ }
        }
      } catch {
        result.textContent = "✗ Verifica non riuscita: dashboard non raggiungibile.";
      }
      btn.textContent = "Verifica";
    });
    row.appendChild(btn);
    list.append(row, result, actionBtn, updateLog);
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
    const res = await fetch("/api/settings", { cache: "no-store" });
    if (!res.ok) throw new Error("impostazioni non disponibili");
    const data = await res.json();
    settings = data.settings;
    settingsLoadFailed = false;
    places = data.places || {};
    if (data.version) {
      $("#config-status").textContent = `Versione ${data.version}`;
    }
  } catch { settings = null; settingsLoadFailed = true; }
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

/* Puntino connessione verde/rosso in fondo alla barra pagine:
   controllo vero backend ogni 30 secondi, piu' reazione immediata
   agli eventi online/offline del browser. Nessuna scritta a schermo:
   lo stato resta in title e aria-label. */
async function refreshNetStatus() {
  const el = $("#net-status");
  if (!el) return;
  const set = (online) => {
    el.className = online ? "online" : "offline";
    el.title = online ? "Connessione internet attiva"
                      : "Connessione internet non attiva";
    el.setAttribute("aria-label", el.title);
  };
  try {
    const data = await (await fetch("/api/online", { cache: "no-store" })).json();
    set(Boolean(data.online));
  } catch {
    set(false);
  }
}
refreshNetStatus();
setInterval(refreshNetStatus, 30000);
window.addEventListener("online", refreshNetStatus);
window.addEventListener("offline", refreshNetStatus);
