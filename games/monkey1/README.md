# Tales of Monkey Island, chapters 1-5

Telltale's game (2009, Direct3D 9) under Wine on the GO Ultra: the GOG
edition, in Russian. Each chapter is its own program and its own entry in
games.manifest: monkey1 ... monkey5, each with its `overlay/wine.ini` (the
same settings; this directory's explains them).

| Entry | Chapter | Program |
|---|---|---|
| monkey1 | Launch of the Screaming Narwhal | MonkeyIsland101.exe |
| monkey2 | The Siege of Spinner Cay | MonkeyIsland102.exe |
| monkey3 | Lair of the Leviathan | MonkeyIsland103.exe |
| monkey4 | The Trial and Execution of Guybrush Threepwood | MonkeyIsland104.exe |
| monkey5 | Rise of the Pirate God | MonkeyIsland105.exe |

GOG's `Launcher.exe` (a page to pick a chapter) is not copied: each
chapter starts its own program. GOG's programs start the game itself,
without Telltale's HTML launcher, so Wine Gecko is not needed.

## Russian

The installation is GOG's with Buka's Russian files put in each chapter's
`Pack`: the voices (`<number>.aud`, Ogg Vorbis; chapter 1 also `.vox`),
the font, the textures with writing (chapter titles, signs) and a few
scenes. The Russian text is in GOG's archives already (`russian.langdb`
next to `english.langdb`).

