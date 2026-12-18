#!/bin/sh
# §12bj: the 48-hour voice report (window in ~/voice-48h/window.json) -> ~/voice-48h-report-YYYYMMDD.md
#   ~/voice-48h-report.sh          label the clips in a separate container, then write the report
# Low priority: nice 19, ionice idle; Parakeet for the labels runs in its own container (2 CPUs: 2,3, low shares, 4 GB), never in the
# production container. Reads only; the user's audio stays on cyberhub (the labels file keeps clip text, mode 600).
[ "$(id -u)" = 0 ] || exec sudo -n "$0" "$@"
W=/home/cyberzec/voice-48h
nice -n 19 ionice -c3 docker run --rm --name voice48h-label --cpuset-cpus 2,3 --cpus 2 --cpu-shares 64 --memory 4g --network none --user 0 \
  -e THREADS=2 -v /opt/cyberecho/models/parakeet-tdt-0.6b-v3-fp32:/models/parakeet-fp32:ro -v /opt/cyberecho/voice-capture/wake:/wake:ro \
  -v "$W":/out -v "$W/label.py":/label.py:ro --entrypoint python cyberecho-server:1 /label.py || echo "labelling failed: the report uses the labels it has" >&2
nice -n 19 ionice -c3 python3 -I "$W/report.py" "$@"
chown cyberzec:cyberzec "$W"/labels.json 2>/dev/null
