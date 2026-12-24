# Architettura — scelte reversibili

Obiettivo: una dashboard fissa, calma e leggibile su Raspberry Pi 3 con pannello touch originale da 7" (800×480), senza trasformare il Pi in un progetto da mantenere ogni settimana.

## Scelta attuale

- **Backend:** Python 3, solo libreria standard. Nessun pacchetto da installare, nessuna compilazione.
- **Frontend:** HTML/CSS/JavaScript vanilla, nessun framework e nessuna build. Chromium in modalità kiosk mostra la pagina a tutto schermo.
- **Dati locali:** attività salvate in `data/tasks.json` sul Pi; configurazione in `config.json`. Entrambi esclusi da Git.
- **Meteo:** Open-Meteo, senza chiave API, con cache per non interrogare la rete di continuo.
- **Google (fase successiva):** Calendar in sola lettura e Tasks, con OAuth sul Pi e token fuori dal repository. Finché non viene collegato, la dashboard usa dati demo chiaramente etichettati oppure liste vuote: non finge una connessione inesistente.

## Perché non un'app nativa o un framework

Sul Pi 3 il costo principale è Chromium, ma una singola pagina statica molto leggera resta gestibile e rende semplici grafica, touch e anteprima sul PC. Un framework JavaScript o un backend con dipendenze aggiungerebbe aggiornamenti e punti di rottura senza benefici visibili su tre pagine fisse. Se Chromium si rivelasse troppo lento sul suo esemplare, la stessa API locale potrebbe alimentare in futuro un'interfaccia nativa: per questo backend e frontend sono separati.

## Moduli facili da cambiare

| Parte | File | Cosa si può cambiare senza toccare il resto |
|---|---|---|
| Aspetto e layout | `static/style.css` | palette, tipografia, densità, modalità notte |
| Pagine e navigazione | `static/index.html`, `static/app.js` | ordine pagine, swipe, ritorno automatico alla home |
| Meteo | `app/weather.py` | fornitore meteo e interpretazione dei codici |
| Calendario demo/Google | `app/calendar_data.py`, `app/google_integration.py` | sorgente eventi, più calendari selezionati o tutti |
| Attività | `app/tasks.py` | locale ora; Google Tasks in seguito dietro la stessa interfaccia |
| Configurazione | `config.example.json` → `config.json` | luogo, fuso, refresh, notte, demo, calendari |
| Installazione/aggiornamento | `scripts/` | systemd, kiosk, comando di update |

## Principi visivi

Estetica ispirata all'e-ink su pannello TFT: fondo grigio carta opaco, mai bianco luminoso, inchiostro morbido, filetti sottili, molto spazio, tipografia grande, un solo accento verde spento. Niente gradienti, ombre, card pesanti o animazioni continue. La palette diurna è volutamente più scura di un normale tema chiaro perché il pannello sta tra monitor e tastiera e non deve illuminare la scrivania; la modalità notte, attiva dalle 21:30, scurisce e attenua ulteriormente.

## Flusso dati

```text
Open-Meteo ─┐
Demo/Google ├─> backend Python locale (127.0.0.1:8765) ─> Chromium kiosk 800×480
Attività ───┘        cache + file locali                    swipe / tap
```

Il backend ascolta solo in locale (`127.0.0.1`): la dashboard non viene esposta alla rete domestica.
