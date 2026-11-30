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
- **Aim speed.** The user: with wine.ini's cursor_speed 0.8 "очень
  медленный прицел" (2026-11-29), with 9 "нереально управлять", with 4.5
  still too fast (2026-11-30). The figures first written here (9 = 180-200
  degrees a second, measured by the minimap's objective marker over 1 s
  holds) were far too low (likely the marker went round more than once in
  a hold, not checked); the 0.8 figure (25) fits the curve below.
  Measured again on OGU2 (2026-11-30, build 507, a new game on easy, the
  first mission standing still, the game's own mouse speed at its
  default, the right stick's sensitivity 100 %): the right stick held by
  `ogu-ctl rstick:X,0,MS` for 4-6 s while bare_app's stream was recorded
  on the PC (`ffmpeg -rtsp_transport tcp -i rtsp://192.168.8.2:8554/live
  -c copy`, the frames' times from the board's clock); the heading is the
  minimap's (it turns with the view): its disc in polar form, the turn
  from frame to frame by circular cross-correlation (quality 0.9-0.97),
  summed. Checked against the scene itself (the view repeats every 0.62 s
  at 4.5 full tilt: 580 degrees a second, the minimap 588-649) and
  without the stream (1.5 s holds at 1.6 by screenshots before and after:
  123-144 degrees, recorded 128-132). The same setting differs by up to
  ~12 % between runs, and to the left it turns ~10-15 % faster than to
  the right at every setting; the figures are the mean of both sides.
  Degrees a second at full tilt and at lighter pushes (the stick's
  position as bare_app reads it, to the right):

  | cursor_speed | full | 0.9 | 0.8 | 0.7 | 0.6 | 0.5 |
  |---|---|---|---|---|---|---|
  | 9 | ~2000 (rough: 60-160 a frame) | | | 340-366 | | 21 |
  | 4.5 | 615 (588-659) | | | 100 | | 4.9 |
  | 3 | 300 (267-336) | | | 44 | | 1.5 |
  | 2 | 140 (129-162) | | | 20 | | 0.8 |
  | **1.6** | **96 (83-108)** | 56-65 | 27 | 12 | 2.2-3.1 | 0.3 |
  | 1.5 | 86 (77-97) | 58-61 | 30 | 11 | 1.8 | 0.2 |

  Up and down at 1.6: roughly 50-70 degrees a second (the scene's shift,
  poor correlation), about 40 degrees from the lowest view to the highest,
  crossed in under a second. The turn starts at once (the first 0.3 s at
  70-90 % of the steady rate) and stops within a frame of letting go.
- **How the game takes the mouse.** The turn depends only on the
  cursor's speed (cursor_speed x 854 x 0.3 x the stick's curve, pixels a
  second: 4.5 at 0.7 of the way and 1.6 at full tilt are both ~400 and
  both turn ~100), and the game accelerates it: 0.005 degrees a count at
  1.2 counts a frame, 0.09 at 4.7, 0.23 at 13, 0.53 at 38 (30 frames a
  second). The turn goes about as the cube of the mouse's speed below 3
  counts a frame, the square up to 10, the power 1.8 above. With the
  stick's own square curve (and the dead zone, bare_app's 0.15 then
  bare_app_wine's 0.15, nothing below ~0.28 of the way) the stick's
  turn goes about as the fourth power of the push: at 1.6, 0.6 of the way
  is 3 degrees a second and 0.8 is 27.
- `cursor_speed = 1.6` (2026-11-30): ~95 degrees a second at full tilt
  (a full turn in about 4 s), the slowest steady aim 2-3 degrees a second
  at 0.6 of the way. Checked from the card as written (/games read-only):
  89 to the right, 108 to the left, 2.3 at 0.6. The menus' pointer is the
  same stick.
- **Sound** (2026-11-29, the user: "нет звука"): on OGU2 the game plays
  through DirectSound8 to the device in its intro, menus, cutscene and the
  first mission (measured at the DAC's input, peaks 0.1-0.34). No fault
  of the game or of Wine was found; a volume step in the first seconds
  after a game's start made a Windows game play into the unheard loopback
  until restarted (fixed: bare_app e6c794a, Wine 0037), the likely cause.
- **Settings.** In the registry (`HKCU\Software\Activision\Gun`); the
  game's own defaults are kept.
