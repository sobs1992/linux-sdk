#!/usr/bin/env python3
"""Корсары' clip of a polygon by a plane (GEOMETRY.dll 0x100016f0) and its
change by games/corsairs/geometry-clip.sh, on the PC.

  scripts/test-corsairs-clip.py [GEOMETRY.dll]

The DLL defaults to the game's in lab/games/Corsairs. Builds
scripts/corsairs-clip-harness.c (i386, no C library), changes a copy of the
DLL with geometry-clip.sh and runs the function of both on the PC's own
x87, at single precision (Direct3D 8's, Box64's floats) and at double:
- runaway: a triangle whose only vertex below the plane is below by the
  function's first sum and above by its second (found by search): the
  unchanged function runs through the memory (SIGSEGV on the .reloc page,
  or killed by its alarm), the changed one returns 0;
- same: random polygons and planes (vertices on the plane among them, as
  a clip leaves them): where the unchanged function ends, the changed one
  gives the same result and the same vertices;
- script: geometry-clip.sh on a changed DLL changes nothing, on another
  DLL neither.
Exit status 0 when all passed.
"""
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SDK = os.path.dirname(HERE)
DLL = os.path.join(SDK, "lab", "games", "Corsairs", "Пираты Карибского Моря", "MODULES", "GEOMETRY.dll")
SCRIPT = os.path.join(SDK, "games", "corsairs", "geometry-clip.sh")
BASE, SIZE = 0x10000000, 0x99000
CW_SINGLE, CW_DOUBLE = 0x007f, 0x027f	# all exceptions masked, PC 24 / 53 bits
SAMPLES = 1500
failures = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]


def image(path):
    """the DLL from BASE to its .reloc, each section at its address"""
    d = open(path, "rb").read()
    pe = struct.unpack_from("<I", d, 0x3c)[0]
    nsec = struct.unpack_from("<H", d, pe + 6)[0]
    opt = struct.unpack_from("<H", d, pe + 20)[0]
    if struct.unpack_from("<I", d, pe + 24 + 28)[0] != BASE:
        sys.exit("%s: not based at 0x%x" % (path, BASE))
    img = bytearray(SIZE)
    for i in range(nsec):
        s = pe + 24 + opt + 40 * i
        va, raw_size, raw = struct.unpack_from("<III", d, s + 12)
        if va < SIZE:
            img[va:va + raw_size] = d[raw:raw + raw_size]
    return bytes(img)


def run(exe, img, cw, plane, verts):
    """(result, vertices) or the signal that ended the harness"""
    data = img + struct.pack("<II", cw, len(verts)) + struct.pack("<4f", *plane)
    data += b"".join(struct.pack("<3f", *v) for v in verts)
    p = subprocess.run([exe], input=data, capture_output=True, timeout=60)
    if p.returncode < 0:
        return -p.returncode
    if p.returncode != 0:
        sys.exit("harness exit %d" % p.returncode)
    res = struct.unpack_from("<i", p.stdout)[0]
    out = [struct.unpack_from("<3f", p.stdout, 4 + 12 * i) for i in range(16)]
    return res, out


def dists(plane, v):
    """the function's three sums at single precision: first count, prev
    check, removal"""
    nx, ny, nz, d = plane
    x, y, z = v
    a = f32(f32(f32(f32(x * nx) + f32(z * nz)) + f32(y * ny)) - d)
    c = f32(f32(f32(f32(z * nz) + f32(x * nx)) + f32(y * ny)) - d)
    b = f32(f32(f32(f32(y * ny) + f32(z * nz)) + f32(x * nx)) - d)
    return a, c, b


def on_plane(rng, plane):
    """a float vertex on the plane, give or take its last bits"""
    nx, ny, nz, d = plane
    x, z = f32(rng.uniform(-60, 60)), f32(rng.uniform(-60, 60))
    y = f32((x * nx + z * nz - d) / -ny)
    y = struct.unpack("<f", struct.pack("<i", struct.unpack("<i", struct.pack("<f", y))[0]
                                       + rng.randint(-2, 2)))[0]
    return (x, y, z)


