# Swashbucklers: Blue vs. Grey

Akella's pirate game (2007, Direct3D 9) under Wine on the GO Ultra, 1C's
Russian edition «Головорезы: Корсары XIX века» as installed on Windows.
`[swash]` in `games/games.manifest`; `overlay/wine.ini` is the menu entry.

- **Box64.** Without `BOX64_DYNAREC_SAFEFLAGS=2` the game never reaches
  its menu: reading `XRes/ships/ships.csv` its CSV reader (GameSystem.dll,
  one recursion per line) never sees `clx::rstream::eof()` and recurses
  until the stack overflows (in clx.dll). With Box64's safe handling of
  the x86 flags the end is found (which flag its default handling gets
  wrong was not looked for; the cost is small: 120 fps in the tavern).
  The game's own MSVC 7.1 runtime is used (`dlls`), as Pirates! does.
- **Movies.** The Akella logo and the intro (XRes/videos, WMV through
  DirectShow and GStreamer into a texture of the game's own renderer). The
  intro stayed black (A or B went on to the menu): the game plays a movie
  until its position, kept as a float, is not below the duration, and at
  the logo's end both were an exact 19.16, float 19.1599998. Native quartz
  divides on the x87, which Direct3D sets to 24 bits, so both have a
  float's precision; wine-wow64 patch 0035 rounds the same way.
- **Screen.** The game's settings file, `Documents/My Games/Swashbucklers/
  settings` in the Wine user's profile: `overlay/profile` puts one there
  with 854x480 (16:9, in the game's own list) and the post effects off.
- **Frame rate.** 120 fps in the first tavern, 40-47 at its logos.
- **Controls.** The game's keys (its Settings > Controls): W A S D walk
  and steer the ship (left stick), the mouse attacks and aims (right
  stick the pointer; dialogs and menus are clicked by R1). R1 attack, fire
  (left button), L1 shooting mode, low blow (right button), A action,
  talk, block, also the next line of a dialogue (Space), B and F1 the menu
  (Esc), X switch cannon (Tab), Y steam engine (Left Shift), L2/R2 the
  perks Q/E (aim farther/closer at sea, super blows boxing), D-pad up/down
  sails up/down (R/F), left/right the perks Ctrl/Alt, F4 the character
  (I). Verified: menus, dialogues by A, the first fight's start.
- **Mouse as moves (`mouse = relative`, 2026-11-30).** The user: in a sea
  battle a pointer taken to the screen's edge could not be brought back,
  the camera turned for ever. The game reads the mouse by DirectInput
  (EventsLib.dll) and holds the Windows cursor (PiratesLib.dll calls
  SetCursorPos): bare_app_wine's absolute places then came as moves from
  the held point, every one again, as in Prince of Persia. With moves as
  moves (Wine 0025) the menu's pointer goes to the edge and comes back at
  once (checked on OGU2: menu, the load screen by R1, a dialogue's
  pointer). Not checked: a sea battle (no save at sea on OGU2). ogu-ctl's
  wfmove does not place this pointer in this mode (it ran to the corner):
  test by the stick.
- **The camera at sea (`edge_back = 16`, 2026-11-30, r18).** The user: in
  a sea battle "the camera turns and nothing controls it". At sea the game
  reads the Windows cursor; its aim is drawn inside the middle half of the
  screen (212..640 x 120..360 at 854x480), and while the cursor is past an
  edge of that frame the camera turns that way, faster and faster, and the
  game sets the cursor 7 pixels past that edge every frame (PiratesLib.dll,
  ICannonAim2D: SetCursorPos). Only a move of more than 7 pixels between
  two frames brings it back in: a mouse's flick. The right stick moved the
  cursor ~5 pixels a frame (cursor_speed 0.8; now 1.6, ~9 a frame at
  full), so it never got back, and let go the camera turned on. Measured
  on OGU1 by a Win32 probe in the game's prefix: the cursor held at
  647,263 while the camera turned. bare_app_wine's `edge_back` moves it in
  at once, to 16 pixels from where the game put it, when the stick no
  longer pushes that way (let go or pushed back); see
  `apps/bare_app/ports/wine/edge_back.h` for which axis counts as held.
