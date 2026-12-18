# Placca UseeLink «Wi-Fi 2 Gang» (Tuya pid m3waum9sajjffzvb): flash libero o no?

Ricerca solo online, 19 nov 2026. Nessun dispositivo toccato. Repo clonati in sola lettura e cercati con grep.

## 1) Chip probabile

- Il product id **m3waum9sajjffzvb non compare in nessuna fonte**: né in tuya-cloudcutter (devices e profiles), né in OpenBK7231T_App, blakadder templates, esphome-devices, tuya-local (grep sui repo). Su Elektroda e nel web aperto zero risultati per la stringa.
- UseeLink in blakadder: solo modelli del 2020 (SM-SW101-2 a 2 gang, SM-SW102-1/3, SM-SO306) con ESP8266, flash via tuya-convert, e l'avviso «i nuovi Tuya hanno cambiato modulo Wi-Fi, incompatibile con Tasmota». Quella è la vecchia generazione, non la vostra (con neutro, pid diverso).
- **Chip: non si sa.** Stima: placca recente con neutro, quindi molto probabile **BK7231N (CB3S/CBU/WB3S)** o **RTL8720CF (WBR3)**; ESP8266/ESP32 meno probabile ma possibile. Da verificare senza aprirla:
  - MAC del dispositivo nel router (sola lettura): OUI **Espressif** = ESP (cloudcutter inutile); OUI «Tuya Smart» o simili = Beken o Realtek.
  - Stessa verifica per le tre placche (potrebbero avere moduli diversi, anche con stesso pid).
- Profili cloudcutter più vicini (stesso tipo, 2 canali, BK7231S/WB3S): `tuya-generic-ds-101-2-gang-light-switch`, `...ds-102...`, `tuya-generic-wifi-switch-2-gang` (firmware 1.1.5 SDK 1.0.6) e famiglie `oem-bk7231n-dctrl-switch` (1.0.2 / 1.0.5 / 1.1.0 SDK 2.3.1; 1.2.1 SDK 2.3.3) e `oem-bk7231n-control-switch`.

## 2) Si può flashare via Wi-Fi (cloudcutter)?

**Non si sa, probabilmente no.**

- Tuya ha corretto l'SDK a **febbraio 2022**: ogni firmware compilato dopo è immune. Una placca con neutro in vendita ora è quasi certamente più recente. Lista dei firmware «patched» confermati: wiki cloudcutter, Known-Patched-Firmware (molte BK7231N con SDK 2.3.3/3.x di 2022-2025 sono lì).
- Versioni note vulnerabili per switch simili (profili esistenti): `rnd-zero-dctrl-switch` 1.0.2, 1.0.4, 1.0.7, 1.1.5; `dctrl-switch` 1.0.2, 1.0.5, 1.1.0, 1.2.1; `control-switch` 1.1.2, 1.1.5, 1.2.1 (BK7231N); `dltj-2switch-alerc` 1.0.6, 1.1.2, 1.1.4. Se la versione della vostra placca coincide con una di queste, si può tentare «By firmware version and name».
- Come leggere la versione: **solo da Smart Life**: dispositivo, matita/tre puntini in alto a destra, «Device Update», voce **Main Module**. L'app può mostrare solo la versione disponibile (se propone subito un aggiornamento). La **diagnostica Tuya di HA non è affidabile** per questo: il dump contiene id, categoria, product_id/product_name, stato, DP, non la versione del Main Module (verificato solo in parte: il file diagnostics.py di HA delega i campi a una libreria esterna che non ho letto).
- Test di vulnerabilità senza aprire: `proof-of-concept/test_device_exploitable.py` del repo cloudcutter (non dice però il chip).
- Requisiti cloudcutter: **Linux non virtualizzato + scheda Wi-Fi USB dedicata con modalità AP + Docker**. Il Mac non va bene: serve un Raspberry Pi o un PC Linux. Dopo un flash OTA, cloudcutter non può rifare l'operazione: un errore si ripara solo via seriale.
- Altrimenti: **aprire e saldare UART** (BK7231N: 3V3, GND, TX1, RX1 + CEN/reset a GND per entrare in bootloader; con BK7231GUIFlashTool o ltchiptool). Sempre a rete scollegata: si alimenta con 3,3 V esterni, mai con la 230 V attaccata.
- Per RTL8720CF: stessa logica, strumenti ltchiptool/BK7231GUIFlashTool; profili meno numerosi.

## 3) Dopo il flash

| | OpenBeken (BK7231/RTL8720CF) | ESPHome (via LibreTiny, solo BK7231/RTL) |
|---|---|---|
| Integrazione HA | **MQTT** (serve broker Mosquitto), discovery automatica con il flag HA | **API nativa ESPHome**, no broker |
| Locale | sì | sì |
| Pin relè/pulsanti/LED | si importano dalla config Tuya letta dal flasher (nel profilo cloudcutter: `rl1_pin`, `bt1_pin`, `led1_pin`, `netled_pin`...); ruoli Relay/Button/LED nel web UI | da scrivere in YAML (`libretiny`, GPIO come sopra) |
| Pulsanti fisici | funzionano anche senza Wi-Fi (toggle locale del canale); stato iniziale configurabile | idem |
| LED | segue il ruolo assegnato (LED di stato o del relè), non più il lampeggio Tuya |

