# Idee per lo schermo di cucina: cosa trova utile la gente (13 nov 2026)

Solo ricerca, nessun codice o server toccato. Ricerche: ~17 (1 ogni pochi secondi), nessun dato personale nelle query.

## Limiti della ricerca (da sapere)

- **Reddit non è raggiungibile** dal motore di ricerca di questa sessione (dominio bloccato). Ho usato solo alcuni mirror pubblici che comparivano nei risultati (marcati «mirror Reddit»). Quindi r/homeassistant, r/smarthome, r/Cooking e simili NON sono stati letti direttamente.
- **Facebook non raggiunto** (gruppi e pagine richiedono login). **XDA**: trovati solo articoli che lo citano (Derek Seaman, Hackaday), non i thread.
- Fonti usate: forum ufficiale di Home Assistant (progetti «family hub», pagine casa), recensioni di famiglie su Skylight/Hearth, blog su dashboard familiari, thread su Grocy, avvisi lavatrice, freezer, camere. Quasi nessuna fonte dà **frequenze d'uso misurate**: dove scrivo «frequenza» sono dichiarazioni di singoli utenti, non statistiche.
- Sondaggi generici sugli smart speaker (vecchi, 2017-2019): meteo, domande, timer in testa; il controllo casa è l'uso meno comune ([TechSpot](https://www.techspot.com/news/69244-getting-smart-about-smart-speakers.html)). Per i display le cose più volute: orologio/timer, calendario personale, meteo/notizie.

## Cosa risulta più usato e cosa abbandonato (sintesi)

