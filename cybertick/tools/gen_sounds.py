#!/usr/bin/env python3
"""Synthesizes CyberTick's ring sounds into app/src/main/res/raw (stdlib only).

Every sound is generated here from sine partials and envelopes: no samples, no third-party audio,
so they are ours to ship (dedicated to the public domain, CC0). Each file loops seamlessly (it ends in silence).
  python3 tools/gen_sounds.py
"""
import math
import struct
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parents[1] / "app/src/main/res/raw"


def note(freq, dur, amp=0.5, decay=4.0, partials=((1, 1.0), (2, 0.35), (3, 0.12)), attack=0.006):
    n = int(RATE * dur)
    out = []
    for i in range(n):
        t = i / RATE
        env = min(1.0, t / attack) * math.exp(-t * decay)
        out.append(amp * env * sum(a * math.sin(2 * math.pi * freq * k * t) for k, a in partials) / sum(a for _, a in partials))
    return out


def mix(length, events):
    buf = [0.0] * int(RATE * length)
    for start, samples in events:
        o = int(RATE * start)
        for i, v in enumerate(samples):
            if o + i < len(buf):
                buf[o + i] += v
    return buf


def beep(freq, dur, amp=0.45):
    n = int(RATE * dur)
    return [amp * min(1.0, i / 80, (n - i) / 80) * math.sin(2 * math.pi * freq * i / RATE) for i in range(n)]


BELL = ((1, 1.0), (2.76, 0.45), (5.4, 0.2), (8.93, 0.08))  # inharmonic partials of a struck bell
SOUNDS = {
    # rising C-major arpeggio, gentle: a morning alarm
    "ring_aurora": (2.6, [(i * 0.28, note(f, 1.2, 0.42, 3.0)) for i, f in enumerate((523.25, 659.25, 783.99, 1046.5))]),
    # two glassy strikes: the default timer sound
    "ring_cristallo": (2.0, [(0.0, note(1318.5, 1.4, 0.5, 3.5, BELL)), (0.35, note(1760.0, 1.2, 0.4, 3.5, BELL))]),
    # wooden mallet pattern
    "ring_marimba": (1.8, [(t, note(f, 0.5, 0.5, 9.0, ((1, 1.0), (4, 0.25), (10, 0.05)))) for t, f in
                           ((0.0, 783.99), (0.18, 987.77), (0.36, 1174.66), (0.72, 987.77), (0.9, 1174.66))]),
    # the classic digital alarm: four short beeps, pause
    "ring_classico": (1.6, [(i * 0.16, beep(2000, 0.09)) for i in range(4)]),
    # slow two-tone church-like bells
    "ring_campane": (3.2, [(0.0, note(392.0, 1.6, 0.5, 1.8, BELL)), (1.1, note(329.63, 1.8, 0.5, 1.6, BELL))]),
}

OUT.mkdir(parents=True, exist_ok=True)
for name, (length, events) in SOUNDS.items():
    buf = mix(length, events)
    peak = max(abs(v) for v in buf) or 1
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(v / peak * 0.85 * 32767)) for v in buf))
    print(OUT / f"{name}.wav")
