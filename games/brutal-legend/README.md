# Brütal Legend

Double Fine's heavy-metal action and real-time strategy game (consoles
2009, PC 2013, the Buddha engine, Direct3D 9) under Wine on the GO Ultra:
GOG's edition with its Russian text. `[brutal-legend]` in
`games/games.manifest`; `overlay/` goes over the game's files.

## The crash at the first level

WineD3D takes the GPU for one with 128 MB: the first level's load stopped
at `d3d: Out of adapter memory` and a page fault at 0x10. `wine.ini` gives
it `VideoMemorySize=2048` (as Call of Duty 2): only the count, the textures
are in the device's memory either way.

## Speed

12-18 fps in the first level, 60 in the menus and videos; `fps_limit = 30`.

- The main thread was 91% busy, every stack taken of it in DirectInput's
  `GetDeviceStatus`: Wine makes the device to answer, and a keyboard's
  making asks the name of every key; the game asks before each input it
  reads. Wine patch 0040 keeps the answer for a second: the main thread is
  35% busy and waits for the renderer.
- The limit is now WineD3D's render thread, `wined3d_cs` (85%): emulated
  WineD3D and Mesa, per draw. Fewer passes and draws help a little: the
  profile (`overlay/profile`, copied into `AppData/Roaming/Doublefine/
  BrutalLegend` where the player has no file) starts with shadows, SSAO and
  depth of field off and the screen's 854x480, and `Data/Config/Buddha.cfg`
  shortens the engine's detail ranges (`detailCullingScale` 0.5,
  `ambmeshDensityScale` 0.3, `ambmeshCullingScale` 3, `meshLODScale` 0.75,
  `shadowRangeScale` 0.5; the defaults are in `BuddhaDefault.cfg`): 12 -> 14
  fps at the same place.
- No gain: Box64 `SAFEFLAGS=0 FASTNAN=1 FASTROUND=1`, `PAN_MMAP_WINDOW`. The
  GPU is ~35% busy.

`prefs.sav` is `FPFD`, a zero word, the length of the text after the 12
bytes, then `GameOptions{...}`: an edit that changes the length must
change that word.

## Controls

The game reads the gamepad itself (SDL's GameController) and draws an Xbox
360 pad's buttons in its hints; bare_app_wine's pad is one, so every
button is the pad's own, as on the console. The game's own layout
(Settings > Controls > Change controls, where the player can change it):

| Button | Action |
|---|---|
| left / right stick | move / camera |
| A | main attack; choose in the menus; solo note 1 |
| X | second attack; solo note 2 |
| Y | interact; solo note 3 |
| B | dodge, block; back in the menus |
| R2 | play a solo |
| R1 | build menu (stage battles) |
| L1 | beacon |
| L2 | grab |
| D-pad | orders: attack, defend, move, follow; the menus |
| F1 (and Start) | pause: guide, map, stats, settings, load |
| F4 (and Select) | Back |
| F2 / F3 | left / right stick press |

Checked on the device (2026-12-06): the menus by the D-pad, A and B, the
hints in Xbox buttons, pause by F1, Settings > Controls, walking, the
camera. Not checked: fights, solos, driving, stage battles.

## Card

The game writes only into the Windows profile (`AppData/Roaming/
Doublefine/BrutalLegend`: options, saves, `screen.dat`): `saves` names it
for the options screen's "delete saved games".
