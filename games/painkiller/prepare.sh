#!/bin/sh
# Guard faulty optional data paths and set the game's default controls to the
# OGU2 mapping (N/M weapon cycling and mouse sensitivity 39).
set -e
: "${GAME_DIR:?}"
python3 -I -B "$(dirname "$0")/patch_cache_script.py" "$GAME_DIR"