def main():
    dll = sys.argv[1] if len(sys.argv) > 1 else DLL
    tmp = tempfile.mkdtemp(prefix="corsairs-clip-")
    try:
        test(dll, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d failed" % len(failures) if failures else "all passed")
    sys.exit(1 if failures else 0)


def test(dll, tmp):
    exe = os.path.join(tmp, "harness")
    subprocess.run(["gcc", "-m32", "-O2", "-nostdlib", "-static", "-ffreestanding", "-fno-pie",
                    "-no-pie", "-fno-stack-protector", "-o", exe,
                    os.path.join(HERE, "corsairs-clip-harness.c")], check=True)
    fixed = os.path.join(tmp, "GEOMETRY.dll")
    open(fixed, "wb").write(open(dll, "rb").read())
    subprocess.run(["sh", SCRIPT, fixed], check=True)
    old, new = image(dll), image(fixed)
    diff = [i for i in range(SIZE) if old[i] != new[i]]
    check(diff and min(diff) >= 0x1a63 and max(diff) <= 0x1a7f, "the change is within 0x1a63..0x1a7f (%d bytes)" % len(diff))

    # runaway: the plane of OGU2's crash, a vertex below by the first sum
    # and the prev check, above by the removal's
    plane = tuple(f32(v) for v in (0.11429142206907272, -0.9891954660415649, 0.0918138399720192, 0.21575258672237396))
    rng = random.Random(1)
    while True:
        v0 = on_plane(rng, plane)
        a, c, b = dists(plane, v0)
        if a < 0 and c <= 0 and b > 0:
            break
    tri = [v0, (0.0, -10.0, 0.0), (5.0, -10.0, 5.0)]
    r = run(exe, old, CW_SINGLE, plane, tri)
    check(r in (11, 14), "runaway: the unchanged function dies (signal %s)" % (r if isinstance(r, int) else "none, result %d" % r[0]))
    r = run(exe, new, CW_SINGLE, plane, tri)
    check(isinstance(r, tuple) and r[0] == 0, "runaway: the changed function returns 0 (%s)" % (r if isinstance(r, int) else r[0]))

    # same: random polygons, a third of their vertices on the plane
    rng = random.Random(2)
    same = differ = runaways = 0
    for i in range(SAMPLES):
        n = [rng.uniform(-1, 1) for _ in range(3)]
        ln = sum(c * c for c in n) ** 0.5
        pl = tuple(f32(c / ln) for c in n) + (f32(rng.uniform(-5, 5)),)
        cnt = rng.randint(3, 8)
        verts = [on_plane(rng, pl) if rng.random() < 0.35 else
                 tuple(f32(rng.uniform(-60, 60)) for _ in range(3)) for _ in range(cnt)]
        cw = CW_SINGLE if i % 2 == 0 else CW_DOUBLE
        a, b = run(exe, old, cw, pl, verts), run(exe, new, cw, pl, verts)
        if isinstance(a, int):
            runaways += 1
            if not (isinstance(b, tuple) and b[0] == 0):
                differ += 1
                print("  runaway sample %d: changed gives %s" % (i, b))
            continue
        if a == b:
            same += 1
        else:
            differ += 1
            print("  sample %d differs: %s / %s" % (i, a[0], b if isinstance(b, int) else b[0]))
    check(differ == 0, "same: %d polygons alike, %d runaways of the unchanged one ended by 0, %d differ"
          % (same, runaways, differ))

    # script: a second run and another DLL leave the files as they are
    before = open(fixed, "rb").read()
    p = subprocess.run(["sh", SCRIPT, fixed], capture_output=True, text=True)
    check(p.returncode == 0 and open(fixed, "rb").read() == before and "already" in p.stdout,
          "script: a changed DLL stays as it is")
    other = os.path.join(tmp, "other.dll")
    data = bytearray(open(dll, "rb").read())
    data[0x1a64] ^= 0xff
    open(other, "wb").write(data)
    p = subprocess.run(["sh", SCRIPT, other], capture_output=True, text=True)
    check(p.returncode == 0 and open(other, "rb").read() == data and "another version" in p.stderr,
          "script: another DLL stays as it is")


if __name__ == "__main__":
    main()
