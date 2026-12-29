# Server SIP per telefoni Cisco 7940/7960

Un programma Python in un solo file, con interfaccia grafica, che trasforma un PC in un piccolo centralino telefonico per casa o ufficio per i vecchi **telefoni IP Cisco 7940G / 7960G con firmware SIP**. Niente Asterisk né altri programmi: basta questo script.

> 🇬🇧 English documentation: [README.md](README.md)

## Cosa contiene

| Servizio | A cosa serve |
|---|---|
| **Server TFTP** | Distribuisce firmware e configurazione; i telefoni si configurano da soli |
| **Server SIP (registrar / proxy)** | Interni, chiamate tra telefoni, attesa, segreteria, relay audio RTP |
| **Server SNTP** | Ora esatta sul display del telefono |
| **Server HTTP** | Servizi XML (rubrica, meteo, notizie), immagine a riposo, logo della schermata iniziale |
| **Interfaccia Tk** | Gestione di telefoni, suonerie, logo, interfono, sveglie, linea esterna, log |

## Funzioni

- Assegnazione automatica dell'interno ai telefoni nuovi (o manuale, tramite MAC)
- Chiamate tra interni, attesa con musica, relay audio (anche per i client Tailscale)
- **Segreteria telefonica** (tasto Messages e spia dei messaggi)
- **Linee informative** lette da una voce sintetica: elenco interni, notizie (RSS), meteo, ora e data, musica
- **Sveglie** e annunci "chiama tutti" con sintesi vocale (voce di Windows oppure [Piper](https://github.com/rhasspy/piper))
- **Interfono** (`7` + interno): il telefono chiamato risponde in vivavoce, su una *linea 2* dedicata, così le chiamate normali sulla linea 1 continuano a squillare
- **Annuncio a tutti i telefoni** (componi `700`): un jingle (a scelta, o un tuo file) e poi la tua voce su tutti gli altri telefoni
- **Linea esterna SIP** (scheda "Linea esterna"): si registra a un provider SIP e si chiama con `9` + numero; le chiamate in arrivo vanno a un interno scelto o alla segreteria
- **Telefono nel programma** (come MicroSIP): il PC con le cuffie diventa l'interno `110`
- **Suonerie**, **sfondi**, **immagine a riposo** e **logo** della schermata iniziale (al posto del logo Cisco) personalizzati
- Riavvio da remoto dei telefoni (check-sync SIP), log diagnostico, `crash.log`
- Più case collegate tra loro con Tailscale (scheda "Altra casa")

## Requisiti

- Python 3.9 o successivo con Tk (incluso nell'installer di Windows da python.org; su Debian/Ubuntu: `sudo apt install python3-tk`)
- Facoltativo: `pip install -r requirements.txt` (Pillow, numpy, sounddevice, piper-tts)
- Uno o più telefoni Cisco 7940G o 7960G e un'**immagine del firmware SIP** (per esempio `P0S3-8-12-00`). Il firmware è di proprietà di Cisco e **non è incluso** in questo repository
- Telefoni e PC sulla stessa rete locale
- Permessi di amministratore (Windows) o `sudo` (Linux): il TFTP usa la porta UDP 69 e l'SNTP la UDP 123

## Avvio rapido

1. Scarica `cisco_voip_gui.py` (e, se vuoi, `requirements.txt`).
2. Crea una cartella `tftp` accanto allo script e copia dentro i file del firmware SIP (oppure usa la scheda **Firmware**).
3. Avvialo come amministratore:
   - Windows (PowerShell come amministratore): `python cisco_voip_gui.py`
   - Linux: `sudo python3 cisco_voip_gui.py`
4. Controlla l'IP del server mostrato in alto e premi **Avvia server**.
5. Indica il PC al telefono: sul telefono *Impostazioni → Configurazione di rete → Server TFTP* (oppure opzione DHCP 66) = IP del PC, poi riavvia il telefono.
6. Il telefono compare nella scheda **Telefoni** con un interno automatico (101, 102…). Cambia nome con *Modifica*.
7. Consenti Python nel firewall quando Windows lo chiede (UDP 69, 123, 5060, TCP 8080).

Riga di comando e modalità in background: `python cisco_voip_gui.py --help` (per esempio `--headless`).

### Eseguibile per Windows

Esegui `build_exe.bat` accanto allo script: installa PyInstaller, crea `CiscoVoIP.exe` e un collegamento sul Desktop.

## Numeri (valori predefiniti, tutti modificabili)

| Numero | Azione |
|---|---|
| `101`, `102`… | interni dei telefoni |
| `7` + interno, per esempio `7102` | interfono (risposta automatica sulla linea 2 del telefono) |
| `700` | annuncio a tutti i telefoni, con jingle |
| `0` | legge l'elenco degli interni |
| `90` | segreteria (tasto Messages) |
| `81` / `82` / `83` / `84` | notizie / meteo / ora / musica |
| `9` + numero | chiamata esterna tramite la linea SIP |
| `110` | il telefono nel programma, sul PC |

### Configurare l'interfono (linea 2)

Il 7940 ha una sola impostazione di risposta automatica **per linea**, non per chiamata. Per questo l'interfono usa una linea tutta sua:

1. Il programma registra la *linea 2* di ogni telefono come `7`+interno (per esempio `7102`, con nome "Interfono"). Nella scheda **Telefoni** scegli *Linea 2 = Interfono*.
2. Riavvia i telefoni (pulsante **Riavvia tutti**) perché leggano la nuova configurazione.
3. Su ogni telefono: *Impostazioni → Call Preferences → Auto Answer*: **spento per la linea 1, acceso per la linea 2**.
4. Se il telefono risponde ma non senti niente dall'altoparlante, spegni il tasto **Headset** e appoggia bene la cornetta.

## Sicurezza

È pensato per una rete locale fidata, **non per Internet**:

- Il server SIP accetta le registrazioni senza autenticazione.
- La password della linea esterna è salvata in chiaro in `config.json`.
- Le password dei telefoni e i file di configurazione passano in chiaro su TFTP.

Non esporre mai le porte 69, 123, 5060 o 8080 su Internet. Non pubblicare mai `config.json` (è già nel `.gitignore`).

## Stato e limiti noti

- Sviluppato e provato con Cisco 7940G, firmware SIP 8.12.
- Il 7960 dovrebbe comportarsi allo stesso modo, ma non è stato provato.
- La linea esterna è stata provata con un provider simulato, non con uno vero.
- Il telefono nel programma richiede `sounddevice` e funziona meglio con le cuffie (non c'è cancellazione d'eco).
- Il 7940 non può mostrare messaggi di testo inviati dal server: non esiste la messaggistica tra telefoni.
- Il nome esatto del parametro di risposta automatica per linea nel file di configurazione non è documentato: se l'impostazione del programma non ha effetto, attiva Auto Answer dal menu del telefono.
- Il cambio del logo della schermata iniziale richiede il riavvio del telefono, perché lo legge solo all'accensione.

## Se qualcosa non va

- Apri la scheda **Log** e cerca le righe del tuo telefono: `REGISTRATO`, `RIFIUTATA` (con il codice SIP) e `RIAVVIO`.
- Se il programma si chiude da solo, `crash.log` accanto allo script contiene il motivo.
- Il telefono non scarica il firmware: prova la *Modalità classica 7940* nella scheda **Telefoni** e riavvia.

## Avvertenze

Il progetto non è affiliato, approvato né supportato da Cisco Systems. "Cisco" è un marchio di Cisco Systems, Inc. Le immagini del firmware non sono distribuite qui. Uso a proprio rischio.

## Licenza

[MIT](LICENSE)
