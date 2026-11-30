#!/usr/bin/env python3
"""
chorefit.py PACK [--dry-run]: Buka's Russian lines of Tales of Monkey Island
heard to their end (games/monkey1/README.md, "Russian lines cut short").

The engine plays a line as a resource of a chore (the scene's timeline),
in a block as long as the English recording, and stops the voice at the
block's end: a Russian line longer than the English one was cut there
(measured on OGU2, 2026-11-30: chapter 1's "Ну хорошо! Погибель ЛеЧака..."
4.43 s heard for 3.58 s, its chore block 3.60). For every chore of the
chapter's data archive that has such a line, a copy of it goes into PACK
(a loose file there comes before the archive's, as Buka's voices do) with
each such line's block made as long as the Russian recording and 0.1 s:
its length, the end of its block and of its two curves (the play
position, the weight) moved together, and the chore's own length when the
block now ends after it (a chore of one line, a remark, ends with it and
stops its sound). Nothing else changes: the next
line keeps its time, so the longer one's end is under it (the lip
movement, timed to English, ends before the voice).

Only what is read for sure is written: the archive in plain or
deflate-chunked form (ttarch 8 as GOG has it; an encrypted directory,
chapters 3-5, is left alone and said), each line's record found by its
English length, its block by start, end (end - start = that length), a
"0"/"1" and a scale; a line that does not fit that is left as it is. A
chore already in PACK (Buka's own) is not touched. Run by prepare.sh at
the install; again it finds its copies there and writes nothing.
"""
import os
import re
import struct
import sys
import zlib

MARGIN = 0.1		# s after the Russian recording's end
SHORTER = 0.05		# a line this little longer is left


class Archive:
    """ttarch version 8, the directory plain (enc 0): its files' names and bytes"""

    def __init__(self, path):
        f = self.f = open(path, "rb")
        ver, enc, _, _, chunks = struct.unpack("<5I", f.read(20))
        if ver != 8:
            raise ValueError("%s: ttarch version %d" % (path, ver))
        if enc != 0:
            raise ValueError("%s: its directory is encrypted" % path)
        self.sizes = struct.unpack("<%dI" % chunks, f.read(4 * chunks)) if chunks else ()
        f.read(25)
        info_size = struct.unpack("<I", f.read(4))[0]
        if chunks:
            info = zlib.decompress(f.read(struct.unpack("<I", f.read(4))[0]), -15)
        else:
            info = f.read(info_size)
        if len(info) != info_size:
            raise ValueError("%s: its directory is %d bytes, not %d" % (path, len(info), info_size))
        self.base = f.tell()
        self.starts, p = [], self.base
        for s in self.sizes:
            self.starts.append(p)
            p += s
        self.cache = {}
        o = 0

        def u32():
            nonlocal o
            v = struct.unpack_from("<I", info, o)[0]
            o += 4
            return v

        def name():
            nonlocal o
            n = u32()
            s = info[o:o + n].decode("latin1")
            o += n
            return s
        for _ in range(u32()):
            name()	# folders
        self.files = {}
        for _ in range(u32()):
            nm = name()
            u32()
            off, size = u32(), u32()
            self.files[nm] = (off, size)
        if o != info_size:
            raise ValueError("%s: its directory not read whole" % path)

    def _chunk(self, i):
        if i not in self.cache:
            if len(self.cache) > 32:
                self.cache.clear()
            self.f.seek(self.starts[i])
            self.cache[i] = zlib.decompress(self.f.read(self.sizes[i]), -15)
        return self.cache[i]

    def read(self, name):
        off, size = self.files[name]
        if not self.sizes:
            self.f.seek(self.base + off)
            return self.f.read(size)
        out = b""
        while size > 0:
            i, r = divmod(off, 0x10000)
            c = self._chunk(i)[r:r + size]
            if not c:
                raise ValueError("%s: past its archive's end" % name)
            out += c
            off += len(c)
            size -= len(c)
        return out


def voice_length(data):
    """the length a voice's header says (.aud: Ogg in AudioData, .vox: Speex VoiceData)"""
    if data[:4] != b"ERTM":
        raise ValueError("not a Telltale stream")
    o = 8 + struct.unpack_from("<I", data, 4)[0] * 12
    if b"OggS" in data[:256]:
        return struct.unpack_from("<f", data, o + 8)[0]
    return struct.unpack_from("<f", data, o + 1)[0]


def lengths(pack, archive):
    """{line id: (English length, Russian length)} of the lines whose voice
    PACK holds as a loose file (Buka's) and the voice archive as well"""
    russian = {}
    for n in os.listdir(pack):
        m = re.fullmatch(r"(\d+)\.(aud|vox)", n)
        if m:
            with open(os.path.join(pack, n), "rb") as f:
                russian[int(m.group(1))] = voice_length(f.read(4096))
    out = {}
    for n in archive.files:
        m = re.fullmatch(r"(\d+)\.(aud|vox)", n)
        if m and int(m.group(1)) in russian:
            out[int(m.group(1))] = (voice_length(archive.read(n)[:4096]), russian[int(m.group(1))])
    return out


