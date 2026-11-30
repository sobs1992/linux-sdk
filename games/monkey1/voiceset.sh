#!/bin/sh
# voiceset.sh: one of chorefit.py's ready sets of a Tales of Monkey Island
# chapter put on a card written before (games/monkey1/README.md, "Russian
# lines cut short"; the sets are made on the PC by voicesets.py and copied
# next to this file, outside the card).
#
#   voiceset.sh SET GAME_DIR          GAME_DIR's files of the sets made SET's:
#                                     each file of SET's files.md5 written where
#                                     it differs, each other one of managed.txt
#                                     (the files any set has) removed; then all
#                                     checked by md5
#   voiceset.sh --save OUT GAME_DIR MANAGED
#                                     the files of MANAGED that GAME_DIR has now,
#                                     copied into OUT as a set (the way back)
#
# A GAME_DIR on /games is made writable by /usr/sbin/card-rw for the while
# (VOICESET_CARD_RW names another program: the tests). Nothing else of the
# game is touched; the game is not to run meanwhile.
set -eu
CARD_RW=${VOICESET_CARD_RW:-/usr/sbin/card-rw}

die() { echo "voiceset: $*" >&2; exit 1; }

if [ "${1-}" = --save ]; then
	[ $# -eq 4 ] || die "--save OUT GAME_DIR MANAGED"
	out=$2 game=$3 managed=$4
	[ -d "$game" ] || die "$game: no directory"
	[ ! -e "$out" ] || die "$out: there already"
	mkdir -p "$out"
	cp "$managed" "$out/managed.txt"
	: > "$out/files.md5"
	while IFS= read -r p; do
		[ -n "$p" ] || continue
		if [ -f "$game/$p" ]; then
			mkdir -p "$out/$(dirname "$p")"
			cp "$game/$p" "$out/$p"
			(cd "$out" && md5sum "$p") >> "$out/files.md5"
		fi
	done < "$managed"
	echo "voiceset: $(wc -l < "$out/files.md5") files of $game kept in $out"
	exit 0
fi

[ $# -eq 2 ] || die "SET GAME_DIR, or --save OUT GAME_DIR MANAGED"
set_dir=$1 game=$2
[ -f "$set_dir/files.md5" ] && [ -f "$set_dir/managed.txt" ] || die "$set_dir: not a set"
[ -d "$game/Pack" ] || die "$game: no Pack"
(cd "$set_dir" && md5sum -c -s files.md5) || die "$set_dir: its files are not what files.md5 says"

case "$(cd "$game" && pwd)/" in
/games/*)
	"$CARD_RW" begin $$ || die "the card cannot be made writable"
	trap '"$CARD_RW" end $$' EXIT
	;;
esac

list=$(cut -c35- "$set_dir/files.md5")
wrote=0 removed=0
while IFS= read -r p; do
	[ -n "$p" ] || continue
	case "$p" in /*|*..*) die "$p: not a path in the game";; esac
	if printf '%s\n' "$list" | grep -qxF "$p"; then
		if ! cmp -s "$set_dir/$p" "$game/$p"; then
			mkdir -p "$game/$(dirname "$p")"
			cp "$set_dir/$p" "$game/$p.tmp"
			mv "$game/$p.tmp" "$game/$p"
			wrote=$((wrote + 1))
		fi
	elif [ -e "$game/$p" ]; then
		rm -f "$game/$p"
		removed=$((removed + 1))
	fi
done < "$set_dir/managed.txt"
for d in voicefit/orig voicefit; do
	rmdir "$game/$d" 2>/dev/null || true
done
sync
(cd "$game" && md5sum -c -s "$set_dir/files.md5") || die "$game: after the copy its files are not the set's"
while IFS= read -r p; do
	[ -n "$p" ] || continue
	if ! printf '%s\n' "$list" | grep -qxF "$p" && [ -e "$game/$p" ]; then
		die "$game/$p: still there"
	fi
done < "$set_dir/managed.txt"
echo "voiceset: $game now $(basename "$set_dir"): $wrote files written, $removed removed, $(printf '%s\n' "$list" | grep -c .) checked"
