# Placca Tuya UseeLink: canale 2 che si accende da solo di notte

Ricerca online del 19 nov 2026, solo lettura. Caso: UseeLink «Wi-Fi 2 Gang light switch», pid `m3waum9sajjffzvb`, modulo Wi-Fi V1.1.0 + MCU V1.1.0 (TuyaMCU), touch, neutro presente, Restart Status = Memory. Il canale 2 si accende alle 01:37 e alle 02:26 senza nessun comando registrato. Una volta il modulo si è staccato dal cloud per 8 s, 2 h 30 prima.

## Premessa onesta

- Non esiste un thread che descriva questo identico modello e una soluzione confermata. Nessun risultato per UseeLink, ne su Amazon ne nei forum.
- Quasi tutti i thread trovati restano senza causa confermata (HA 543689, eWeLink 16255, HA 783500). Le cause sotto sono ipotesi ordinate per verosimiglianza, con le prove a favore e come verificarle.
- Le pagine di supporto Tuya non si sono potute aprire (redirect infiniti): ne cito solo il riassunto che compare nei risultati di ricerca. Reddit non e uscito nelle ricerche. Un paio di thread Elektroda sono andati in timeout: li riporto dallo snippet.

## Le 5 cause piu probabili per questo caso

### 1. Falso tocco del pannello capacitivo (sensibilita touch troppo alta, notte fredda/umida, disturbi di rete)

- Fonti: Tuya dice che l'IC touch puo essere troppo sensibile e consiglia un condensatore o una rete RC sul terminale del tasto (soluzione da tecnico hardware): https://support.tuya.com/en/help/_detail/K8sdy6jxu7g9y e https://support.tuya.com/en/help/_detail/K9hrin6o49t88 (riassunto dalla ricerca, pagine non lette). Su un touch eWeLink un utente ha risolto togliendo e rimontando il vetro che premeva in modo non uniforme sul sensore, un altro ha risolto allentando le viti di fissaggio, un altro ancora ha sostituito l'unita: https://www.elektroda.com/rtvforum/topic3577073.html (dallo snippet). Il Straight Dope elenca condensa/sporco, picchi di rete e saldature fredde per un touch che si accende a meta notte, senza una conferma: https://boards.straightdope.com/t/touch-light-switch-turns-itself-on-in-the-middle-of-the-night-why/528282?page=2
- Come si riconosce: accensioni di notte a orari casuali, una sola uscita, nessun contesto in HA, nessun cambio di altri dispositivi. Il registro del Tuya non distingue tocco fisico e comando remoto in modo affidabile, quindi e una diagnosi per esclusione.
- Soluzione/prova: (a) attiva il blocco bambini (Child lock) per qualche notte: se le accensioni cessano il pannello e il colpevole (il blocco ignora i tocchi fisici ma non i comandi app); (b) smonta la placca, controlla che il vetro non prema e che le viti non siano troppo serrate, pulisci; (c) spegni la retroilluminazione/LED notturno se esiste; (d) se persiste, sostituzione in garanzia (non c'e un'impostazione di sensibilita in app).
- Probabilita qui: ALTA. E la causa piu citata per i touch e spiega l'orario casuale e l'assenza di comandi.

### 2. Alimentazione instabile, picchi/disturbi di rete, neutro o morsetti allentati

- Fonti: Tuya cita alimentazione instabile che fa resettare il modulo Wi-Fi e un fattore «ripple troppo grande» (riassunto di K9hw5sfh4hs0u / K8sdy6jxu7g9y). Picchi di rete e commutazione di carichi vicini che fanno scattare i touch: https://boards.straightdope.com/t/touch-light-switch-turns-itself-on-in-the-middle-of-the-night-why/528282?page=2 , https://cr4.globalspec.com/thread/76753/Touch-Sensitive-Light-Switch-Problems , https://forum.buildhub.org.uk/topic/24850-varilight-led-v-pro-smart-dimmer-issue . Un touch Elektroda si accendeva solo quando si usavano le prese vicine (snippet): https://www.elektroda.com/news/news4134667.html . Su un modulo con neutro, neutro mancante o lasco e un classico: https://community.home-assistant.io/t/need-help-with-a-crazy-switch/707692
- Come si riconosce: coincidenza con cicli di frigorifero, caldaia, pompa, boiler, ricarica; micro-cadute (la disconnessione di 8 s potrebbe essere un riavvio del modulo per un calo di tensione, ma 2 h 30 prima non e correlata direttamente).
- Soluzione: stringere L e N (e il comune) sul retro, verificare che il neutro sia davvero collegato; se possibile un filtro/scaricatore a monte; provare a confrontare con un altro punto/circuito; tenere i fili del touch lontani da trasformatori. Allineare le accensioni con un log dei consumi dei grandi elettrodomestici (es. contatore HA).
- Probabilita qui: MEDIA.

