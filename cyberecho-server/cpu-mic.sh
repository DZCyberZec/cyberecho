#!/bin/sh
# CPU of the Echo app's mic thread (cybertick-mic) and of the whole app over N s (default 120), from /proc utime+stime.
N=${1:-120}; A="adb -s 100.79.5.63:5555"
snap() { flock /tmp/echo-device.lock $A shell 'P=$(pidof it.cyberzec.cybertick); for t in /proc/$P/task/*; do [ "$(cat $t/comm)" = cybertick-mic ] && cut -d" " -f14,15 $t/stat; done; cut -d" " -f14,15 /proc/$P/stat; cut -d" " -f1 /proc/uptime' | tr '\n' ' '; }
a=$(snap); sleep "$N"; b=$(snap)
echo "$a $b" | awk -v n="$N" '{up=$10-$5; printf "mic thread %.1f%% of one core, app %.1f%% over %.0f s\n", ($6+$7-$1-$2)/up, ($8+$9-$3-$4)/up, up}'
flock /tmp/echo-device.lock $A shell 'top -H -b -n 1 -p $(pidof it.cyberzec.cybertick) | head -12'
