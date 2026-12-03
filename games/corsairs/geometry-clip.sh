#!/bin/sh
# geometry-clip.sh GEOMETRY.dll: the clip of a polygon by a plane in
# Корсары' MODULES/GEOMETRY.dll (function 0x100016f0) gets a stop.
#
# The function counts the polygon's vertices below the plane with one
# order of the sums (x*nx + z*nz + y*ny), then removes the vertices above
# it, up to the next one not above, with another (y*ny + z*nz + x*nx).
# With the x87 at single precision (Direct3D 8 sets it so on Windows, Box64
# computes in floats where it can) a vertex that lies on the plane can be
# below by the first order and above by the second: the removal finds no
# vertex to stop at, the count of vertices goes below zero and the
# moves of the array run through the memory after it. Under Wine the game
# then hangs or ends at sea or ashore, at random (two crashes on OGU2 in
# December 2026: a write to 0x05009000, the .reloc right after the DLL's
# data, at GEOMETRY.dll+0x1a3d).
#
# The change: when the removal has removed every vertex, the function
# returns 0, a polygon wholly above the plane (what it returns when the
# first count finds no vertex below). Two places of the code:
#   0x10001a63  cmp ebp,ebx; jge 0x100019d3; dec ebx; jmp 0x100019d3
#            -> cmp ebp,ebx; sbb ebx,0; test edi,edi; jle 0x10001a7a; jmp 0x100019d3
#               (ebx minus one when ebp < ebx, as the jge did; edi = count)
#   0x10001a7a  6 x nop (the padding after the function's ret)
#            -> pop ebp; xor ebx,ebx; jmp 0x10001a71; nop
#               (0x10001a71 is the function's own exit, eax = ebx)
# The file offset is the address minus 0x10000000 (.text at 0x1000 in both).
# A file already changed is left as it is; another version of the DLL is
# only told about (exit status 0: the game still runs as before).
# Tested by scripts/test-corsairs-clip.py.
set -e
f=${1:?usage: geometry-clip.sh GEOMETRY.dll}
[ -f "$f" ] || { echo "geometry-clip.sh: $f: no such file" >&2; exit 1; }

bytes() {	# OFFSET COUNT: the bytes of $f there, as "3b eb ..."
	dd if="$f" bs=1 skip=$(($1)) count=$2 2>/dev/null | od -An -tx1 | tr -s ' \n' '  ' | sed 's/^ //; s/ $//'
}

A_OLD="3b eb 0f 8d 68 ff ff ff 4b e9 62 ff ff ff"
A_NEW="3b eb 83 db 00 85 ff 7e 0e e9 62 ff ff ff"
B_OLD="90 90 90 90 90 90"
B_NEW="5d 33 db eb f2 90"

a=$(bytes 0x1a63 14)
b=$(bytes 0x1a7a 6)
if [ "$a" = "$A_NEW" ] && [ "$b" = "$B_NEW" ]; then
	echo "geometry-clip.sh: $f: already changed"
	exit 0
fi
if [ "$a" != "$A_OLD" ] || [ "$b" != "$B_OLD" ]; then
	echo "geometry-clip.sh: $f: another version of GEOMETRY.dll, left as it is" >&2
	exit 0
fi
# 0x1a65: sbb ebx,0; test edi,edi; jle +0x0e (7 bytes, octal for any printf)
printf '\203\333\000\205\377\176\016' | dd of="$f" bs=1 seek=$((0x1a65)) conv=notrunc 2>/dev/null
# 0x1a7a: pop ebp; xor ebx,ebx; jmp -0x0e (the sixth byte stays a nop)
printf '\135\063\333\353\362' | dd of="$f" bs=1 seek=$((0x1a7a)) conv=notrunc 2>/dev/null
[ "$(bytes 0x1a63 14)" = "$A_NEW" ] && [ "$(bytes 0x1a7a 6)" = "$B_NEW" ] || {
	echo "geometry-clip.sh: $f: the change did not read back" >&2
	exit 1
}
echo "geometry-clip.sh: $f: the clip by a plane stops when no vertex is left"
