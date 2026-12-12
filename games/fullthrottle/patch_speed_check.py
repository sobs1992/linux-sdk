#!/usr/bin/env python3
"""Bypass Full Throttle 2.0's false low-CPU-speed refusal on the OGU2."""
import hashlib
import os
import sys

ORIGINAL = "ce1f765eb968cf241a46ba628f50c623"
PATCHED = "88abb6209ed6d890b2e13c6436b9a93d"
OFFSET = 0x1551


def fail(message):
    sys.exit("fullthrottle: " + message)


if len(sys.argv) != 2:
    fail("usage: patch_speed_check.py Full-Throttle.exe")
path = sys.argv[1]
with open(path, "rb") as f:
    data = bytearray(f.read())
digest = hashlib.md5(data).hexdigest()
if digest == PATCHED:
    print("fullthrottle: CPU check already patched")
    raise SystemExit(0)
if digest != ORIGINAL or data[OFFSET:OFFSET + 2] != b"\x7d\x20":
    fail("unexpected executable version; left unchanged")
data[OFFSET] = 0xEB  # JGE -> JMP: skip the erroneous <60 MHz exit branch
if hashlib.md5(data).hexdigest() != PATCHED:
    fail("patched checksum mismatch")
tmp = path + ".new"
try:
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
except OSError:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise
print("fullthrottle: skipped the false CPU-speed refusal")
