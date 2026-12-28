# Dashboard RPi

Una dashboard da scrivania calma e essenziale per un **Raspberry Pi 3 con pannello touch originale da 7"** (800×480), da tenere sotto il monitor, davanti alla tastiera.

Tre pagine, si cambia con uno swipe o toccando la navigazione in basso:

1. **Home** — orologio grande, data, meteo di Como, prossimi impegni e attività principali.
2. **Calendario** — agenda di oggi e dei prossimi giorni, festività nazionali italiane incluse (calcolate in locale, Pasqua e Pasquetta comprese, senza bisogno del calendario festività di Google; in più Sant'Abbondio (31 agosto, patrono di Como) e Sant'Ambrogio (7 dicembre, patrono di Milano), modificabili in configurazione). Se sono collegati più calendari, in alto compaiono i pulsanti **Tutti** e uno per ciascun calendario — festività comprese: toccandone uno si vede solo quel calendario (anche nei "Prossimi impegni" della home), e la scelta resta salvata sul dispositivo.
3. **Attività** — lista da fare, con aggiunta, spunta ed eliminazione dal touch.

Nei giorni lavorativi alle **19:00** compare il popup **“È ora di uscire”**: meteo di Cerro Maggiore e Como, pioggia prevista nelle due ore successive, vento, nebbia o brina se presenti, e — solo se è disponibile il tempo effettivo col traffico in tempo reale (TomTom, chiave gratuita nel `config.json` locale) — tempo di percorrenza IPG Photonics → Como e orario di arrivo stimato; senza chiave non viene mostrato nessun tempo, perché un valore teorico o fisso non aiuta a decidere. Se la chiave c'è ma TomTom non risponde, il popup lo dichiara in chiaro (chiave non valida, limite raggiunto, connessione non riuscita), mai codici o messaggi strani. La chiave si imposta con `python3 scripts/set-tomtom-key.py`, che la prova prima di salvarla nel `config.json` locale. Niente frasi motivazionali, solo fatti. Si può uscire oppure rimandare due volte di 15 minuti (niente campi da scrivere: sul pannello non c'è tastiera). Nei weekend e nelle festività il popup non compare. Dalle **20:00** il pannello va in standby (schermata nera e retroilluminazione al minimo dove possibile) e si riaccende toccandolo; se è ancora sera, dopo 5 minuti torna in standby da solo, fino alle 07:00.

La grafica è ispirata all'e-ink: fondo grigio carta opaco, mai bianco luminoso, inchiostro morbido, filetti sottili, tipografia grande, un solo accento verde spento. Niente gradienti, ombre o animazioni continue: deve stare tra monitor e tastiera senza illuminare la scrivania o dare fastidio. Dalle 21:30 passa da sola a una modalità notte ancora più attenuata.

Se il programma sul Raspberry non risponde compare l'avviso generale
**Dashboard non risponde**: schermata intera se nessun dato è mai
arrivato, banner discreto in alto se a schermo ci sono dati
precedenti. Riprova da sola ogni 15 secondi oppure subito con
**Riprova ora**; Config e i tre puntini (manutenzione, uscita al
desktop) restano accessibili anche in errore.

> Per ora calendario e attività mostrano **dati demo** (etichettati come tali), mentre il meteo è reale. Il collegamento a Google Calendar e Google Tasks è una fase successiva, già predisposta ma non ancora attiva: vedi [docs/google-setup.md](docs/google-setup.md).
>
> Le istruzioni complete e semplici per installare la dashboard sul Raspberry Pi sono anche nel file di testo [INSTALLAZIONE.txt](INSTALLAZIONE.txt).

## Come è fatta

