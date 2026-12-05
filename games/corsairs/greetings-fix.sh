#!/bin/sh
# greetings-fix.sh Greetings_alias.ini: every greeting of Корсары'
# RESOURCE/INI/ALIASES/Greetings_alias.ini gets at least one sound.
#
# Two sections of the edition, [Gr_Pepin Bertillon] (the "Hitman" quest's
# mark, in the Quebradas Costillas port) and [Gr_Caminero] (Ermegildo
# Caminero, Isla Muelle's town), have all their "name =" lines commented
# out. MODULES/SoundService.dll still makes an alias with no sound of
# them; when such a character greets the player, its pick of a sound
# (0x100046b0: a random point in the sum of the weights, here 0) returns
# names + 0 * 0x100 - 0x100 with names NULL, 0xFFFFFF00, and the caller's
# strcat of the file name (0x100053f7, repnz scasb) reads there: "page
# fault on read access to FFFFFF00 at address <SoundService+0x53f7>" and
# the game ends, as it would on Windows (OGU2, 2026-12-05: twice in the
# Quebradas Costillas port, the second time 41 s after loading the save).
#
# The change: a section with no "name =" line gets its commented ones
# back (";name =" -> "name =": the voices are those other characters of
# the file use, VOICE\Fre_m_a_001.wav, VOICE\Por_m_a_004.wav, ...). A
# section with neither is only told about. The line ends (CR LF) and every
# other line stay as they are; a file already changed is left as it is.
set -e
f=${1:?usage: greetings-fix.sh Greetings_alias.ini}
[ -f "$f" ] || { echo "greetings-fix.sh: $f: no such file" >&2; exit 1; }

# awk, two passes over the file: the first finds the sections with no
# "name =" line, the second uncomments their ";name =" lines
tmp=$f.greetings-fix.$$
awk '
function section(l) {	# the name of a "[...]" line, "" for another line
	sub(/\r$/, "", l)
	if (l !~ /^[ \t]*\[.*\][ \t]*$/) return ""
	sub(/^[ \t]*\[/, "", l); sub(/\][ \t]*$/, "", l)
	return l
}
FNR == 1 { pass++ }
pass == 1 {
	s = section($0)
	if (s != "") { cur = s; seen[cur] = 1; next }
	if ($0 ~ /^[ \t]*[Nn][Aa][Mm][Ee][ \t]*=/) named[cur] = 1
	else if ($0 ~ /^[ \t]*;[ \t]*[Nn][Aa][Mm][Ee][ \t]*=/) commented[cur] = 1
	next
}
pass == 2 {
	s = section($0)
	if (s != "") cur = s
	else if (cur != "" && !(cur in named) && (cur in commented) && $0 ~ /^[ \t]*;[ \t]*[Nn][Aa][Mm][Ee][ \t]*=/) {
		sub(/;[ \t]*/, "")
		fixed[cur] = 1
	}
	print
}
END {
	for (s in seen) {
		if (s in fixed) printf "greetings-fix.sh: [%s]: its sounds back\n", s > "/dev/stderr"
		else if (!(s in named)) printf "greetings-fix.sh: [%s]: no sound at all, left as it is\n", s > "/dev/stderr"
	}
}' "$f" "$f" > "$tmp" 2> "$tmp.log" || { cat "$tmp.log" >&2; rm -f "$tmp" "$tmp.log"; exit 1; }

if cmp -s "$f" "$tmp"; then
	rm -f "$tmp" "$tmp.log"
	echo "greetings-fix.sh: $f: every greeting has a sound already"
	exit 0
fi
cat "$tmp.log"
# in place (cat >), so that the file keeps its owner and mode
cat "$tmp" > "$f"
rm -f "$tmp" "$tmp.log"
echo "greetings-fix.sh: $f: every greeting has a sound"
