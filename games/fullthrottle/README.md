# Full Throttle

Full Throttle (1995, LucasArts), the Windows edition 2.0 from 2002, as
installed in `lab/games/FullThrottle` (`games.manifest`, `[fullthrottle]`),
under Wine on the GO Ultra.

- Uses the Windows 2.0 executable and its `Resource` data directly; the
  DOS launcher, manual, and update notes are excluded.
- The Windows executable's CPU benchmark falsely reports 24 MHz under Wine
  on OGU2 and exits. `prepare.sh` changes its single 60 MHz lower-bound
  branch to continue; the patcher requires the original executable's exact
  checksum and is safe to run again.
- Starts in the game's original 640×480 mode, shown with its 4:3 aspect
  ratio. The left stick controls the mouse pointer for the adventure.
  Right stick and D-pad send arrow keys for the driving and bike sections.
- Saved games are stored in the Windows profile at
  `AppData/Roaming/LucasArts/Full Throttle` on `/data`.

On OGU2, the CPU refusal is gone: the game played its opening video, reached
the first scene, opened its Russian menu, and accepted pointer movement and
clicks from the controls. The original executable and cover are backed up at
`/data/sdk-backup/games-playability-2026-12-12/fullthrottle/`. Bike sections
and save/restore were not exercised in this check.
