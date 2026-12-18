# cyberecho-server

Il server sempre acceso di CyberEcho, sul mini PC di casa `cyberhub` (Dell OptiPlex 9020, Ubuntu Server 24.04, `/opt/cyberecho/`; dall'11 nov, prima era sul VPS OVH di Mirasena). Un'immagine Docker, due servizi; accanto girano `homeassistant` e `searxng` (compose propri, stessa cartella `/opt/cyberecho/`):

| Servizio | Porta | Cosa fa |
|---|---|---|
| `voice` | 10300 (Wyoming STT) | whisper.cpp `base-q5_1`, italiano, `-ac 512` (domande fino a ~10 s) |
| `voice` | 10200 (Wyoming TTS) | Microsoft `it-IT-DiegoNeural` via `edge-tts`; **Piper `it_IT-paola-medium`** se Microsoft non manda audio entro 3 s o fallisce |
| `bridge` | 8088 (`/v1/chat/completions`) | `ehigpt-bridge`, modello `gpt-6-luna`, con il piano ChatGPT dell'utente |

Le porte ascoltano solo su `BIND` (in `.env`). Su cyberhub `BIND=0.0.0.0` (rete di casa dietro il router, più Tailscale `100.111.42.12`; IP LAN `192.168.1.70`, solo Wi-Fi). `THREADS=4` imposta i thread STT (Parakeet e whisper `-t`; predefinito 2).

## File su cyberhub

```
/opt/cyberecho/
  ehigpt-bridge/{auth,bridge,ehigpt}.py
  cyberecho-server/
    Dockerfile  docker-compose.yml  start-voice.sh  voice.py
    .env                      0600: BIND, EHIGPT_BRIDGE_SECRET (mai in chat)
    config/ehigpt-bridge/     0700, uid 10001: credentials.json (0600), host_id di cyberhub
```

Le credenziali ChatGPT sono state **spostate** (Mac → VPS il 9 nov, VPS → cyberhub l'11 nov, copia sul VPS cancellata), non copiate: il token di rinnovo ruota a ogni uso, e due copie che si rinnovano a vicenda si invaliderebbero. Sul Mac sono rimasti solo `host_id` e il lock. Per riusare il bridge sul Mac serve un nuovo `ehigpt.py login`.

## Comandi

```sh
cd /opt/cyberecho/cyberecho-server
sudo docker compose ps
sudo docker compose logs --tail 50
sudo docker compose up -d --build     # dopo aver aggiornato i file
```

## Configurare TECHO5

Modalità "Speech and a chat model, directly" (`techo5/docs/setup.md`):

- Speech to text: `<IP di cyberhub, 192.168.1.70 o Tailscale 100.111.42.12>:10300`
- Text to speech: `<IP di cyberhub, 192.168.1.70 o Tailscale 100.111.42.12>:10200`, voce `it_IT-diego`
- Chat model: URL `http://<IP di cyberhub, 192.168.1.70 o Tailscale 100.111.42.12>:8088/v1`, chiave = `EHIGPT_BRIDGE_SECRET` in `.env`

## Test

```sh
python3 -m unittest test_voice          # 8 test: protocollo Wyoming come wyoming.go, ripiego su Piper
```

Il test completo (`e2e.py`, copiato in `/tmp/cec-e2e/`) segue lo stesso percorso di un turno TECHO5: audio, Wyoming STT, bridge (con il giro del tool timer), Wyoming TTS.

## Limiti

- `edge-tts` usa l'endpoint gratuito **non ufficiale** di Microsoft Edge: può smettere di funzionare in qualsiasi momento. Il testo delle risposte passa da Microsoft. Piper è il ripiego automatico.
- Whisper con `-ac 512` taglia l'audio oltre ~10 s; oltre 30 s l'adattatore rifiuta.
- Una domanda alla volta: whisper.cpp serializza le richieste.
