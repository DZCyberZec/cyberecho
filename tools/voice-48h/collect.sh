#!/bin/sh
# Read-only: copies the Echo app's turn/latency/wake log lines (numbers only, no text) out of the Echo's logcat ring (8 MiB, main).
# Reversible: crontab -r (or restore crontab.bak-20261116-lat) and delete this folder.
# §12bj: also one line per collection in coverage.txt (when, oldest line still in the ring, boot_id, uptime), so a lost stretch
# (ring rolled over before this ran) or an Echo reboot shows in ~/voice-48h-report-*.md. Backup of the earlier script: collect.sh.bak-20261123-48h.
OUT=$HOME/echo-turnlog/voice-log.txt
COV=$HOME/echo-turnlog/coverage.txt
TMP=$(mktemp); ALL=$(mktemp); BOOT=$(mktemp)
flock -w 30 /tmp/echo-device.lock sh -c "timeout 40 adb -s 100.79.5.63:5555 logcat -d -b main -v threadtime -v year > $ALL 2>/dev/null; timeout 10 adb -s 100.79.5.63:5555 shell 'cat /proc/sys/kernel/random/boot_id; cut -d. -f1 /proc/uptime' > $BOOT 2>/dev/null"
grep -E "^20[0-9-]+ [0-9:.]+ +[0-9]+ +[0-9]+ [IWEF] CyberTickVoice:" "$ALL" | grep -v "mic floor" > "$TMP"
[ -s "$TMP" ] && { cat "$TMP" >> "$OUT"; sort -u "$OUT" -o "$OUT"; }
oldest=$(grep -m1 -E "^20[0-9-]+ [0-9:.]+" "$ALL" | cut -c1-23 | tr ' ' _)
[ -n "$oldest" ] && echo "collected=$(date +%s) oldest=$oldest boot=$(sed -n 1p "$BOOT" | tr -d '\r') up=$(sed -n 2p "$BOOT" | tr -d '\r') lines=$(wc -l < "$TMP")" >> "$COV"
rm -f "$TMP" "$ALL" "$BOOT"
