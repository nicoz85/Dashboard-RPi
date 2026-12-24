# Collegare Google Calendar e Google Tasks (fase successiva)

Stato attuale: **non collegato**. La dashboard funziona con dati demo e attività locali. Questa guida descrive la procedura da fare insieme quando Nico deciderà quale account Google usare. Non serve (e non va mai comunicata) la password dell'account: l'accesso avviene con OAuth, cioè con la normale schermata di consenso di Google.

## Principi

- **Permessi minimi:** calendario in sola lettura (`calendar.events.readonly`); attività in lettura/scrittura (`tasks`) solo per poterle spuntare dal pannello. Se si preferisce la sola lettura anche per le attività, si usa `tasks.readonly` e i pulsanti di modifica vengono disattivati.
- **Più calendari:** in `config.json`, `google.calendar_ids` può essere `["all"]` (tutti i calendari visibili dell'account) oppure la lista esplicita degli ID da mostrare. Nessun calendario è scritto nel codice.
- **Segreti fuori da Git:** file delle credenziali OAuth e token stanno in `~/.config/dashboard-rpi/` sul Pi, con permessi ristretti. Il repository contiene solo codice e valori di esempio.
- **Revocabile:** l'accesso si può togliere in qualsiasi momento da [myaccount.google.com/permissions](https://myaccount.google.com/permissions); la dashboard tornerebbe a mostrare liste vuote senza rompersi.

## Procedura prevista

1. **Progetto Google Cloud** (una tantum, dal PC): creare un progetto, abilitare *Google Calendar API* e *Google Tasks API*, configurare la schermata di consenso OAuth come app personale e creare credenziali di tipo **Desktop app**. Scaricare il JSON delle credenziali.
2. **Copia sul Pi:** salvare quel file come `~/.config/dashboard-rpi/google-client-secret.json` (mai nella cartella del repository) e impostare `chmod 600`.
3. **Primo accesso:** eseguire lo script di collegamento che verrà aggiunto in questa fase (`scripts/google-connect.py`, da scrivere quando si farà il collegamento): apre l'URL di consenso Google, Nico accede con l'account scelto e autorizza i soli permessi elencati sopra. Il token risultante viene salvato in `~/.config/dashboard-rpi/google-token.json` (`chmod 600`) e rinnovato automaticamente.
4. **Attivazione:** in `config.json` impostare `google.enabled: true`, `demo_mode: false` e scegliere `calendar_ids`. Riavviare con `systemctl --user restart dashboard-rpi`.
5. **Verifica:** la pagina Calendario mostra gli eventi reali dei calendari selezionati; la pagina Attività mostra la lista Google Tasks scelta (`google.task_list_id`, default `@default`).

## Cosa manca nel codice, volutamente

`app/google_integration.py` definisce già permessi, percorsi, stato di connessione e la normalizzazione degli eventi/attività Google nel formato usato dall'interfaccia (con test). Manca la chiamata vera alle API e lo script di primo accesso: si scrivono nella fase di collegamento, quando l'account è deciso, per non introdurre dipendenze o credenziali finte prima del tempo. Finché `google.enabled` è `false`, nessuna chiamata a Google viene fatta.

## Nota sulle dipendenze

Le librerie ufficiali Google per Python (`google-api-python-client`, `google-auth-oauthlib`) non sono nella libreria standard. In fase di collegamento si valuterà insieme: installarle sul Pi con `apt`/`pip` in un ambiente dedicato, oppure chiamare le API REST con la sola libreria standard per mantenere l'installazione attuale a zero dipendenze. La seconda strada è fattibile (OAuth con refresh token + richieste HTTPS) e coerente con la leggerezza del progetto; la decisione resta aperta e reversibile.
