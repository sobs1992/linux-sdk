# No One Lives Forever 2

Monolith's spy shooter (2002, LithTech Jupiter, Direct3D) under Wine on the
GO Ultra: the Russian edition as installed, with the 1.3 patch and Wobak's
widescreen patch. `[nolf2]` in `games/games.manifest`; `overlay/` goes over
the game's files (`wine.ini`, `launchcmds854.txt`).

## Why Lithtech.exe

`NOLF2.exe` is Sierra's launcher and installer. It looks for the install
keys in the registry (`InstallDir`), finds none in the device's Wine prefix
and offers to install a game that is already there. The game itself is
`Lithtech.exe`; the launcher starts it as `lithtech.exe -cmdfile
launchcmds.txt`, and `wine.ini` does the same with `launchcmds854.txt`: that
file is the PC's `launchcmds.txt` (the 1.3 patch, the widescreen mod, the
`.rez` list) with `+ScreenWidth 854 +ScreenHeight 480` in place of
1024x768.

## Speed

The game is bound by the main thread's emulated x86 code (100% of a big core;
the GPU idles at 250 MHz). With Box64's `BIGBLOCK=3 CALLRET=1`, WineD3D's
`HeapMaps/SysmemMaps/GLStateCache` and `WINE_FAST_MUTEX` (the other Wine
games' `env`) the first level's open area went from 16 to 26 fps, a
cinematic from 15 to 31. `fps_limit = 30`. The music is DirectMusic's
software synthesizer (`dmsynth`): its underrun messages in the log are
normal.

## Text

The fonts follow the screen's height and are made for 640x480: on the
device's 480 rows the briefing's small print is small whatever the mode
(a lower one is smaller still).

## Controls

The game's own keys are left as the profile has them (`Profiles/*.txt`,
`[Bindings]`: W A S D, Space jump, C duck, R reload, Q E lean, `[` `]`
weapons, Enter use, L flashlight, Tab mission, F6 quick save, F9 quick
load); the pad sends them as the other shooters do:

| Button | Action |
|---|---|
| left stick / right stick | W A S D / the mouse: look, the menus' pointer |
| R1 | fire (left button), click in the menus |
| L1 | reload (R) |
| A | use, talk (Enter), choose in the menus, "yes" in the dialogs |
| B | Esc: back in the menus, pause |
| X | crouch (C) |
| Y | jump (Space) |
| L2 / R2 | previous / next weapon (`[` `]`) |
| D-pad | up flashlight (L), down the last weapon (X), left / right lean (Q E); in the menus also the arrows: item up / down, a setting's value |
| Select | zoom (Z) |
| F1 | menu (Esc) |
| F2 / F3 | quick load (F9, asks "end the current game?": A) / quick save (F6) |
| F4 | mission (Tab) |

The menus go by the D-pad (the arrows), A (Enter) and B (Esc, the previous
menu), or by the mouse (the right stick, R1). `prepare.sh` unbinds the game's
own arrow keys in the profiles (turn, look up and down) so the D-pad's arrows
do not turn the player; Backspace is not "back" in the menus (tried).
B is Esc, not Space, because the menus' only way back is Esc: the jump is on Y.

Checked on the device (2026-12-06): moving, looking, weapon switch,
flashlight, fire, quick save ("Быстрое сохранение...") and quick load,
loading a saved game, the saved games in `/data/wine/games/nolf2/Save`.
Not checked: zoom, lean, crouch, the PDA/inventory, vehicles.

## Card

`writable = Profiles, Save, Custom, display.cfg, autoexec.cfg`: the game
writes its profile, saves and the display options; with `/games` read-only they
live in `/data/wine/games/nolf2` (the Wine games' copy).

## Cover

`cover-source.png`: the title and the scope of the main menu, put together
from two screenshots at 854x480.