### 3. Riavvio del modulo/MCU con ripristino stato (Restart Status = Memory) o glitch all'avvio

- Fonti: sui moduli Tuya MCU l'impostazione di ripristino (0 spento / 1 acceso / 2 memoria) comanda lo stato dopo un riavvio, e alcuni moduli hanno un livello alto indesiderato durante il boot (guida OpenBeken e thread Elektroda, solo snippet): https://www.elektroda.com/rtvforum/topic4153500.html , https://www.elektroda.com/news/news4153500.html . In HA un dimmer con «turned on» senza causa, power-on non modificabile e storico senza trigger: https://community.home-assistant.io/t/z2m-lights-keep-turning-on-by-themselves/783500 (nessuna soluzione).
- Come si riconosce: accensione che segue un riavvio/caduta di rete del modulo (log offline poco prima, o uptime azzerato).
- Soluzione/prova: cambia Restart Status da Memory a Off per 1-2 settimane. Se le accensioni cessano, il riavvio col ripristino stato era la causa; costo zero (alla ripartenza di corrente la luce resta spenta).
- Probabilita qui: MEDIA-BASSA. La caduta di 8 s e 2 h 30 prima non spiega le due accensioni, ma un brownout dell'MCU puo non produrre nessun offline nel cloud.

### 4. Timer, countdown, scene, link o automazioni nascoste (Tuya, Alexa, HA)

- Fonti: HA, il caso «ghost automation»: una automazione orfana nel file YAML (confermata) , mentre cancellare le automazioni dell'app e ri-accoppiare non ha aiutato: https://community.home-assistant.io/t/tuya-smart-life-ghost-automation/206124 . Guida Whizz (disattivare Automation/Scenes/Tap-to-Run, Countdown/Inching): https://whizz-experts.com/support/smart-devices/tuya-random-shutdowns-fix/ . Alexa Hunches con azioni automatiche approvate puo accendere luci: https://www.androidcentral.com/how-use-amazon-alexa-hunches (Alexa app: Altro > Impostazioni > Hunches). Un caso (IFTTT/Smart Life) in cui l'automazione girava senza input: https://community.smartthings.com/t/smartthings-simulated-switch-ifttt-smart-life-ifttt-running-without-input/191922
- Come si riconosce: ora fissa o dipendenza da sole/offline. Qui gli orari sono casuali e i registri dicono «nessun contesto», quindi poco probabile.
- Soluzione: Smart Life/Tuya > Automazione/Scene: cercare condizioni «dispositivo offline/online», sunrise/sunset, link tra pulsanti; condivisione ad altri account; Alexa Hunches e Routine. Eliminare e controllare Registri.
- Probabilita qui: BASSA (gia verificato), ma e il controllo piu rapido.

### 5. Difetto hardware (touch IC/MCU/relais) o Wi-Fi: sostituzione

