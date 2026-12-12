# Painkiller

Painkiller (2004, People Can Fly), Akella's Russian edition as installed
(`games.manifest`, `[painkiller]`), on the GO Ultra under Wine.

- The recipe keeps the game, its Russian text and voices, and the complete
  campaign data. DirectX setup, documentation, editor files, and GameSpy
  Arcade are not needed for single-player.
- The recipe starts at 800×600. On OGU2, Painkiller changed itself to
  1024×768; bare_app scales that 4:3 image to the 640×480 screen. The game
  writes `Bin/config.ini` to `/data`, and campaign saves in `SaveGames` are
  redirected there too.
- Uses the same left-stick movement and right-stick mouse aim as the other
  OGU2 shooters. A/R1 fire, B opens the menu, X uses/interacts, Y jumps,
  L1 uses alternative fire, L2/N selects the previous weapon, and R2/M the
  next weapon. Painkiller reads the right stick as
  relative mouse motion; `cursor_speed` is 5.8 and the game sensitivity is 39.
  The D-pad navigates menus and also sends the game's arrow keys in a level.
- A 30 fps cap keeps frame pacing steady. The first cemetery level loaded
  and ran at 29–30 fps during combat. The D-pad moved the player and the
  right stick turned the view; R1 fired. No new script errors appeared
  during the movement and combat check.
- `prepare.sh` preserves these defaults on a fresh copy: N/M weapon cycling
  and mouse sensitivity 39, alongside the controller mapping in `wine.ini`.
- The installed Akella scripts assumed every animation filename had two
  dots and every floor had a footstep sound. Those assumptions stopped the
  first level and the first step, respectively. `prepare.sh` applies
  guarded, version-context-checked fixes to `Cache.lua` and `CPlayer.lua`.

The installation files are present in `lab/games/Painkiller`. The same two
script fixes and the recipe's Wine settings are installed on the OGU2. The
original card scripts are backed up at
`/data/sdk-backup/games-playability-2026-12-12/painkiller/`.