Which text the engine shows it takes from the registry, what its
installer wrote: `HKLM\Software\Telltale Games\MonkeyIsland10N.exe`,
`Language` (GOG's installer: `english`). Each wine.ini sets it to
`russian` on each start (`reg` lines, bare_app_wine runs Wine's `reg`);
without it the menus and subtitles are English.

## Russian lines cut short

The user: Russian lines do not play to their end. Measured on OGU2
(2026-11-30, the sound recorded after alsa-lib's route, chapter 1's
opening): the engine plays a line as a resource of a chore (the scene's
timeline) in a block as long as the English recording (`<id>.langres` in
the chore, its length the English voice's to 0.01 s for 1613 of 1637
lines of chapter 1) and stops the voice at the block's end, or when a chore
of one line ends. Buka's recordings are longer than the English ones for
580 lines of chapter 1 (more than 0.05 s; 192 by more than 0.5 s) and 748
of chapter 2: those were cut ("Ну хорошо! Погибель ЛеЧака..." 4.43 s,
heard for 3.58 s; LeChuck's "Хар-хар-ха-а-арр!" on the deck 4.61 s, heard
for 2.12 s). The game's sound path (FMOD Ex through WASAPI, Wine's
mmdevapi and winealsa: not DirectSound) plays the shorter lines whole: the
cut is the edition's, the same on Windows.

`chorefit.py` (each chapter's prepare.sh, at the install) has three ways
(`TOMI_VOICE_FIT`, the manifest's `env =`; `--mode=`):

- `mixed` (the default): each such voice is played faster, its pitch kept
  (`voicefit.py`: ffmpeg's atempo, a WSOLA; re-encoded as the edition's:
  Vorbis at its rate and at least its bitrate and a fifth, Speex frames at
  its mode, the codec's delay taken off), as much as its block needs to end
  0.03 s before the block's end, 12 % at most (`TOMI_VOICE_LIMIT`); what is
  still longer gets its time in the chore as `stretch` does. Chapter 1: of
  572 longer lines in chores 241 fit by speed alone, the other 331 are
  12 % faster and still 0.31 s longer on average (295 places in 258
  chores given more time); chapter 2: 294 of 732 (438 left, 0.29 s).
- `stretch`: only the chores: every chore with such a line copied into
  `Pack` (a loose file there comes before the archive's, as Buka's voices
  do), the line's block made as long as the Russian recording and 0.1 s:
  its length, its block's end, its two curves' last keys, and the chore's
  own length when the block now ends after it. Nothing else changes; the
  next line keeps its time, so the end of a longer line is heard under it
  (the mouth, timed to English, stops before the voice). Chapter 1: 660
  lines in 486 chores, chapter 2: 801 in 515.
- `off`: everything of the script's taken back.

A voice made faster is kept as it was in `voicefit/orig/` beside `Pack`
(the game does not read it); `voicefit/state.txt` names the voices made
faster and the chores written. Any way can follow any other: it starts
from the archives and those originals, and writes only what differs
(again: nothing). On the board (no ffmpeg) `mixed` does what `stretch`
does and says so; voices made faster before are kept.

Chapters 3 and 4: the data archive's directory and chunks are encrypted
(Blowfish), its chores not read; the voices' archive is not, so `mixed`
makes the voices faster as if each line had a block of its English length
(as almost all of chapter 1's have), no chore changed; the rest is cut as
before. Chapter 5's archive is open: done as 1 and 2 (Buka's three chores
in its Pack left).

A card written before: the sets are made on the PC and put on it
(`voicesets.py build SRC_PACK OUT`, then `voicesets.py push HOST OUT
/games/monkeyN [mode]`: copied to `/data/tomi-voice/monkeyN/` on the
board, the card's files kept once in `before/`, the set put by
`voiceset.sh` through card-rw and checked by md5). On the board,
`/data/tomi-voice/voiceset.sh /data/tomi-voice/monkeyN/<mixed|stretch|off|before>
/games/monkeyN` switches (the game not running).

## Settings

Each chapter starts at 800x600 and quality 7: its wine.ini has
`profile = profile`, and bare_app_wine copies
`profile/Documents/Telltale Games/monkeyN/prefs.prop` (the game's own
settings file, as it wrote it on Quit after those were chosen in Settings >
Graphics, no saved game in it) into the Wine user's Documents when the
chapter has none there yet. The player's later changes stay: a file
already there is never replaced. Without it a new chapter starts at
1024x768 and quality 9 (all five, 2026-11-16): about a third slower, the
menus between black bars.

The game keeps its settings when it is left by its menu (Quit), not when
it is killed. They are in
`/data/wine/prefix/drive_c/users/root/Documents/Telltale Games/monkeyN/prefs.prop`
(the directory's name, as Wine has no `SaveGameFolderName` in the
registry), with the saved games; the file also names the last saved game,
so a copy from a played chapter does not belong in `profile/`. To make
one: move the chapter's directory there aside, start the chapter, choose
the settings, Apply, Quit, take its `prefs.prop`.

At 800x600 wine.ini shows the 16:9 picture on the whole screen; at
640x480 and 1024x768 it is shown whole, between black bars.

This edition shows a black world at quality 1-6 (it draws its scene into
a texture and never puts it on the screen); wine.ini's
`WINE_D3D9_SHOW_LOST_SCENE=1` (Wine patch 0022) shows that texture. 7 and
above draw the scene themselves, with more detail. In the first scene at
800x600 both ran at ~40 fps, with `NoMultisample=1` (Wine patch 0021): the
game takes a multisampled back buffer when offered one, and with it
quality 7 ran at 19 fps.

The text (Buka's font) is thin at 800x600: some strokes are lost, the
same at every quality.

## Speed

On the GO Ultra at 800x600 and quality 7 (bare_app's frame counter,
`BARE_APP_SYSMON=frames`, 2026-11-15/16):

| Chapter | Scene | fps |
|---|---|---|
| 1 | first scene (Continue from the prologue's autosave) | 37-39 |
| 2 | opening cutscene / sea battle | 60 / 46 |
| 3 | opening cutscene / first scene | 36-57 / 55 |
| 4 | opening cutscene / courtroom | 60 / 37-56 |
| 5 | opening cutscene / first scene (graveyard) | 46 / 57-59 |

A change of scene still hitches for ~0.4 s: the game's own code (x86
under Box64) after Wine patch 0023 took the directory reads of FAT out
(the kernel had 37 % of the main thread there, 2 % after).

The game's Quit ends it with exit code 1 (Pirates! too); bare_app_wine
takes any exit code as a normal end, so bare_app shows no error (only a
Wine killed by a signal counts as a failure).
