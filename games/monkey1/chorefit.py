#!/usr/bin/env python3
"""
chorefit.py PACK [--mode=mixed|stretch|off] [--limit=PERCENT] [--dry-run]:
Buka's Russian lines of Tales of Monkey Island heard to their end
(games/monkey1/README.md, "Russian lines cut short"). The mode also from
TOMI_VOICE_FIT, the limit from TOMI_VOICE_LIMIT (default mixed, 12):

  mixed    each such line's voice played faster (its pitch kept,
           voicefit.py) as much as its block needs, LIMIT % at most, and
           what is still longer given its time in the chore as below;
           without ffmpeg (the board) the voices as they are: as stretch,
           and said (voices made faster before are kept)
  stretch  only the chores' time made longer (below)
  off      everything of this script's taken back

A voice made faster is kept as it was in GAME_DIR/voicefit/orig (beside
PACK) and put back from there by stretch and off; voicefit/state.txt names
the voices made faster and the chores written. Any mode from what another
left: the voices' originals and the archive are what it starts from.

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
chapters 3 and 4: their chores left, said), each line's record found by its
English length, its block by start, end (end - start = that length), a
"0"/"1" and a scale; a line that does not fit that is left as it is. A
chore already in PACK (Buka's own) is not touched. Run by prepare.sh at
the install; again it finds its files there and writes nothing.
"""
import hashlib
import importlib.util
import os
import re
import struct
import sys
import zlib

MARGIN = 0.1		# s after the Russian recording's end
SHORTER = 0.05		# a line this little longer is left
TEMPO_MARGIN = 0.03	# s: a voice made faster ends this much before its block
LIMIT = 12.0		# %: at most this much faster (TOMI_VOICE_LIMIT, --limit=)
MODES = ("mixed", "stretch", "off")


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


def lengths(pack, archive, state=None):
    """{line id: (English length, Russian length)} of the lines whose voice
    PACK holds as a loose file (Buka's) and the voice archive as well; the
    Russian length the original's (STATE's copy of a voice made faster)"""
    russian = {}
    for n in os.listdir(pack):
        m = re.fullmatch(r"(\d+)\.(aud|vox)", n)
        if m:
            russian[int(m.group(1))] = voice_length(state.original(pack, n)[:4096] if state else
                                                    open(os.path.join(pack, n), "rb").read(4096))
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


def md5(b):
    return hashlib.md5(b).hexdigest()


