#!/usr/bin/env bash
# Screenshots + frame pacing on a running emulator/device, against tools/mock_backend.py.
#   tools/shots.sh <out-dir> [server]      server defaults to the emulator's view of this Mac
set -euo pipefail
OUT=${1:?out dir}; SERVER=${2:-http://10.0.2.2:8790}
PKG=it.cyberzec.cybertick; P="$PKG/.Provision"
mkdir -p "$OUT"
cd "$(dirname "$0")/.."
export ANDROID_SERIAL=${ANDROID_SERIAL:-$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')}  # set it when several devices are attached

curl -sf -o /dev/null -H 'Authorization: Bearer dev' "${SERVER/10.0.2.2/localhost}/api/v1/state" \
  || { echo "start tools/mock_backend.py first" >&2; exit 1; }
adb install -r app/build/outputs/apk/debug/app-debug.apk >/dev/null
adb shell pm clear "$PKG" >/dev/null  # fresh timers/prefs: reproducible shots
adb shell am start -n "$P" --es server "$SERVER" --es token dev >/dev/null
sleep 4

go() { adb shell am start -n "$P" "$@" >/dev/null 2>&1; }
shot() { sleep "${2:-3}"; adb exec-out screencap -p > "$OUT/$1.png"; echo "$OUT/$1.png"; }
jank() { # $1 label, $2 seconds of steady state
  adb shell dumpsys gfxinfo "$PKG" reset >/dev/null; sleep "$2"
  adb shell dumpsys gfxinfo "$PKG" | grep -E 'Total frames|Janky frames|50th perc|90th perc|99th perc|deadline missed|High input' | sed "s/^/$1 compose: /"
}
skyfps() { # GL sky layer: presents over SurfaceFlinger's last 127 frames; target 30 fps
  local layer; layer=$(adb shell dumpsys SurfaceFlinger --list | grep -m1 "^SurfaceView - $PKG" | tr -d '\r')
  adb shell dumpsys SurfaceFlinger --latency "'$layer'" | python3 -c '
import sys
t = [int(l.split()[1]) for l in sys.stdin.read().split("\n")[1:] if len(l.split()) == 3 and 0 < int(l.split()[1]) < 1 << 62]
d = [(b - a) / 1e6 for a, b in zip(t, t[1:])]
if d: print(f"'"$1"' sky GL: {len(d)} intervals, mean {sum(d)/len(d):.1f} ms ({1000*len(d)/sum(d):.1f} fps), late (>50 ms) {sum(x > 50 for x in d)}, max {max(d):.0f} ms")'
}

go --es screen home --es sky day/clear --ei timer_s 452 --es timer_label Pasta
go --ei timer_s 760 --es timer_label Sugo
go --ei timer_s 185 --es timer_label Uova
go --ei timer_s 1500 --es timer_label Arrosto
shot home-day 4
jank home 20
skyfps home
go --es sky night/clear; shot home-night 4
skyfps night
go --es sky dusk/rain;   shot home-rain 4
skyfps rain
go --es sky day/cloudy;  shot home-cloudy 4
go --es sky night/snow;  shot home-snow 4
go --es sky day/clear --es screen energia; shot energia-day 4
jank energia 20
go --es sky auto; shot energia-night 4
go --es screen luci; shot luci 3
go --es screen impostazioni; shot impostazioni 3
go --es screen home
