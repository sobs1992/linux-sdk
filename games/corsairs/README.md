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