def put(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class State:
    """the install's own record (GAME_DIR/voicefit/, next to Pack): the
    originals of the voices made faster (orig/), and in state.txt each such
    voice's tempo and md5 and each chore written into Pack with its md5. A
    voice whose original is in orig/ is this script's to rewrite or put
    back; a chore is this script's when state.txt has it, or when it is
    what the stretch would write (chapters 1-2 of cards written before the
    record, 2026-11-30)"""

    def __init__(self, pack, dry):
        self.dir = os.path.join(os.path.dirname(os.path.abspath(pack)), "voicefit")
        self.orig = os.path.join(self.dir, "orig")
        self.file = os.path.join(self.dir, "state.txt")
        self.dry = dry
        self.voices, self.chores = {}, {}
        try:
            with open(self.file, encoding="ascii") as f:
                for ln in f:
                    w = ln.split()
                    if len(w) == 4 and w[0] == "voice":
                        self.voices[w[1]] = (float(w[2]), w[3])
                    elif len(w) == 3 and w[0] == "chore":
                        self.chores[w[1]] = w[2]
        except FileNotFoundError:
            pass

    def original(self, pack, name):
        p = os.path.join(self.orig, name)
        with open(p if os.path.exists(p) else os.path.join(pack, name), "rb") as f:
            return f.read()

    def save(self):
        if self.dry:
            return
        lines = ["voice %s %.4f %s\n" % (n, t, m) for n, (t, m) in sorted(self.voices.items())]
        lines += ["chore %s %s\n" % (n, m) for n, m in sorted(self.chores.items())]
        if lines:
            text = "".join(lines).encode()
            try:
                with open(self.file, "rb") as f:
                    if f.read() == text:
                        return
            except FileNotFoundError:
                pass
            os.makedirs(self.dir, exist_ok=True)
            put(self.file, text)
        else:
            for p in (self.file, self.orig, self.dir):
                try:
                    (os.rmdir if p != self.file else os.remove)(p)
                except OSError:
                    pass


def tools():
    """voicefit.py (next to this file) when its tools are here, or None"""
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("voicefit", os.path.join(here, "voicefit.py"))
    vf = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(vf)
    except (ImportError, OSError):
        return None	# a Python without ctypes, no voicefit.py
    return vf if vf.available() else None


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    opt = dict(x[2:].partition("=")[::2] for x in sys.argv[1:] if x.startswith("--"))
    dry = "dry-run" in opt
    mode = opt.get("mode") or os.environ.get("TOMI_VOICE_FIT") or "mixed"
    limit = float(opt.get("limit") or os.environ.get("TOMI_VOICE_LIMIT") or LIMIT)
    if len(a) != 1 or mode not in MODES or not 0 <= limit <= 50:
        sys.exit(__doc__)
    pack = a[0]
    data = [n for n in os.listdir(pack) if re.fullmatch(r"1_MonkeyIsland10\d_pc_data\.ttarch", n)]
    voice = [n for n in os.listdir(pack) if re.fullmatch(r"2_MonkeyIsland10\d_pc_voice\.ttarch", n)]
    if len(data) != 1 or len(voice) != 1:
        sys.exit("chorefit: %s: no data and voice archive of a chapter" % pack)
    try:
        varch = Archive(os.path.join(pack, voice[0]))
    except ValueError as e:
        print("chorefit: %s: left as it is" % e)
        return
    try:
        arch = Archive(os.path.join(pack, data[0]))
    except ValueError as e:
        # chapters 3 and 4: the data archive's directory (and its chunks) are
        # encrypted, the voices' archive is not: the English lengths are
        # known, the chores are not read. In mixed the voices longer than
        # their English recording are made faster as if each had a block of
        # that length (1613 of chapter 1's 1637 lines have, to 0.01 s); what
        # is still longer is cut as before
        print("chorefit: %s: no chore read%s" % (e, ", the voices only made faster" if mode == "mixed" else ""))
        arch = None
    st = State(pack, dry)
    files = {}		# line id -> its voice's file name in PACK
    for n in os.listdir(pack):
        m = re.fullmatch(r"(\d+)\.(aud|vox)", n)
        if m:
            files[int(m.group(1))] = n
    lines = lengths(pack, varch, st)
    longer = {i: v for i, v in lines.items() if v[1] > v[0] + SHORTER}
    pat = re.compile(rb"(%s)\.langres" % b"|".join(str(i).encode() for i in sorted(longer)))
    # the chores with such a line, and the stretch of each (the lines' original lengths)
    chores, stretched, in_chores = {}, {}, set()
    if arch is None:
        in_chores = set(longer)
    for n in sorted(arch.files if arch else ()):
        if not n.endswith(".chore"):
            continue
        d = arch.read(n)
        if not longer or not pat.search(d):
            continue
        out, changed = fit(d, longer, lambda s: None)
        if changed:
            chores[n], stretched[n] = d, out
            in_chores.update(i for i, _, _ in changed)
    # the voices: in "mixed" each line of a chore as much faster as its
    # block needs (its end TEMPO_MARGIN before the block's), LIMIT at most
    vf, said, made, kept, back = None, False, 0, 0, 0
    tempo = {}
    if mode == "mixed":
        for i in sorted(in_chores):
            en, ru = longer[i]
            tempo[i] = round(min(ru / (en - TEMPO_MARGIN), 1 + limit / 100), 4)
    left = set(st.voices) | (set(os.listdir(st.orig)) if os.path.isdir(st.orig) else set())
    for i in sorted(set(longer) | {int(n.split(".")[0]) for n in left if n.split(".")[0].isdigit()}):
        n = files.get(i)
        if not n:
            continue
        path, keep = os.path.join(pack, n), os.path.join(st.orig, n)
        cur = open(path, "rb").read()
        if i in tempo and n in st.voices and st.voices[n][0] == tempo[i] and md5(cur) == st.voices[n][1] \
                and os.path.exists(keep):
            kept += 1
            continue
        if i in tempo:
            if vf is None and not said and not dry:
                vf, said = tools(), True
                if vf is None:
                    print("chorefit: no ffmpeg with libvorbis (and libspeex) here: the lines given their"
                          " time in the chores only, none made faster")
            new = None
            if dry:		# what would be: not encoded
                st.voices[n] = (tempo[i], "-")
                made += 1
                continue
            if vf:
                orig = st.original(pack, n)
                try:
                    new = vf.shorter(orig, tempo[i])[0]
                except (RuntimeError, ValueError) as e:
                    print("chorefit: %s: %s, not made faster" % (n, e))
            if new is not None:
                if not dry:
                    if not os.path.exists(keep):
                        os.makedirs(st.orig, exist_ok=True)
                        put(keep, cur)
                    put(path, new)
                st.voices[n] = (tempo[i], md5(new))
                made += 1
                continue
        # not faster (any more): the original back
        if os.path.exists(keep):
            if not dry:
                put(path, open(keep, "rb").read())
                os.remove(keep)
            back += 1
        st.voices.pop(n, None)
    # the chores, each line given what its voice now is
    now = {}
    for i, (en, ru) in longer.items():
        n = files[i]
        if n in st.voices and not dry:
            with open(os.path.join(pack, n), "rb") as f:
                ru = voice_length(f.read(4096))
        elif n in st.voices:
            ru = ru / tempo[i]
        now[i] = (en, ru)
    still = {i: v for i, v in now.items() if v[1] > v[0] + SHORTER}
    wrote = removed = lines_fit = n_chores = 0
    names = set(chores) | set(st.chores)
    for n in sorted(names):
        dst = os.path.join(pack, n)
        have = open(dst, "rb").read() if os.path.exists(dst) else None
        out = None
        if mode != "off" and n in chores and still:
            out, changed = fit(chores[n], still, print)
            if not changed:
                out = None
            else:
                n_chores += 1
                lines_fit += len(changed)
        if have is not None and n not in st.chores and have != stretched.get(n) and have != out:
            continue	# Buka's own: never touched
        if out is not None:
            if have != out:
                if not dry:
                    put(dst, out)
                wrote += 1
            st.chores[n] = md5(out)
        else:
            if have is not None:
                if not dry:
                    os.remove(dst)
                removed += 1
            st.chores.pop(n, None)
    st.save()
    print("chorefit: %s: %s; %d lines longer in Russian, %d of them in chores%s; %d made faster (%d written, %d"
          " as before, %d put back), %d lines of %d chores given more time (%d chores written, %d removed)"
          % (pack, mode if mode != "mixed" else "mixed, %g%% faster at most" % limit, len(longer), len(in_chores),
             " (not read: taken as all)" if arch is None else "", len(st.voices), made, kept, back, lines_fit, n_chores, wrote, removed))


if __name__ == "__main__":
    main()