- **Usato davvero:** calendario di famiglia con un colore per persona, promemoria/riassunto del giorno, lista della spesa, timer in cucina, pulsanti a un tocco per le cose quotidiane. Una famiglia con Skylight: «io e mio marito lo usiamo ogni singolo giorno», i figli «a intermittenza» ([Blesser House](https://blesserhouse.com/our-family-tried-the-skylight-calendar-heres-what-we-loved-didnt)). L'autore di HA Family Hub: il riassunto giornaliero lo usano «ogni singolo giorno», «ha cambiato la vita» per pianificare i pasti e ricordarsi di scongelare; il calendario ha sostituito la lavagna del frigo ([HA Family Hub](https://community.home-assistant.io/t/ha-family-hub-a-ha-focused-alternative-to-skylight-nori-cozyla-etc/1025747)).
- **Abbandonato:** dashboard «da esibizione» con grafici e sensori; la famiglia voleva risposte semplici (garage chiuso? porte chiuse? tutto spento?) e tornava all'interruttore fisico se servivano troppi tocchi. La riga di 4 pulsanti in alto «si usa più di tutto il resto messo insieme» ([yoyoknows](https://yoyoknows.com/family-friendly-home-assistant-dashboard/)).
- **Inventario di dispensa (Grocy):** tantissimi lo mollano per la fatica di inserire i dati; resta solo la parte scadenze/frigo ([Galaxus](https://www.galaxus.ch/en/page/how-i-want-to-digitise-the-contents-of-my-fridge-and-fail-to-do-so-39565), [mirror Reddit r/selfhosted](https://lr.us.psf.lt/r/selfhosted/comments/1dt5mdq/people_who_use_grocy_how_was_it_getting_your)).
- **Piano pasti sugli schermi commerciali:** apprezzato da chi lo usa, ma spesso ignorato (chi cucina non lo compila; in Skylight è a pagamento) ([Chris Loves Julia](https://chrislovesjulia.com/skylight-calendar-review/), [Greenlight](https://greenlight.com/learning-center/reviews/skylight-calendar-review)).

## Le 10 idee, ordinate per utilità/costo

Legenda ore: lavoro di un agente, server + app + bridge + test. «Già c'è» = esistente in HANDOFF.

### 1. Raccolta differenziata del giorno (2-3 h)
- **Perché:** è la cosa che in Italia si dimentica più spesso, tutte le settimane; Familjetavla (pannello familiare svedese) la mette accanto a calendario e pasti ([post](https://community.home-assistant.io/t/familjetavla-a-family-wall-board-for-home-assistant-calendar-school-meals-waste-energy-flow/1029621)). Per l'Italia esistono integrazioni di comuni/gestori ([Contarina](https://github.com/gianlucaf81/calendario_contarina), [CBBO Brescia](https://community.home-assistant.io/t/cbbo-waste-collection-home-assistant-integration-for-waste-collection-in-brescia-italy/1020289)) e il framework generico ([Waste Collection Schedule](https://community.home-assistant.io/t/waste-collection-schedule-framework/186492)).
- **Rischi:** quasi nulli (nessun dato personale). Manutenzione: il calendario del comune cambia a gennaio. Frequenza: dichiarata solo indirettamente, ma il bisogno è settimanale.
- **Da noi:** file `raccolta.json` in cucina-app (giorno settimana -> cosa esporre, più eccezioni per festività; o l'.ics del gestore se esiste); tile in Home «Stasera: umido + carta»; un messaggio nel gruppo CyberHouse alle 19:00 del giorno prima; domanda a voce «cosa si butta domani» come intent locale nel bridge. Serve da te: il comune/gestore.

### 2. Lavagna e annunci di famiglia via Telegram (3-4 h)
- **Perché:** i prodotti da frigo (Hearth, Vestaboard, NestBoard) vendono proprio «manda una nota dal telefono e compare in cucina» ([Hearth Family](https://hearthdisplay.com/products/family-membership), [Yanko Design](https://www.yankodesign.com/2026/08/01/the-fridge-screen-your-family-can-update-from-anywhere-without-texting/)); HA Family Hub ha promemoria che «scivolano» al giorno dopo finché non vengono fatti. La famiglia usa già Telegram: zero nuove abitudini.
- **Rischi:** leggere ad alta voce di notte o con ospiti (serve fascia oraria 8-22 e un comando esplicito); note vecchie che restano (scadenza a fine giornata).
- **Da noi:** `telegram.py`: `/nota testo` (o «nota: ...») -> scheda in Home con autore e ora, sparisce a mezzanotte o con un tocco; `/annuncio testo` -> TTS locale sull'Echo (solo 8-22, volume basso). Interfono tra stanze: scartato, c'è un solo Echo.

### 3. Calendario di famiglia + «cosa ho oggi» (6-8 h)
- **Perché:** è il cuore di ogni schermo familiare commerciale e fai-da-te (colore per persona, vista giorno/settimana); è l'uso più citato nelle recensioni a distanza di tempo ([Blesser House](https://blesserhouse.com/our-family-tried-the-skylight-calendar-heres-what-we-loved-didnt), [HA Family Hub](https://community.home-assistant.io/t/ha-family-hub-a-ha-focused-alternative-to-skylight-nori-cozyla-etc/1025747)). Già in roadmap (§10b «calendario»).
- **Rischi:** sincronizzazione (CalDAV si aggiorna ~ogni 15 min; ICS di iCloud/Google a volte instabile ([CalDAV](https://www.home-assistant.io/integrations/caldav/), [Remote Calendar](https://www.home-assistant.io/integrations/remote_calendar))); privacy bassa (calendari in casa, non nel cloud di terzi oltre quello già usato). Solo lettura al primo giro.
- **Da noi:** HA ha già l'integrazione calendario (CalDAV per iCloud, ICS/Google); cucina-app espone `/api/v1/agenda?days=7` leggendo i calendari scelti; pagina Agenda sull'Echo (colore per persona); intent «cosa c'è oggi/domani» a risposta locale. Serve da te: quale calendario usa la famiglia (Google? iCloud?).

### 4. Riassunto della giornata (mattina, sera) su Telegram e sullo schermo (2-3 h, dopo 1 e 3)
- **Perché:** per l'autore di HA Family Hub è la funzione usata ogni giorno; si regge su cose già raccolte (agenda, raccolta, meteo, scadenze).
- **Rischi:** diventa rumore se è lungo: massimo 5 righe, una volta al giorno, niente se non c'è nulla.
- **Da noi:** un job in cucina-app alle 7:30 e alle 20:30 che compone agenda + raccolta + pioggia + note aperte e lo manda a CyberHouse con il bot esistente; stesso testo nella Home all'accensione.

### 5. Avvisi elettrodomestici: lavatrice/lavastoviglie finita (3-5 h + presa con misura di consumo)
- **Perché:** è l'automazione «da famiglia» più replicata: presa con misura di potenza + soglia + ritardo ([thread con blueprint](https://community.home-assistant.io/t/notify-or-do-something-when-an-appliance-like-a-dishwasher-or-washing-machine-finishes/254841)); HA Family Hub la usa per creare in automatico il compito «stendi il bucato».
- **Rischi:** falsi allarmi (il lavaggio fa pause: serve «sotto la soglia per N minuti» e presa accesa); la presa deve reggere la potenza della macchina (16 A); avvisare solo se qualcuno è a casa o la sera. Hardware da acquistare (~10-15 euro a presa) se non hanno già prese Tuya con misura.
- **Da noi:** HA gestisce l'evento; cucina-app lo trasforma in tile in Home «Lavatrice finita da 12 min» + una frase a voce se c'è qualcuno in cucina. Condivide i sensori con la pagina Energia/Solis.

### 6. Piano pasti della settimana legato a ricette e spesa (8-12 h)
- **Perché:** comunissimo nei progetti HA (almeno 4-5 trovati: [Meal Planner](https://community.home-assistant.io/t/dynamic-weekly-meal-planner-for-home-assistant/902276), [su calendario locale](https://community.home-assistant.io/t/custom-meal-planner-using-local-calendar/729090), [carosello Mealie](https://community.home-assistant.io/t/ha-mealie-now-serving-a-time-aware-meal-plan-carousel-for-home-assistant-mealie/1014992)); ma sui prodotti commerciali molte famiglie non lo compilano. Noi abbiamo già ricette e spesa: il valore sta nel pulsante «aggiungi gli ingredienti alla spesa».
- **Rischi:** adozione (se compilarlo costa fatica viene ignorato); ingredienti che duplicano quelli in lista. Parte con 1 pasto al giorno (cena) e sceglie dalle ricette già salvate.
- **Da noi:** `mealplan.json` in cucina-app (data -> id ricetta); griglia a 7 giorni sull'Echo; comando Telegram `/cena martedì ragù` e a voce «stasera si mangia...»; un tocco per aggiungere gli ingredienti non già in lista; «cosa si cena stasera» nel riassunto.

### 7. Stato della casa in una risposta + chi è a casa (3-5 h)
- **Perché:** la lezione più netta delle dashboard familiari: «mostra risposte, non sensori»; le domande vere erano garage/porte/«è tutto spento?» ([yoyoknows](https://yoyoknows.com/family-friendly-home-assistant-dashboard/)). HA Family Hub e Magic Frame mostrano anche Casa/Fuori per persona.
- **Rischi:** privacy tra familiari (posizione): limitarsi a Casa/Fuori, non dove; falsi «aperto» se un sensore è offline (mostrare «non so»).
- **Da noi:** un solo pallino (verde/rosso) accanto a «Tutto spento» con i motivi al tocco (luci accese, porta, in futuro il garage); presenza dal telefono via app HA o ping al router. Dipende dai sensori che avete: oggi ci sono solo luci/prese.

### 8. Foto di famiglia come salvaschermo, alimentate dal gruppo Telegram (3-5 h)
- **Perché:** è il «secondo mestiere» di ogni cornice-calendario, ma nessuna fonte riporta quanto sia davvero guardato; si cita spesso come funzione secondaria ([Hearth](https://shopsavvy.com/reviews-tldr/hearth-display-digital-calendar.md), [pannello con Immich](https://community.home-assistant.io/t/wall-panel-immich-and-docker/775125), [Immich Kiosk](https://pixelunion.eu/blog/immich-kiosk/)).
- **Rischi:** privacy (foto restano su cyberhub, mai sul cloud); foto sbagliate in bella vista; sull'Echo il cielo animato e l'orologio notte sono già lo stato di riposo: la cornice va in una pagina/finestra oraria, non al posto dell'orologio.
- **Da noi:** cartella `photos/` in cucina-app; le foto mandate al bot con `/cornice` finiscono lì; pagina «Foto» a rotazione e, se vuoi, dopo 5 minuti di inattività di giorno. Niente Immich, troppo pesante per quello che serve.

### 9. Sentinella frigo/freezer (3-4 h + sensore porta/temperatura ~15 euro)
- **Perché:** raro ma costoso se capita: alcuni utenti hanno perso il cibo due volte con il freezer aperto ([mirror Reddit r/homeautomation](https://lr.us.psf.lt/r/homeautomation/comments/n0n42f/freezer_left_open_twice_in_2_months), [HA: freezer visto aperto](https://community.home-assistant.io/t/caught-the-freezer-with-the-door-open/478439)). Schema comune: porta aperta >2-3 minuti + temperatura sopra soglia per un tempo lungo ([forum](https://community.home-assistant.io/t/refrigerator-freezer-monitor/223475)).
- **Rischi:** falsi allarmi dai cicli del compressore e dallo sbrinamento (ritardi lunghi); batteria del sensore; un avviso notturno ingiustificato rovina la fiducia.
- **Da noi:** sensore Zigbee/BLE in HA -> avviso su Telegram (e sull'Echo solo di giorno), con un «tutto ok» settimanale. Se non avete un sensore, rinviare.

### 10. Telecamera che si apre da sola + istantanea su Telegram (8-12 h, già in piano come W6)
- **Perché:** è l'esempio classico dei tablet a muro ([Browser Mod](https://community.home-assistant.io/t/browser-mod-turn-your-browser-into-a-controllable-device-and-a-media-player/123806), [popup sul tablet](https://www.smarthomejunkie.net/make-your-security-camera-popup-on-your-tablet/)), ma è proprio quella con più falsi allarmi: movimento in zone sbagliate, vento sui cespugli, sedie scambiate per persone ([ONVIF/Frigate](https://community.home-assistant.io/t/telegram-notification-from-frigate/747574), [soluzione locale con Telegram](https://community.home-assistant.io/t/doorbell-person-detection-strictly-local-without-frigate-or-similar-including-telegram-message-with-pictures-and-videos/423332)). Le Osaio K1 sono telecamere, non citofoni: nessun «campanello» da cui partire.
- **Rischi:** falsi allarmi, privacy (foto di persone nel gruppo), CPU di cyberhub per Frigate (stima ~1-1,5 core, da misurare, CAMERAS-PLAN §W6).
- **Da noi:** come in CAMERAS-PLAN: `ui/MotionPopup.kt` solo con «persona» (non movimento) e al massimo 1 volta ogni 2 minuti; istantanea nel gruppo solo se nessuno è a casa. Partire dal sensore persona della K1 prima di Frigate.

## Scartate o già coperte

| Idea | Verdetto |
|---|---|
| Dispensa e scadenze con Grocy / scontrino via Telegram | **Scartata.** Fatica di inserimento: è il motivo per cui la gente lascia Grocy. Se mai, solo «scadenze» di 5-10 prodotti a mano, o la sentinella frigo (idea 9). |
| Timer multipli con nome | **Già c'è** (etichetta: «timer per la pasta di 10 minuti»; lista timer). In Home Assistant lo chiedono ancora per i dashboard ([WTH timer](https://community.home-assistant.io/t/wth-proper-dashboard-timers/802201)). |
| Lettura della lista ad alta voce al supermercato | **Già coperto**: la lista va su Telegram (§12u); il telefono la legge da solo. |
| Conversioni e bilancia | **Già coperto** da ChatGPT; una bilancia Bluetooth non vale. |
| Citofono/campanello | Nessun campanello in casa: vedi idea 10. |
| Interfono tra stanze | Un solo Echo: sostituito da `/annuncio` (idea 2). |
| Chore chart e ricompense (Skylight, HA Family Hub) | Funzione più lodata nelle recensioni americane (famiglie con bambini piccoli); non citata da voi: da chiedere solo se ci sono figli in età da paghetta. |
| Radio/musica | Escluse su richiesta. |

## Ordine consigliato

1 e 2 insieme (mezza giornata, tutto su Telegram/cucina-app), poi 3 + 4, poi 5 appena c'è una presa con misura, 6 se lo scopo è davvero usarlo (provare 2 settimane con la sola cena). 7-10 a seconda dei sensori acquistati.

## Domande aperte per l'utente
- Che calendario usate (Google, iCloud, altro)? Comune/gestore della raccolta?
- Avete già prese con misura di consumo sulla lavatrice/lavastoviglie? Un sensore porta sul frigo/freezer?
- Ci sono bambini con compiti/paghetta? (sblocca la chore chart)
