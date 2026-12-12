#!/bin/sh
# Fellowship's NVIDIA renderer requests D3DFMT_P8 for its 8-bit textures;
# WineD3D on the OGU2 cannot create that format. The opening movie also waits
# forever under Wine because its Windows Media callback never completes. The
# two guarded instruction patches below address both startup paths.
set -eu
: "${GAME_DIR:?}"

python3 - "$GAME_DIR/Fellowship.exe" <<'PY'
import pathlib
import sys

exe = pathlib.Path(sys.argv[1])
data = bytearray(exe.read_bytes())


def near(signature, expected, what):
    hits = [i for i in range(len(data)) if data.startswith(signature, i)]
    nearby = [i for i in hits if abs(i - expected) <= 0x1000]
    if len(nearby) != 1:
        raise SystemExit(
            f"prepare.sh: expected one {what} signature near {expected:#x}, found {len(nearby)}"
        )
    return nearby[0]


# The fixed version uses this mapper around file offset 0x3D2B6. Some No-CD
# builds move it; the instruction signature still identifies it uniquely.
mapper = bytes.fromhex("83 f9 08 75 06 b8")
site = near(mapper, 0x3D2B6, "8-bit texture mapper")
immediate = site + len(mapper)
value = int.from_bytes(data[immediate:immediate + 4], "little")
if value == 41:  # D3DFMT_P8
    data[immediate:immediate + 4] = (50).to_bytes(4, "little")  # D3DFMT_L8
    print("prepare.sh: 8-bit textures D3DFMT_P8 -> D3DFMT_L8")
elif value == 50:
    print("prepare.sh: 8-bit textures already use D3DFMT_L8")
else:
    raise SystemExit(f"prepare.sh: unexpected 8-bit texture format {value}")

# MoviePC::Update's state check. On this executable it is near file offset
# 0x7BA29; the bounded search also covers the shifted retail No-CD build.
movie_check = bytes.fromhex("8b 46 0c 83 e0 03 3c 03 0f 85")
movie_done = bytes.fromhex("eb 18 90 83 e0 03 3c 03 0f 85")
hits = [i for i in range(len(data)) if data.startswith(movie_check, i)]
nearby = [i for i in hits if abs(i - 0x7BA29) <= 0x1000]
if len(nearby) == 1:
    site = nearby[0]
    data[site:site + 3] = bytes.fromhex("eb 18 90")
    print("prepare.sh: Wine intro movie completion path enabled")
else:
    already = [i for i in range(len(data)) if data.startswith(movie_done, i)
               and abs(i - 0x7BA29) <= 0x1000]
    if len(already) != 1:
        raise SystemExit(f"prepare.sh: expected one movie state check, found {len(nearby)}")
    print("prepare.sh: Wine intro movie completion path already enabled")

exe.write_bytes(data)
PY