def f32(d, o):
    return struct.unpack_from("<f", d, o)[0]


def names(d):
    """(start, end, name) of the resource names in a chore (a string with its length before it)"""
    out = []
    for m in re.finditer(rb"[A-Za-z0-9_\-]{2,}\.(?:langres|anm|chore|prop|aud|vox|wav|d3dmesh|skl|scene|dlg|imap|style)", d):
        s = m.start()
        if s >= 4 and struct.unpack_from("<I", d, s - 4)[0] == m.end() - s:
            out.append((s, m.end(), m.group()))
    return out


def chore_length_at(d):
    """where the chore's own length is: after its name, in the header
    (ERTM classes, the name as a block, a word, the length)"""
    o = 8 + struct.unpack_from("<I", d, 4)[0] * 12
    bs, ln = struct.unpack_from("<II", d, o)
    if bs != ln + 8 or not d[o + 8:o + 8 + ln].endswith(b".chore"):
        return None
    return o + 8 + ln + 4


def fit(d, lines, log):
    """the chore D with each line of LINES ({id: (English, Russian)}) longer
    in Russian given that much time, and the chore as long as its longest
    block now (a chore of one line ends with it, and stops its sound):
    (bytes, [(id, old, new)]); (None, []) where it is not read for sure"""
    if d[:4] != b"ERTM":
        return None, []
    d = bytearray(d)
    at = chore_length_at(d)
    if at is None:
        log("  no chore length found, left")
        return None, []
    ns = names(d)
    done, changed, last = set(), [], 0.0
    for k, (pos, nend, nm) in enumerate(ns):
        m = re.fullmatch(rb"(\d+)\.langres", nm)
        if not m or nend + 4 > len(d):
            continue
        rid = int(m.group(1))
        if rid not in lines or rid in done:
            continue
        en, ru = lines[rid]
        L = f32(d, nend)
        if abs(L - en) > 0.02:
            continue	# not the line's record: its name inside one
        done.add(rid)
        new = ru + MARGIN
        if ru <= L + SHORTER:
            continue
        end = next((p for p, _, n in ns[k + 1:] if n != nm), len(d))
        block = None
        for o in range(nend + 4, end - 12):
            s, e = f32(d, o), f32(d, o + 4)
            if 0 <= s < e and abs((e - s) - L) < 0.002 and d[o + 8] in (0x30, 0x31) and f32(d, o + 9) > 0:
                block = (s, e)
                break
        if not block:
            log("  %d: no block found, left" % rid)
            continue
        S, E = block
        delta = S + new - E
        moved = 0
        for p in range(nend, end - 3):
            v = f32(d, p)
            if v == L:
                struct.pack_into("<f", d, p, new)
                moved += 1
            elif E - 0.001 <= v <= E:
                struct.pack_into("<f", d, p, v + delta)
                moved += 1
        if moved < 3:
            log("  %d: %d values only, left" % (rid, moved))
            return None, []
        changed.append((rid, L, new))
        last = max(last, S + new)
    if last > f32(d, at):
        struct.pack_into("<f", d, at, last)
    return bytes(d), changed


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    dry = "--dry-run" in sys.argv
    if len(a) != 1:
        sys.exit(__doc__)
    pack = a[0]
    data = [n for n in os.listdir(pack) if re.fullmatch(r"1_MonkeyIsland10\d_pc_data\.ttarch", n)]
    voice = [n for n in os.listdir(pack) if re.fullmatch(r"2_MonkeyIsland10\d_pc_voice\.ttarch", n)]
    if len(data) != 1 or len(voice) != 1:
        sys.exit("chorefit: %s: no data and voice archive of a chapter" % pack)
    try:
        arch = Archive(os.path.join(pack, data[0]))
        varch = Archive(os.path.join(pack, voice[0]))
    except ValueError as e:
        print("chorefit: %s: left as it is" % e)
        return
    lines = lengths(pack, varch)
    longer = {i: v for i, v in lines.items() if v[1] > v[0] + SHORTER}
    pat = re.compile(rb"(%s)\.langres" % b"|".join(str(i).encode() for i in sorted(longer)))
    chores = lines_fit = 0
    for n in sorted(arch.files):
        if not n.endswith(".chore"):
            continue
        dst = os.path.join(pack, n)
        if os.path.exists(dst):
            continue	# Buka's own, or written before
        d = arch.read(n)
        if not longer or not pat.search(d):
            continue
        out, changed = fit(d, longer, print)
        if not changed:
            continue
        chores += 1
        lines_fit += len(changed)
        if not dry:
            tmp = dst + ".tmp"
            with open(tmp, "wb") as f:
                f.write(out)
            os.replace(tmp, dst)
    print("chorefit: %s: %d lines of %d chores given their Russian length (%d lines longer in Russian)"
          % (pack, lines_fit, chores, len(longer)))


if __name__ == "__main__":
    main()
