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

14-21 fps in the first level (10-12 before the two Mesa settings below),
60 in the menus and videos; `fps_limit = 30`. Measured by bare_app's
`/run/bare_app/state.json` ("fps") at the same place, 20 s each.

1. **DirectInput.** The main thread was 91% busy, every stack taken of it
   in `GetDeviceStatus`: Wine makes the device to answer, and a keyboard's
   making asks the name of every key; the game asks before each input it
   reads. Wine patch 0040 keeps the answer for a second: the main thread is
   ~40% busy and waits for the renderer.
2. **Texture copies on the CPU.** `wined3d_cs` then spent half of its time
   asleep in `panfrost_ioctl_wait_bo` with the GPU 37% busy: WineD3D copies
   the game's render targets by `glCopyImageSubData`, and panfrost's
   `resource_copy_region` is `util_resource_copy_region`, a CPU map and
   memcpy that flushes and waits for the GPU. `MESA_EXTENSION_OVERRIDE=
   -GL_ARB_copy_image` hides the extension: WineD3D blits on the GPU
   instead. 10.7 -> 12.7 fps alone.
3. **WoW64 buffer map copies.** `wow64_map_buffer`/`wow64_unmap_buffer` in
   Wine's opengl32 copied every mapped GL buffer below 4 GiB and back (75000
   page faults in 5 s on `wined3d_cs`). `PAN_MMAP_WINDOW` (Mesa patch 0005,
   as Knights of the Temple) maps panfrost's buffers there: 22 faults.
   With 2: 12.7 -> 14.4 fps.
4. **Fewer passes and draws.** The profile (`overlay/profile`, copied into
   `AppData/Roaming/Doublefine/BrutalLegend` where the player has no file)
   starts with shadows, SSAO and depth of field off and the screen's
   854x480; `Data/Config/Buddha.cfg` shortens the engine's detail ranges
   (`detailCullingScale` 0.5, `ambmeshDensityScale` 0.3,
   `ambmeshCullingScale` 3, `meshLODScale` 0.75, `shadowRangeScale` 0.5;
   the defaults are in `BuddhaDefault.cfg`).

5. **Submits with fewer BOs** (Mesa patch 0007): each of a batch's two
   submits (vertex/tiler, fragment) took all ~40 resource BOs of the batch;
   the kernel locks and fences each. Each now takes its stage's: 15.5 ->
   16.2 fps (with the shorter detail ranges of the card's test Buddha.cfg).

Now `wined3d_cs` is 100% busy (perf, cpu-clock): emulated WineD3D 46%
(`[JIT]`: wowbox64 writes no perf map, so its functions are not named),
Mesa 27% (`panfrost_emit_const_buf`, the BO cache, `panfrost_draw_vbo`),
the kernel 17% (panfrost's job submits: a reservation and a fence per BO).
No gain: Box64 `SAFEFLAGS=0 FASTNAN=1 FASTROUND=1`.

### The emulated WineD3D, by name

wowbox64 patch 0006 writes Box64's perf map under WoW64:
`BOX64_DYNAREC_PERFMAP=1` in `env`, then on the device
`ln -s /data/wowbox64-perf-<Windows pid>.map /tmp/perf-<pid>.map`, `perf
record -e cpu-clock -t <wined3d_cs tid>`, `perf report --sort sym --dsos
"[JIT] tid <pid>"`: the samples are named by x86 addresses; the process's
`maps` give the module, `llvm-addr2line -f` on the build's PE file
(`dlls/<name>/i386-windows/`, at ImageBase + offset) the function. The map
slows the dynarec's compiling and grows to ~56 MB: off in the recipe.

2026-12-06, the first level, `wined3d_cs` (JIT 48% of it): wined3d.dll
31.6%, ucrtbase 7.1% (`memmove` 5.9%), opengl32 2.9%; the top WineD3D
functions `shader_glsl_load_constants_f` 3.6%, `draw_primitive` 2.3%,
`shader_glsl_apply_draw_state` 1.2%, `gl_cache_glUniform4fv` 1.1%, then a
long tail under 1% each: the cost is per draw and per shader constant, no
one place to fix.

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
