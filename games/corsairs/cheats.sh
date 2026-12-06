#!/bin/sh
# cheats.sh PROGRAM: the cheats of Корсары, the edition's own, by keys of
# an external keyboard.
#
# PROGRAM/seadogs.c has ProcessCheat() (god mode, gold, skill points,
# reputation, world map encounters, "shotgun" pistols), the handler of the
# event "Cheat"; nothing in the scripts or the engine sends that event (the
# developers' console is not in the game), so the cheats were dead. A key
# made by CI_CreateAndSetControls in CONTROLS/init_pc.c sends "Control
# Activation" with its name to ProcessControls(), which knew none of them:
# a key "Immortal" did nothing (OGU2, 2026-12-06).
#
# The change, two files:
# - seadogs.c: ProcessControls() sends "Cheat" with the name for the
#   cheats' names (ProcessCheat reads it by GetEventData, so an event, not
#   a call);
# - CONTROLS/init_pc.c: the keys, letters and F keys the game does not use:
#     Y   Immortal     god mode on / off (also the ship's hull at sea:
#                      Ship_ApplyHullHitpoints skips an immortal character)
#     F5  Gold         + 100000 gold
#     F6  Skill        skill points: 51 to give out (the game's code sets 1,
#                      then adds 50)
#     F7  Reputation   reputation neutral
#     F8  Encounters   world map encounters off / on
#     F9  ShotGun      pistols as shotguns on / off
#   every one tells it on the screen's log (the game's own lines). A line
#   of another "Immortal" key put there by hand is taken out. F5..F9 are
#   not in the game's key names (ExternInitKeyCodes stops at F4, then F11
#   F12): their Windows codes, 116..120, as the engine takes them.
# The line ends (CR LF) and every other line stay as they are; files
# already changed are left as they are (the mark "SDK cheats").
set -e
p=${1:?usage: cheats.sh PROGRAM}
s=$p/seadogs.c
c=$p/CONTROLS/init_pc.c
for f in "$s" "$c"; do
	[ -f "$f" ] || { echo "cheats.sh: $f: no such file" >&2; exit 1; }
done

# change FILE AWK-PROGRAM: in place (cat >, the file keeps its owner and
# mode) when the program printed the anchor's change ("done" to stderr)
change() {
	f=$1; tmp=$f.cheats.$$
	if grep -q "SDK cheats" "$f"; then
		echo "cheats.sh: $f: has the cheats already"
		return 0
	fi
	awk "$2" "$f" > "$tmp" 2> "$tmp.log" || { cat "$tmp.log" >&2; rm -f "$tmp" "$tmp.log"; exit 1; }
	if ! grep -q '^done$' "$tmp.log"; then
		rm -f "$tmp" "$tmp.log"
		echo "cheats.sh: $f: the line to change is not there, left as it is" >&2
		exit 1
	fi
	cat "$tmp" > "$f"
	rm -f "$tmp" "$tmp.log"
	echo "cheats.sh: $f: changed"
}

change "$s" '
{ print }
/^[ \t]*if \(ControlName == "Help"\) RunHelpChooser\(\);\r?$/ && !n++ {
	print "\t// SDK cheats: the keys of controls\\init_pc.c to ProcessCheat\r"
	print "\tswitch(ControlName)\r"
	print "\t{\r"
	print "\t\tcase \"Immortal\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t\tcase \"Gold\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t\tcase \"Skill\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t\tcase \"Reputation\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t\tcase \"Encounters\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t\tcase \"ShotGun\": Event(\"Cheat\", \"s\", ControlName); break;\r"
	print "\t}\r"
	print "done" > "/dev/stderr"
}'

change "$c" '
/CI_CreateAndSetControls\( *"", *"Immortal"/ { next }
/^[ \t]*\/\/CI_CreateAndSetControls\( "", "Dump"/ && !n++ {
	print "\t// SDK cheats (seadogs.c ProcessCheat), keys of an external keyboard:\r"
	print "\t// Y, F5..F9 (Windows key codes 116..120, not in ExternInitKeyCodes)\r"
	print "\tCI_CreateAndSetControls( \"\", \"Immortal\", CI_GetKeyCode(\"KEY_Y\"), 0, false );\r"
	print "\tCI_CreateAndSetControls( \"\", \"Gold\", 116, 0, false );\r"
	print "\tCI_CreateAndSetControls( \"\", \"Skill\", 117, 0, false );\r"
	print "\tCI_CreateAndSetControls( \"\", \"Reputation\", 118, 0, false );\r"
	print "\tCI_CreateAndSetControls( \"\", \"Encounters\", 119, 0, false );\r"
	print "\tCI_CreateAndSetControls( \"\", \"ShotGun\", 120, 0, false );\r"
	print "\r"
	print "done" > "/dev/stderr"
}
{ print }'
