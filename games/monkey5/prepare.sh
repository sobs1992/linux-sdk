#!/bin/sh
# Tales of Monkey Island, chapter 5, run by scripts/games-image.py (and the
# board's install) once the game is copied to $GAME_DIR: Buka's Russian
# lines heard to their end: each voice cut short played faster (12 % at
# most, on the PC: ffmpeg), each chore that still cuts one copied into Pack
# with its time made as long as the Russian recording (games/monkey1/
# chorefit.py, games/monkey1/README.md "Russian lines cut short");
# TOMI_VOICE_FIT=stretch|off (the manifest's env =) for the other ways
set -e
: "${GAME_DIR:?}"
tools=$(cd "$(dirname "$0")/../monkey1" && pwd)
python3 -I -B "$tools/chorefit.py" "$GAME_DIR/Pack"

# Fix crash in Jungle
mv "$GAME_DIR/Pack/env_flotsamJungleNightClearing.dlg" "$GAME_DIR/Pack/env_flotsamJungleNightClearing.dlg.old"
