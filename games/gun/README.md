# GUN

Neversoft's western (2005, Direct3D 9) under Wine on the GO Ultra, the
Russian edition as installed on Windows (text and subtitles Russian),
with ThirteenAG's widescreen fix. `[gun]` in `games/games.manifest`;
`overlay/wine.ini` is the menu entry.

- **Widescreen fix.** The copy had it unpacked into `data/`: its ASI
  loader as `data/d3d9.dll`, `Gun.WidescreenFix.asi`/`.ini` and
  `modupdater.asi` in `data/scripts` (beside the game's own `.qb`
  scripts). `Gun.exe` loads `d3d9.dll` from its own directory or
  Windows', never from `data/`: the fix never ran and the game chose
  800x600 4:3. `prepare.sh` moves the loader beside the exe and the fix to
  `scripts/` there; `modupdater.asi` (it looks for updates on the
  internet) is left out. The game renders at 854x480 (`ResX = 0`: the
  desktop's size) with the HUD and field of view fixed.
- **Frame rate.** The engine holds 30 fps (the fix's `GameSpeed = 30`):
  30.0 in the forest of the first mission, in its videos and menus.
- **Controls.** The keyboard and mouse of the game's manual
  (`docs/RUS/manual.pdf`) laid out as the other shooters: the left stick
  W A S D, the right stick the mouse (camera, aim, the menus' pointer:
  the menus are clicked, R1). R1 draws and fires (left button), L1 melee
  and rears the horse (right button), A action/talk/mount (F), B jump
  (Space; also skips the videos), X crouch/roll/gallop (Shift), Y quick
  draw (C), L2/R2 the weapons (wheel), D-pad up scope (Z), down reload (R),
  left throw (V), right holster (T), F1 menu (Esc), F2 whiskey flask (G).
  L1 is melee, not reload as in the other shooters: melee is used far
  more (and on the horse). The game knows an Xbox 360 pad too, but its
  defaults for it (buttons 1-11, reload on a twelfth) do not fit the
  device, and the keyboard keeps every control on one device.
  Verified: walking, the camera, the menus by pointer and R1.
- **Aim speed** (2026-11-29, the user: "очень медленный прицел"): with
  wine.ini's cursor_speed 0.8 the right stick turned the camera 25 degrees
  a second at full tilt (a full turn in 15 s; measured on OGU2 by the
  minimap's objective marker, 1 s holds). The game's own mouse speed (its
  options' slider) is kept only in a saved game, and its options are not
  reachable in a mission. `cursor_speed = 9` in [keys]: 145 degrees a
  second measured at 6.5, about 180-200 at 9 (the camera follows the stick
  with some inertia and swings back behind Colton once it is let go, so
  the figure is rough): a full turn in about 2 s. A light push turns
  slowly (the stick's curve is the square of the push: half way, ~20
  degrees a second); the menus' pointer is the same stick.
- **Sound** (2026-11-29, the user: "нет звука"): on OGU2 the game plays
  through DirectSound8 to the device in its intro, menus, cutscene and the
  first mission (measured at the DAC's input, peaks 0.1-0.34). No fault
  of the game or of Wine was found; a volume step in the first seconds
  after a game's start made a Windows game play into the unheard loopback
  until restarted (fixed: bare_app e6c794a, Wine 0037), the likely cause.
- **Settings.** In the registry (`HKCU\Software\Activision\Gun`); the
  game's own defaults are kept.
