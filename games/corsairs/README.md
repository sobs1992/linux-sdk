# Корсары: Пираты Карибского моря (Pirates of the Caribbean)

Akella's Storm engine game (2003, Direct3D 8, WMV videos through
DirectShow), the fan-patched Russian-English edition ("100% dialogues
translated", no CD check), under Wine on the GO Ultra (manifest
`[corsairs]`, wine.ini in `overlay/`).

prepare.sh (games-image.py runs it after the copy):

- the Russian voices, loading screens, world map pictures and videos over
  the English ones, as the edition's `sound_video_on.bat` does on Windows
  (the copy had never had it run: no voices at all);
- the full sea: removes the Intel Fix's second Radeon8500Sea technique
  (`MODULES/Techniques/Weather/RadeonSea.sha`, GeForce 3 pixel shader). The
  ATI one draws the reflections; the frame rate is the same (~50 fps in
  the port: the game's main thread under Box64 is the limit, ~98% of a
  core, wined3d_cs ~56%);
- the gamepad's controls in the game's `options` (its own settings file,
  copied to /data on the first start): the left stick W A S D for walking,
  the sails and the helm (the edition's options walked with the mouse
  buttons), A Space (act, strike, broadside); see wine.ini [keys].

Notes:

- The game reads the mouse by DirectInput: `mouse = relative`.
- system.log shows "BeginScene: The method call is invalid" at every
  start (also on Windows); harmless.
- In the game's screens A (Space) highlights a button, X (Enter) presses
  it; the main menu's highlight wraps around and skips disabled entries.
