# The Lord of the Rings: The Fellowship of the Ring

`[lotr-fellowship]` in `games/games.manifest`; 32-bit retail game under Wine on
the GO Ultra. `prepare.sh` fixes two startup paths seen on OGU2:

- The D3D8 format mapper asks for `D3DFMT_P8` (8-bit paletted textures), which
  WineD3D's NVIDIA-compatible device rejects. The recipe changes that format to
  `D3DFMT_L8` after checking the instruction signature and existing value.
- The intro movie waits for a Windows Media callback that Wine does not deliver.
  The recipe redirects the movie state check to the engine's normal completion
  path, so the game reaches its menu.

The recipe stops with an error if either signature is missing, ambiguous, or
already changed to an unexpected value. Both patches are idempotent. `wine.ini`
uses 640x480, caps the game at the panel's 60 Hz, and keeps saves writable under
`/data`; Box64/WineD3D settings follow the other OGU2 Direct3D games.

Verified on OGU2 (2026-12-12): starting from the previously black screen, the
Russian menu appeared and a new game loaded into the opening scene. The original
EXE was backed up at `/data/backups/lotr-fellowship/Fellowship.exe.before-l8`.
