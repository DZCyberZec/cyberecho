#!/bin/sh
# whisper.cpp stays loaded; -ac 512 = ~10 s of audio context: 3x faster on short questions (measured).
set -e
# restarted if it dies (voice.py has no way to notice); `init: true` in the compose reaps what it leaves behind
(wait_s=1
while :; do
  whisper-server -m /models/ggml-base-q5_1.bin -l it -t "${THREADS:-2}" -ac 512 --host 127.0.0.1 --port 8090 || true
  sleep "$wait_s"; [ "$wait_s" -ge 60 ] || wait_s=$((wait_s * 2))  # a missing binary does not fill the log
done) &
exec python -u /app/voice.py
