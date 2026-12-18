#!/bin/sh
# Mac (copia di lavoro minima) -> cyberhub (copia completa): /opt/cyberecho/project/Amazon-CyberEcho
# Da lanciare a fine lavoro.  Mai --delete: non cancella nulla sul server (techo5, downloads, .bak restano li').
#   tools/sync-to-hub.sh        copia davvero
#   tools/sync-to-hub.sh -n     solo anteprima (dry-run)
# Il server tiene in piu' (e qui NON si tocca): techo5/, saiyaku-athena*, cybertickos/downloads, HANDOFF.md.bak-*, *.bak-*.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
dest=cyberhub:/opt/cyberecho/project/Amazon-CyberEcho/
exec rsync -a --itemize-changes "$@" -e ssh \
  --exclude=.gradle --exclude=.kotlin --exclude=build/ --exclude=.cxx --exclude=node_modules --exclude=__pycache__ \
  --exclude=.venv --exclude=venv --exclude=.DS_Store --exclude='._*' \
  "$here"/ "$dest"