- Fonti: Tuya: se dopo aver escluso tutto il resto continua, e hardware, contattare il venditore (K9hw5sfh4hs0u, riassunto). eWeLink 3 gang: «device button pressed» casuali, supporto parla di hardware, nessuna soluzione: https://forum.ewelink.cc/t/device-switches-on-randomly/16255 . Moes MS-104 Wi-Fi/Zigbee: ~30 moduli che si accendono, vari difetti; i Zigbee risolti dissaldando l'antenna RF o passando a Zigbee; rimborso Amazon: https://community.home-assistant.io/t/smart-switch-turns-on-by-itself/543689 . Un Wi-Fi che fa cicli con il router spento che li fermava e senza filtro anti-rumore: https://www.elektroda.com/rtvforum/topic3577073.html (snippet).
- Prova: spegni il router/Wi-Fi una notte (o blocca l'accesso Internet del dispositivo): se le accensioni cessano, il problema e legato al cloud/Wi-Fi; se continuano, e hardware locale.
- Soluzione: reso/sostituzione Amazon in garanzia; oppure placca Zigbee (stessa famiglia, ma anche li casi).
- Probabilita qui: MEDIA (e la conclusione di default se 1-4 falliscono).

## Cause di cui NON dovresti preoccuparti qui

- Tensione indotta su cavi lunghi/paralleli (soluzione classica: condensatore/bypass sul carico o cavo separato): riguarda carichi LED con bagliore residuo o accensione di carichi ad alta impedenza e interruttori senza neutro (https://powerforum.co.za/topic/33514-light-switch-wiring-i-dont-understand/). Con neutro presente e rele in uscita non cambia lo stato del rele. Improbabile qui.
- Interferenze RF a 433 MHz: solo per modelli con RF (eWeLink, Sonoff RF): https://forum.ewelink.cc/t/device-switches-on-randomly/16255 . La placca non ha RF.
- Funzione «Random/Away mode»/anti-furto: non ho trovato fonti per queste placche; nel Tuya e una funzione di app/scene (vedi 4). Non verificato.

## Impostazioni del pannello Tuya da controllare

1. Child lock (blocco bambini): attivarlo come prova diagnostica.
2. Backlight / LED notturno: spento per la prova.
3. Relay status / Restart Status: da Memory a Off.
4. Countdown e Inching (timer a impulso) del canale 2: azzerarli.
5. Timer/Schedule del dispositivo (app > dispositivo > Timer), scene e automazioni con questo dispositivo (anche «quando offline»), link tra interruttori.
6. Condivisione dispositivo, Alexa Hunches/Routine.
7. Registro del dispositivo nell'app (registri) per vedere se compaiono comandi con la stessa ora.
8. Aggiornamenti firmware: nessuno disponibile; Tuya consiglia reset di fabbrica come ultimo test.

## Ordine di prova consigliato (costo minimo)

1. Child lock per 5 notti (isola il pannello touch).
2. Restart Status = Off.
3. Stringere morsetti L/N/comune; controllare placca/viti.
4. Una notte con router spento.
5. Se le accensioni continuano, reso/sostituzione.

## Link

- https://community.home-assistant.io/t/tuya-smart-life-ghost-automation/206124
- https://community.home-assistant.io/t/smart-switch-turns-on-by-itself/543689
- https://community.home-assistant.io/t/z2m-lights-keep-turning-on-by-themselves/783500
- https://community.home-assistant.io/t/need-help-with-a-crazy-switch/707692
- https://forum.ewelink.cc/t/device-switches-on-randomly/16255
- https://www.elektroda.com/rtvforum/topic3577073.html
- https://www.elektroda.com/news/news4134667.html
- https://www.elektroda.com/rtvforum/topic4153500.html
- https://support.tuya.com/en/help/_detail/K8sdy6jxu7g9y
- https://support.tuya.com/en/help/_detail/K9hw5sfh4hs0u
- https://support.tuya.com/en/help/_detail/K9hrin6o49t88
- https://whizz-experts.com/support/smart-devices/tuya-random-shutdowns-fix/
- https://boards.straightdope.com/t/touch-light-switch-turns-itself-on-in-the-middle-of-the-night-why/528282?page=2
- https://cr4.globalspec.com/thread/76753/Touch-Sensitive-Light-Switch-Problems
- https://forum.buildhub.org.uk/topic/24850-varilight-led-v-pro-smart-dimmer-issue
- https://www.androidcentral.com/how-use-amazon-alexa-hunches
- https://community.smartthings.com/t/smartthings-simulated-switch-ifttt-smart-life-ifttt-running-without-input/191922
- https://powerforum.co.za/topic/33514-light-switch-wiring-i-dont-understand/
