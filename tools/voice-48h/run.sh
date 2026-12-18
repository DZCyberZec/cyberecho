#!/bin/sh
# §12bj: one-off, Wed 25 nov 14:20 (voice48h.timer): last collection of the Echo log, the report, and back to the earlier setup.
# The restore runs even if the report fails. Restore = remove the 5 min drop-in of cyberecho-echolog.timer (back to 20 min).
runuser -u cyberzec -- /home/cyberzec/echo-turnlog/collect.sh
/home/cyberzec/voice-48h-report.sh
rm -rf /etc/systemd/system/cyberecho-echolog.timer.d
systemctl daemon-reload
systemctl restart cyberecho-echolog.timer