- F1 is the game's main menu (its own F1; Esc, B, opens it too), as in
  every game of the SDK. F4 is the game's F2: the menu of its screens
  (character, ship, hold, passengers, journal, trade book, nations, items:
  the inventory), moved through by the D-pad (not in a fight nor on the
  world map: the game's rule).
- Saved games in SAVE/, settings in options, both in the writable copy
  (/data/wine/games/corsairs).
- The GO Ultra unit with the older Wine build (unit 1 before its update)
  crashed in wined3d after the main menu; the current build runs it.

The screen's own 854x480 (2026-11-30): at the edition's 800x600, shown at
640x480, the text was small and soft (the user: "more readable text"). The
game draws its interface to the screen's size and its fonts at their own
pixels: the text is 1.25 times as tall and sharp; the 2D interface is
stretched to 16:9 (portraits a little wide); 48-49 fps in the first room
(47 at 800x600). Compared on OGU2 with 800x600 and 640x480 (1:1, bars at
the sides, undistorted, text as tall as at 854x480 but narrower):
`lab/wip/game-fixes-2026-11-29/corsairs-text/compare-sheet.png`. Not
checked: the F2 screens (closed in the first scene), text at sea.
The size is in the game's `engine.ini` (`screen_x`, `screen_y`), which the
card keeps as the edition has it (800x600): wine.ini's `ini_set =
engine.ini screen_x=... screen_y=...` makes bare_app_wine give the game a
copy with these lines on every start, beside `mode = ...`. Both come
with wine.ini, the file the system's update writes whole on a card written
before (scripts/cardrecipes.py), so the game's size and the desktop's never
disagree, on an old card as on a new one.

640x480 since 2026-11-30 evening (the user, after an evening at 854x480:
"чтобы не было лупы, текст был читаемым и изображение не было растянутым"):
`mode = 640x480` and `ini_set = engine.ini screen_x=640 screen_y=480`, the
picture at the screen's own pixels with bars at the sides, the text as tall
as at 854x480, nothing stretched (52 fps in the first dialogue).

Back to 854x480 the same evening: the user looked at 640x480 on OGU2 and
found its text squashed in width ("он сплющенный по ширине. было лучше").
854x480 stays; 640x480 is not to be offered again.

## Hangs and crashes at random (December 2026)

Two kinds of fault ended a session at random; neither is the port's.
- The clip of a polygon by a plane in `MODULES/GEOMETRY.dll` (function
  0x100016f0) counts the vertices below the plane with one order of the
  sums and removes those above with another: at the x87's single
  precision (Direct3D 8's on Windows, Box64's floats) a vertex on the
  plane can be below by the first and above by the second, and the
  removal runs through the memory (a write at GEOMETRY.dll+0x1a3d to the
  page after the DLL's data; OGU2, 2026-12-02 and 12-03). prepare.sh runs
  `geometry-clip.sh`, which changes 11 bytes so that a polygon left with
  no vertex is returned as wholly above the plane (0), as the function
  does when it finds none below; tested on the PC by
  `scripts/test-corsairs-clip.py` (the unchanged function dies on a
  vertex found by search, the changed one returns 0; on 1500 random
  polygons both give the same where the unchanged one ends). A card
  written before gets it by hand (the system's update does not run
  prepare.sh): with the card writable, copy the original to
  `/data/sdk-backup/corsairs-geometry/` first, then `sh geometry-clip.sh
  /games/corsairs/MODULES/GEOMETRY.dll`.
- A call through a broken object while saving (to x86 0x200): no fix of
  the game known; Wine 0038 and wowbox64 0005 make it end the game instead
  of hanging, Wine 0039 shows the error screen at once instead of waiting
  for winedbg (its window, never seen under bare_app, waited for good).
  The save being written is lost: save often.

## A crash at a greeting (2026-12-05)

OGU2 ended the game twice in the Quebradas Costillas port, the second time
41 s after loading the save made there: "page fault on read access to
FFFFFF00 at address 065D53F7", i.e. `MODULES/SoundService.dll`+0x53f7 (the
module's place read from the running game's /proc/PID/maps). Not the card:
the DLL read the same as lab/games after dropping the caches. Two sections
of `RESOURCE/INI/ALIASES/Greetings_alias.ini`, `[Gr_Pepin Bertillon]` (the
"Hitman" quest's mark, put in QC_port by the quest) and `[Gr_Caminero]`
(Ermegildo Caminero, Isla Muelle), have all their `name =` lines commented
out; the sound service's pick from such an alias returns 0xFFFFFF00 for the
file name and the strcat after it faults (the edition's own bug, on Windows
too). prepare.sh runs `greetings-fix.sh`, which uncomments the `name =`
lines of a section that has none (the voices other characters of the file
use). A card written before gets it by hand, like geometry-clip.sh: the
original to `/data/sdk-backup/corsairs-greetings/`, the card writable,
`sh greetings-fix.sh /games/corsairs/RESOURCE/INI/ALIASES/Greetings_alias.ini`.

## Cheats by an external keyboard (2026-12-06)

The edition has cheats in `PROGRAM/seadogs.c`, `ProcessCheat()`, the
handler of the event "Cheat", which nothing sends (the developers' console
is not in the game): a key "Immortal" added to `CONTROLS/init_pc.c` by
hand did nothing, its "Control Activation" went to `ProcessControls()`,
which knew no such name. prepare.sh runs `cheats.sh`: `ProcessControls()`
sends "Cheat" for the cheats' names, `init_pc.c` gets their keys, each
tells itself in the screen's log:

| key | cheat | |
|-----|-------|-|
| Y  | Immortal   | god mode on / off |
| F5 | Gold       | + 100000 gold |
| F6 | Skill      | 51 skill points to give out (the game's code: 1, then + 50) |
| F7 | Reputation | reputation neutral |
| F8 | Encounters | world map encounters off / on |
| F9 | ShotGun    | pistols as shotguns on / off |

God mode (`chr_ai.immortal` of `Loc_ai`) keeps the main character from
blades and shots on land and his ship's hull at sea:
`Ship_ApplyHullHitpoints` (SEA_AI/AIShip.c, every hull damage: balls,
fire, collisions with ships and rocks) returns for an immortal character.
The crew, the sails and the masts still take damage (the user wanted the
hull only, 2026-12-06). F5..F9 are not in
the game's key names (they stop at F4, then F11 F12): their Windows codes
116..120. The keys are made last in `ExternControlsInit`: the engine
numbers the controls in the order they are made and a saved game keeps
the game's `objControlsState` (name -> number) of its time, so keys made
first moved every control of the game and an older save pointed at other
controls (OGU2, the first version: at sea the ship turned round by
itself, A's commands did nothing). A card written before gets it by hand, like geometry-clip.sh:
`seadogs.c` and `CONTROLS/init_pc.c` to `/data/sdk-backup/corsairs-cheats/`,
the card writable, `sh cheats.sh /games/corsairs/PROGRAM`; the game sees it
at its next start (it compiles its scripts then).
