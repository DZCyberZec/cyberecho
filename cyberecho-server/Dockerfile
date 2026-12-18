# CyberEcho server: whisper.cpp + Wyoming voice adapters + ehigpt-bridge, in one image.
FROM python:3.12-slim AS whisper
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates curl && rm -rf /var/lib/apt/lists/*
ARG WHISPER_COMMIT=bd9e1a12352fa57e448bdea6a0649aa9c24c64aa
RUN git init /src && cd /src && git fetch --depth 1 https://github.com/ggml-org/whisper.cpp $WHISPER_COMMIT && git checkout FETCH_HEAD \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF \
 && cmake --build build -j2 --target whisper-server
RUN mkdir /models && curl -fsSL -o /models/ggml-base-q5_1.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q5_1.bin

FROM python:3.12-slim
# Parakeet (the main recogniser) is not in the image: a read-only volume, see docker-compose.yml.
# libgomp: the OpenMP runtime whisper-server (the fallback recogniser) links against
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --root-user-action=ignore edge-tts==7.3.1 miniaudio==1.71 piper-tts==1.8.0 "PyJWT[crypto]==2.15.1" onnx-asr==0.12.0 numpy \
 && python -m piper.download_voices --data-dir /models it_IT-paola-medium
COPY --from=whisper /src/build/bin/whisper-server /usr/local/bin/whisper-server
COPY --from=whisper /models/ggml-base-q5_1.bin /models/
COPY ehigpt-bridge/auth.py ehigpt-bridge/bridge.py ehigpt-bridge/ehigpt.py ehigpt-bridge/intents.py ehigpt-bridge/homeassistant.py ehigpt-bridge/local.py ehigpt-bridge/replies.py ehigpt-bridge/search.py ehigpt-bridge/capture.py ehigpt-bridge/wake2.py /app/bridge/
# §12ar: openWakeWord v0.5.1 "alexa" + its two feature models (Apache-2.0), checked against wake2/SHA256SUMS
COPY ehigpt-bridge/wake2/ /app/bridge/wake2/
COPY ehigpt-bridge/capture.py cyberecho-server/voice.py cyberecho-server/start-voice.sh cyberecho-server/lead-in-it.wav /app/
RUN useradd -r -u 10001 cyberecho
USER cyberecho
WORKDIR /app
