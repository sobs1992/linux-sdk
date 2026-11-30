# Syberia

Syberia (2002, Microids; Virtools engine, Direct3D 7 through CKDX7Rasterizer,
Bink cinematics), the Russian edition 1.0, under Wine on the GO Ultra
(manifest `[syberia]`, wine.ini in `overlay/`).

- Runs as installed, no patch: the menus, subtitles and voices of the
  Russian edition; no CD check (the copy plays without a disc).
- 800x600 in 16-bit colour (the game's default Config.dat, made in My
  Documents on the first start), shown whole, 640x480 with bars at the
  sides: the scenes are the whole picture, nothing to crop.
- 30 fps steady (WINEBARE_FPS=1) in the scenes and the cinematics, the
  frame limit 30.
- Saved games: My Documents\Syberia Saves in the Wine prefix on /data.
- The cursor is on every stick and the D-pad (2026-11-29, as in The Book
  of Unwritten Tales, the user's choice): the left stick at full speed, the
  right stick and the D-pad slower. A the click, Y the right click (the
  inventory), B and F1 Esc (the inventory and menu, skipping a cinematic).
  The right stick was the mouse wheel before: three wheel steps did
  nothing in the notebook nor in a scene (2026-11-29, OGU2), so the wheel
  has no button now.
- X is the magnifier (2026-11-30, the user: the documents' text is too
  small): pressed, the screen at its own pixels (`zoom = 1.25`, 1.25 times
  the usual show, 800x480 of the 800x600), around the cursor, following it
  once it nears the view's edge; pressed again, the usual show. Clicks go
  where the cursor is, as without it. Off by itself when the game is
  minimised (F5), its quick menu opens (F6) or the screen goes off.
  Compared on the hotel's brochure ("Добро пожаловать в Валадилену!") with
  1.6 and 2 (blended, nearest pixel): the text is read at 1.25 already,
  sharp, with most of the page in view; 2 is bigger, softer, and needs the
  page panned: `lab/wip/game-fixes-2026-11-29/zoom/compare-sheet.png`.