- **Si perde**: Smart Life, timer/scene Tuya, la skill Alexa di Smart Life (l'oggetto sparisce da Alexa). Resta tutto locale in HA.
- **Alexa/Echo Dot gratis**:
  - OpenBeken ha l'emulazione diretta: `startDriver SSDP` + `startDriver Wemo` (o `Hue`), l'Echo trova la luce da solo senza HA. Dipende dalla build (driver abilitati a compilazione).
  - HA `emulated_hue`: esiste ancora, ma segnalazioni di fine 2025 dicono che i nuovi dispositivi non si aggiungono più bene con Echo (richiede SSL/porta 80); **da non considerare affidabile**.
  - **Matter Hub** (add-on comunitario t0bst4r/home-assistant-matter-hub): HA pubblica le entità come Matter, Alexa le vede come dispositivi Matter, locale e gratis. È la via oggi più indicata.
  - Skill Alexa Smart Home di HA: gratis con un proprio Lambda AWS, a pagamento con Nabu Casa.

## 4) Rischi

- **Brick**: il rischio c'è soprattutto con OTA su firmware sbagliato (serve seriale per recuperare) o con saldatura sbagliata. Via UART il chip BK7231 è difficile da brickare definitivamente; fare **sempre il backup completo del flash** (2 MiB) prima di scrivere: contiene anche la chiave locale/UUID Tuya.
- **Funzione relè**: si perde solo se i GPIO sono sbagliati; si ripara riflashando. Se il relè è pilotato da un **MCU Tuya separato** (TuyaMCU, non GPIO diretto) serve il driver TuyaMCU e il flash è più complicato. Nei profili 2 gang trovati i relè sono su GPIO diretti.
- **Garanzia**: aprire la placca e/o cambiare firmware di fatto la annulla; il flash via Wi-Fi non lascia segni ma annulla comunque il supporto. Inoltre è mains 230 V: aprire solo a interruttore generale spento.
- **Accensioni spontanee**: Tuya (support.tuya.com) dice che se persistono dopo aver escluso scene/timer è un problema hardware del dispositivo. Ho trovato segnalazioni di relè che scattano all'avvio/ripristino alimentazione e di uno switch Tuya che commutava da solo dopo il flash OpenBeken (Elektroda), **ma non una causa confermata né una prova che il firmware libero risolva** il caso «spegne il Wi-Fi e il canale si accende». Con firmware libero il comportamento è almeno **sotto controllo**: a modulo riavviato lo stato iniziale si imposta (off) e si può bloccare via HA. Non ho potuto leggere i due thread Elektroda (timeout del sito): da controllare a mano.
- Prima di flashare, escludere cause banali: impostazione «Relay status / power-on behavior» (DP 14: off/on/memory) del canale in Smart Life, scene o automazioni «dispositivo offline» in Smart Life/Alexa, e che il canale non segua un timer/«cycle».

## 5) Alternativa: tuya-local (senza cambiare firmware)

- Integrazione HA custom (make-all/tuya-local): controlla il dispositivo in LAN con **device id + local key** (si ricavano con il flusso «cloud assisted» o da iot.tuya.com). Dispositivo e firmware restano quelli originali, quindi **Smart Life e Alexa continuano a funzionare**.
- Limiti: molti Tuya accettano **una sola connessione locale**; la local key cambia a ogni ri-accoppiamento. Profilo: probabilmente `aubess_2gang_switch.yaml` o simile (DP 1 e 2); il pid m3waum9sajjffzvb non è tra quelli noti.
- **Non risolve le accensioni spontanee**: il relè lo comanda sempre il firmware Tuya originale. Toglie solo la dipendenza dal cloud per HA. Mitigazione dentro HA: automazione che rispegne il canale 2 se si accende di notte (non risolve la causa).

## Fonti

- Wiki cloudcutter, FAQ (versione firmware, differenza cut/flash): https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/FAQ
- Firmware patched noti: https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/Known-Patched-Firmware
- Firmware di piattaforme non compatibili (ESP8266, ecc.): https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/Known-firmware-versions-from-non-compatible-platforms
- tuya-cloudcutter (README, requisiti, SDK patchato feb 2022): https://github.com/tuya-cloudcutter/tuya-cloudcutter
- Profili/dispositivi cloudcutter: https://github.com/tuya-cloudcutter/tuya-cloudcutter.github.io/tree/master/devices
- Esempio profilo con pin (DS-101 2 gang, WB3S): https://github.com/tuya-cloudcutter/tuya-cloudcutter.github.io/blob/master/devices/tuya-generic-ds-101-2-gang-light-switch.json
- UseeLink SM-SW101-2 (ESP8266, vecchia generazione): https://templates.blakadder.com/useelink_SM-SW101-2.html
- OpenBeken (FAQ Alexa/Wemo/Hue, MQTT, ruoli pin): https://github.com/openshwprojects/OpenBK7231T_App/blob/main/docs/faq.md e docs/drivers.md
- OpenBeken + Home Assistant: https://github.com/openshwprojects/OpenBK7231T_App/blob/main/docs/homeAssistant.md
- ESPHome devices, Tuya 2 gang: https://devices.esphome.io/devices/tuya-2-gang-switch-socket/
- LibreTiny/ESPHome: https://docs.libretiny.eu/docs/projects/esphome/
- tuya-local: https://github.com/make-all/tuya-local
- HA emulated_hue: https://www.home-assistant.io/integrations/emulated_hue
- Thread HA su emulated_hue e Matter Hub (nov 2025): https://community.home-assistant.io/t/emulated-hue-alexa-setup-changed/954690
- Matter Hub: https://github.com/t0bst4r/home-assistant-matter-hub
- Supporto Tuya sulle accensioni spontanee: https://support.tuya.com/en/help/_detail/K9hw5sfh4hs0u
- Elektroda (2 gang BK7231N Avatto, esempio simile): https://www.elektroda.com/news/news3981277.html
- Elektroda (accensioni dopo flash, da leggere, non verificato): https://www.elektroda.com/rtvforum/topic4153500.html