- **Backend:** Python 3, solo libreria standard. Nessun pacchetto da installare.
- **Frontend:** HTML/CSS/JavaScript senza framework né build, mostrato da Chromium a tutto schermo (kiosk).
- **Meteo:** [Open-Meteo](https://open-meteo.com/), gratuito e senza chiave API, con cache locale.
- **Attività:** salvate sul Pi in `data/tasks.json` (mai su GitHub).
- Il backend ascolta solo su `127.0.0.1`: la dashboard non è esposta alla rete di casa.

Dettagli e motivazioni in [docs/architettura.md](docs/architettura.md). Ogni parte è separata e sostituibile: aspetto, sorgente calendario, attività locali o Google, orari della modalità notte.

## Anteprima sul PC

Serve solo Python 3.9 o successivo:

```bash
git clone https://github.com/nicoz85/Dashboard-RPi.git
cd Dashboard-RPi
chmod +x scripts/*.sh
./scripts/run.sh
```

Poi apri <http://127.0.0.1:8765> nel browser. Per simulare il pannello, ridimensiona la finestra a 800×480. Le frecce ← → cambiano pagina.

## Installazione sul Raspberry Pi

Prerequisiti: Raspberry Pi OS recente con interfaccia grafica, connesso alla rete, Chromium installato (di solito c'è già; altrimenti `sudo apt update && sudo apt install -y chromium-browser`), alimentatore 5V da almeno 2,5A per Pi 3 + pannello touch, accesso automatico al desktop consigliato. Le istruzioni complete, requisiti minimi inclusi, sono in [INSTALLAZIONE.txt](INSTALLAZIONE.txt).

> **Schermo ribaltato?** Con il pannello touch originale da 7" montato nella sua cornice l'immagine è spesso capovolta: è normale. Si ruota di 180° (immagine + touch) da *Preferences → Screen Configuration* (tasto destro su DSI-1 → *Orientation → Inverted*), oppure da terminale come spiegato in [INSTALLAZIONE.txt](INSTALLAZIONE.txt). Usare un solo metodo dei due, altrimenti le rotazioni si annullano. `lcd_rotate`/`display_rotate` in `config.txt` sulle versioni recenti di Raspberry Pi OS non funzionano più.

Apri un terminale sul Pi e dai questi comandi, uno alla volta:

```bash
cd ~
git clone https://github.com/nicoz85/Dashboard-RPi.git
cd Dashboard-RPi
chmod +x scripts/*.sh
./scripts/install.sh
sudo reboot
```

Lo script di installazione:

- crea `config.json` dai valori di esempio (Como, fuso `Europe/Rome`, dati demo) senza mai sovrascriverlo se esiste già;
- registra un servizio systemd utente (`dashboard-rpi`) che avvia il backend a ogni accensione e lo riavvia se si chiude;
- imposta l'avvio automatico di Chromium a tutto schermo al login grafico (funziona sia con il nuovo ambiente labwc/Wayland sia con X11).

Dopo il riavvio la dashboard compare a tutto schermo. Per uscire dal kiosk senza tastiera: tocca **•••** nella barra in basso, poi **Esci al desktop**. Con una tastiera collegata funziona anche `Alt+F4`.

Consiglio pratico: in `sudo raspi-config` → *Display Options* disattiva lo spegnimento schermo (screen blanking), così la dashboard resta sempre visibile.

## Aggiornare

Dal touch, senza tastiera: **••• → Verifica repository → Aggiorna e
riavvia** (oppure Config → Verifiche → Aggiornamenti dashboard →
Aggiorna ora). Le fasi Scarico da GitHub / Riavvio servizio / Aspetto
che torni, i secondi trascorsi, l'esito e le ultime righe di
`data/update.log` si vedono a schermo, senza attesa muta: scarico con
timeout di 60 secondi, attesa totale 180 secondi, pulsante che si
riabilita in caso di errore. Lo script gira fuori dal servizio
(`systemd-run --user` o processo distaccato), così il riavvio non può
ucciderlo, e il successo è dichiarato solo quando `/api/health`
risponde con la nuova versione. Fase ed esito stanno anche in
`data/update-status.json`.

Prima installazione di questa correzione: se sul Pi gira il codice
precedente, aggiorna una volta dal desktop con **Aggiorna Dashboard**;
dal successivo in poi tutto dai tre puntini.

In alternativa, da terminale:

```bash
bash scripts/update.sh
```

Scarica l'ultima versione (`git pull --ff-only`, quindi senza mai forzare o perdere modifiche) e riavvia il servizio. Configurazione e attività locali non vengono toccate: sono escluse da Git.

## Configurazione

Le impostazioni stanno in `config.json` (copia di `config.example.json`, esclusa da Git). Le più utili:

| Chiave | Significato |
|---|---|
| `location_name`, `latitude`, `longitude` | Luogo del meteo (default: Como) |
| `timezone` | Fuso orario (default: `Europe/Rome`) |
| `demo_mode` | `true` mostra eventi demo; mettilo a `false` quando colleghi Google |
| `refresh.weather_minutes` | Ogni quanto aggiornare il meteo (default 30) |
| `display.auto_home_seconds` | Ritorno automatico alla home dopo inattività (default 120, `0` = mai) |
| `display.local_holidays` | Festività locali aggiuntive, una per riga con `month`, `day` e `name` (default: Sant'Abbondio 31/8 e Sant'Ambrogio 7/12) |
| `display.show_italian_holidays` | `true` mostra le festività italiane calcolate in locale (default); mettilo a `false` se usi già il calendario festività di Google, per non vederle doppie |
| `display.night_mode` | Orari e intensità della modalità notte |
| `leave_reminder` | Avviso uscita: `time` (default `19:00`), `prewarn_minutes`, `days` (1=lunedì…7=domenica), `snooze_minutes`, `max_snoozes`, punti `from`/`to` del tragitto, `tomtom_api_key` per il tempo effettivo col traffico (vuota = nessun tempo mostrato). Le coordinate precise di casa vanno solo nel `config.json` locale, mai nel repository |
| `display_sleep` | Standby serale: `start` (default `20:00`), `end` (`07:00`), `resleep_minutes`, `brightness_percent` della retroilluminazione |
| `google.calendar_ids` | `["all"]` per tutti i calendari dell'account, oppure la lista degli ID da mostrare |

Dopo una modifica: `systemctl --user restart dashboard-rpi`.

## Google Calendar e Tasks (fase successiva)

Non ancora collegati. La predisposizione è pronta: permessi minimi (calendario in sola lettura, attività modificabili dalla dashboard), supporto a più calendari o a tutti, token salvato sul Pi fuori dal repository. La procedura completa, da fare insieme quando decidi l'account da usare, è in [docs/google-setup.md](docs/google-setup.md). **Non mettere mai password, chiavi o token nel repository.**

## Problemi comuni

- **Schermo nero o desktop invece della dashboard:** controlla che il servizio giri con `systemctl --user status dashboard-rpi` e che Chromium sia installato. Poi rilancia `./scripts/install.sh` (è sicuro ripeterlo).
- **La pagina non si carica:** verifica `curl http://127.0.0.1:8765/api/health` sul Pi; se non risponde, guarda `journalctl --user -u dashboard-rpi -n 50`.
- **Meteo non disponibile:** manca la rete o Open-Meteo non risponde; la dashboard continua a funzionare e riprova da sola. Se c'è un dato precedente lo mostra come "non aggiornato".
- **Ora sbagliata:** imposta fuso e ora del Pi con `sudo raspi-config` → *Localisation Options*; la dashboard usa comunque il fuso in `config.json` per la visualizzazione.
- **Aggiornamento bloccato o esito incerto:** apri i tre puntini: esito dell'ultimo aggiornamento e ultime righe del registro (`data/update.log`) sono lì, anche dopo un aggiornamento dal desktop. Se `update.sh` segnala modifiche locali, non forzare: è la protezione che evita di perdere qualcosa. Chiedi aiuto prima di usare comandi distruttivi.

## Privacy e sicurezza

- Nessun dato personale nel repository: gli eventi e le attività demo sono inventati.
- `config.json`, `data/` e qualsiasi credenziale Google sono in `.gitignore`.
- Il backend è raggiungibile solo dal Pi stesso (`127.0.0.1`).
- Le chiamate esterne attuali sono il meteo a Open-Meteo e, solo con chiave TomTom configurata, il percorso col traffico a TomTom, con le coordinate configurate per meteo e tragitto.

## Sviluppo

```bash
python3 -m unittest discover -s tests -v   # test
./scripts/run.sh                            # anteprima locale
```

Per provare popup e standby nell'anteprima PC senza aspettare le 19:00 o le 20:00: apri `http://127.0.0.1:8765/?prova=uscita` oppure `http://127.0.0.1:8765/?prova=standby` (tocca/clicca per riaccendere).

Struttura: `app/` backend Python, `static/` interfaccia, `scripts/` installazione/aggiornamento/kiosk, `docs/` architettura e guida Google, `tests/` test automatici.

Licenza: da decidere prima di eventuali riusi pubblici; finché non c'è un file `LICENSE`, valgono le regole standard sul diritto d'autore.


Niente avvio automatico: la dashboard si lancia dal collegamento sul desktop, cosi' sullo stesso Raspberry si puo' scegliere quale aprire.
