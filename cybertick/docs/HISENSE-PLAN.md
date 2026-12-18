# Lavatrice e asciugatrice Hisense in Home Assistant (13 nov 2026)

Solo ricerca e letture: niente installato, HA non toccato.

## Verdetto
Fattibile, con rischio medio-basso. Le Hisense europee «smart» usano l'app **ConnectLife** (stessa app per Hisense, Gorenje, ASKO, ATAG). Per HiSmart Life/Hi-Smart AC le fonti indicano solo condizionatori vecchi; «Hisense SmartHome» non risulta. L'integrazione adatta è **oyvindwe/connectlife-ha** (community, GPL-3.0), cloud.

## Integrazioni
| Opzione | Esito |
|---|---|
| **oyvindwe/connectlife-ha** | Consigliata. Molto attiva: v0.56.0 il 6 nov 2026, v1.0.0b2 (pre-release) l'11 nov; 23 issue aperte. Supporta lavatrici (codici 025/027) e asciugatrici (030/032), con molti modelli Hisense in DEVICES.md (WF3S, WF5S, WF5I, WFSE, WD3S, WD5I, DH3S, DH5S, DHSE...). |
| Connectlife-LLC/HomeAssistantPlugin | Repo del produttore, nel catalogo Marketplace; non ho trovato elenco dispositivi né conferma sulle lavatrici. Plan B. |
| `hisense_aehw4a1` (core) | Solo condizionatori: no. |
| Matter / Home Connect / locale | Nessuno per queste macchine: no. |

## Come funziona
- **Cloud**: polling ogni 60 s (statistiche ogni 10 min). Niente controllo locale. Se internet o il cloud ConnectLife cadono, si perde lo stato.
- **Login**: email e password dell'app (salvata in HA), oppure accesso dal sito ConnectLife (Google/Apple/Facebook/Microsoft, serve My Home Assistant; testato solo con account europei, quindi ok per l'Italia). Password lunghe o con caratteri speciali possono fallire. Se ConnectLife cambia i Termini bisogna accettarli nell'app e ricaricare l'integrazione (issue #752). Non risultano problemi di 2FA.
- **Installazione**: la nostra HA è **2026.11.0** e ha già l'integrazione **Marketplace** (non HACS, non c'è custom_components): ConnectLife è già nel catalogo, si installa da Impostazioni → Marketplace (con «accetto i rischi») e riavvio. Il Marketplace dà solo le release stabili (0.56.0), serve il riavvio di HA.
- **Entità** (README + release): stato/programma/fase, porta (sulle asciugatrici il sensore era invertito, corretto in 0.56.0), sensore online, consumo giornaliero energia (kWh) e acqua (L), controlli programma/temperatura/centrifuga/asciugatura, selezione ritardo/fine ritardata su alcuni modelli. Le proprietà non mappate arrivano come sensori disattivati. **Da verificare sui nostri modelli** (non documentato nel README): tempo rimanente e fine ciclo; consumo istantaneo non risulta, solo giornaliero.
- **Comandi**: si può avviare/mettere in pausa/fermare (pulsanti Start/Pause/Stop dalla v1.0.0b1; da 0.53.0 per DH3S802BW3, via `connectlife.set_value`). L'avvio richiede «controllo remoto» attivo sulla macchina. **Non lo useremo senza OK esplicito dell'utente**; per l'avviso basta la sola lettura.

## Problemi noti
- #651: da v0.46.0 le entità di una lavatrice 025 e di una asciugatrice 030 risultano «non disponibili» (le macchine risultano offline al cloud quando sono a riposo); aperto. Workaround: opzione «Expose offline state». Questo è il rischio principale: se la macchina a riposo risulta offline, l'avviso «finito» potrebbe non arrivare.
- #673: aggiornamento firmware (009-104) ha rotto l'integrazione per un utente (clima).
- #529: errore «Command status mutex» cambiando lo stato.
- #678: pulsanti Start/Pause non disponibili su una Gorenje.
- Il modello esatto deve comparire in DEVICES.md; altrimenti usa il file predefinito e può essere incompleto.
- Aggiornamenti con modifiche non compatibili frequenti (0.56.0 e 1.0.0b1): bloccare la versione.

## Cosa vedremmo
- **Echo (cucina)**: tile in Home «Lavatrice: 1h 12 min, Risciacquo» durante il ciclo; a fine ciclo «Lavatrice finita» (tile) e una frase a voce solo se c'è qualcuno in cucina; asciugatrice analoga. Errore → tile rossa. Stesso flusso previsto per le altre idee, vedi KITCHEN-IDEAS.md §5.
- **Telegram** (bot Cybertick, gruppo CyberHouse): «Lavatrice finita (ciclo Cotone 40°, 1h 48)»; «Asciugatrice finita, svuota il filtro» opzionale; avviso se la porta resta con bucato dentro oltre N minuti (se il sensore lo permette).
- Domanda a voce: «a che punto è la lavatrice?» → stato + minuti rimasti.
- Fallback senza cloud: presa Tuya con misura di consumo sulla macchina (potenza sotto soglia per N minuti = finita), più rozzo ma locale. Nessuna presa con misura oggi in HA (0 entità power/energy).

## Cosa c'è già su cyberhub (sola lettura)
HA 2026.11.0 in Docker, integrazioni: tuya, esphome, marketplace, shopping_list, google_translate, met, ecc. Nessun HACS, nessun custom_components, nessuna entità/dispositivo Hisense o ConnectLife.

## Ore stimate (~3-4 h)
Installazione e login 0,5 h; verifica entità sui due modelli 0,5 h; automazioni di fine ciclo, tile Echo e Telegram 1,5 h; prova su un ciclo reale + modalità «offline» 0,5-1 h.

## Rischi
1. Macchina offline a riposo (#651) → avvisi mancati; da provare con un ciclo vero.
2. Dipendenza dal cloud ConnectLife (Termini, firmware, interruzioni).
3. Password nell'HA (preferire login dal sito, o un account ConnectLife secondario con dispositivi condivisi, come per Osaio).
4. Modelli non in DEVICES.md = entità incomplete.
5. Nessun comando senza OK.

## Domanda per l'utente
Vedi risposta: nome esatto dell'app, modello di lavatrice e asciugatrice, tipo di login.

## Fonti
github.com/oyvindwe/connectlife-ha (README, DEVICES.md, releases, issue #247 #529 #538 #651 #673 #678 #752); github.com/Connectlife-LLC/HomeAssistantPlugin; community.home-assistant.io (thread «Add integration for Hisense devices using ConnectLife», «Connectlife integration»); App Store ConnectLife; techprincess.it e cosedicasa.com (Hisense serie 5S/7S con ConnectLife). Reddit non raggiungibile.
