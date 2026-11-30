#!/bin/sh
# Tales of Monkey Island, chapter 5, run by scripts/games-image.py (and the
# board's install) once the game is copied to $GAME_DIR: Buka's Russian
# lines heard to their end, each chore that cut one short copied into Pack
# with its time made as long as the Russian recording (games/monkey1/
# chorefit.py, games/monkey1/README.md "Russian lines cut short")
set -e
: "${GAME_DIR:?}"
tools=$(cd "$(dirname "$0")/../monkey1" && pwd)
python3 -I -B "$tools/chorefit.py" "$GAME_DIR/Pack"
