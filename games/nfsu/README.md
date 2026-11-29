# Need for Speed: Underground

EA Black Box's racing game (2003, Direct3D 9) 1.4 under Wine on the GO
Ultra, with ThirteenAG's widescreen fix (loaded by the ASI loader, the
game's `dinput8.dll`) and the Russian translation. The source is Kron4ek's
Linux packaging, `NFSU_Linux.tar.xz`: `game_info/data` is the game
(`lab/games/NFSU`), `rus/` the Russian edition's files, never its own x86
Wine. `[nfsu]` in `games/games.manifest`; `overlay/wine.ini` is the menu
entry.

- **Russian.** `prepare.sh` copies `rus/` over the game: its `Speed.exe`,
  `Languages/English.bin` and `LanguageTextures.bin` (the text, in the
  English slot), `Global/GLOBALA.BUN`, the speech and the videos. Its
  `Subtitles/` (`.bat` and `.reg` files setting `Language`) is left out:
  `wine.ini` sets `Language=English` (the voices with no subtitles).
- **Screen.** 854x480: the widescreen fix renders at the desktop's size
  and fixes the HUD and the field of view. ~43 fps in a race, 60 in the
  menus. `prepare.sh` sets `SkipIntro = 1` (the EA and THX logos).
- **Frame rate.** A race takes both busy threads (the game's and
  WineD3D's) to the CPU's limit: 40-50 fps that come and go. bare_app's
  frame limit (`fps_limit = 30` in wine.ini, the default; Y on the tile,
  "Frame limit" changes it) holds it at an even 30.0 with the threads at
  ~75 and ~65 % instead.
- **Analog steering.** The left stick is a gamepad's: bare_app_wine's
  `stick = pad` and Wine's winebus patch 0026 make an Xbox 360-like HID
  pad, which the game sees by DirectInput (X axis steering, triggers on
  Z, buttons 0-9). Its buttons are laid out for the game's own joystick
  setup (Settings > Controls > Joystick): Button 0 gas, 1 brake and
  reverse (the defaults the other way round: swapped in the profile
  `overlay/save` gives, `player.cfg`, whose line for the pad lists them),
  2 look back, 3 camera, 4 nitrous, 5 handbrake, 6/7 gear down/up, 8
  reset the car. So A and R1 are gas, B and L1 brake, L2 handbrake, R2
  look back, X nitrous, Y camera, F2/F3 gears, F4 reset, F1 pause (Esc).
  The game writes its settings when it exits by its own menu (Esc, OK),
  not when its options screen closes.
- **Menus.** They take the pad's Button 0 (A) as Enter and 1 (B) as back,
  but neither its D-pad nor its stick: `dpad = arrows` (the keyboard's
  arrows, which also steer in a race). The right stick is the mouse: the
  item under the pointer is lit and A takes it. A press shorter than
  about a game frame or two can go unseen.
- **Sound.** The music is 22 kHz: Wine's DirectSound resamples it to the
  device's 48 kHz, since patch 0029 by a 16-point windowed sinc. Patch
  0005's linear interpolation left a hiss over it (images of the music
  20-30 dB under it above 11 kHz). In a race the music, engine and crashes
  together go over full scale all the time: patch 0030's limiter keeps
  the mix under it, as Windows' audio engine does (cut off, the peaks were
  heard as clicks). Its gain dropped at the peak itself, which in a race
  (85 s of 89 at the ceiling) still sounded clipped when sounds piled up:
  patch 0031 ramps the gain down over 1.3 ms before a peak, and wine.ini
  sets the game's `MixGain` to -6 dB (HKCU\Software\Wine\AppDefaults\
  Speed.exe\DirectSound), so the limiter seldom acts at all (no sample
  over 31500 in three minutes of racing). The sound is 6 dB quieter than
  before at the same volume. Since patch 0036 (2026-11-29) every
  DirectSound game's mix is kept 3 dB under full scale (the limiter's
  ceiling -3 dB, its ramp 4 ms): MixGain stays, so NFSU's peaks are
  lower still.
- **Profile.** The console cannot type a name, so `overlay/save` holds a
  fresh profile "player" (made by the game). The widescreen fix's
  `CustomUserFilesDirectoryInGameDir = save` puts profiles and saved
  games in `save/NFS Underground` of the game's directory instead of
  `C:\ProgramData`; `save` is writable in `wine.ini`, copied to
  `/data/wine/games/nfsu` on the first start and kept.
- **Kept out.** EA's uninstaller and the US patch's installer.
