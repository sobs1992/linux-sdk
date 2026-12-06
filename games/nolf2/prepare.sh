#!/bin/sh
# No One Lives Forever 2 for the GO Ultra, run by scripts/games-image.py once
# the game is copied to $GAME_DIR (games/nolf2/README.md): the profiles'
# arrow keys (the game's turn and look) are unbound. The D-pad sends the
# arrows to the menus (they go by the arrows, Enter and Esc), and in the game
# they would turn and look.
set -e
cd "${GAME_DIR:?}/Profiles"
for f in *.txt *.prf; do
	[ -f "$f" ] || continue
	sed -i -E 's/^(Left|Right|LookUp|LookDown) = "##(203|205|200|208)@ @ "/\1 = " @ @ "/' "$f"
done
