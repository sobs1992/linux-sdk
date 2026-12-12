#!/bin/sh
# Full Throttle's Windows 2.0 interpreter measures the CPU with a busy loop;
# on the OGU2/Wine it reports 24 MHz and exits before starting. Patch only
# that lower-bound branch, after checking the exact executable revision.
set -e
: "${GAME_DIR:?}"
python3 -I -B "$(dirname "$0")/patch_speed_check.py" "$GAME_DIR/Full Throttle.exe"
