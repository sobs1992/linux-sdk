#!/usr/bin/env python3
"""Tales of Monkey Island's Russian lines fitted to their chores
(games/monkey1/chorefit.py, voicefit.py), on a copy of chapter 1 or 2:
its two archives and the voices of some lines (each kind: made faster
only, faster and given time, not longer; .aud and .vox where the chapter
has them). Every mode in turn, from what the one before left:

- mixed: a voice is made faster LIMIT at most (its samples and its header's
  length), its original kept byte for byte in voicefit/orig; every longer
  line ends within its block in every chore it is in (the chore's copy in
  Pack, else the archive's) as SHORTER allows; the lines not longer are not
  touched; again: nothing written;
- stretch: the voices the edition's again, the chores what stretch writes
  on a fresh copy;
- off: every file as the copy began, nothing more in Pack, no voicefit;
- mixed without ffmpeg: the stretch's chores and a word of it; then mixed
  with it and again without it: the faster voices kept.

TOMI_PACK: a chapter's Pack (only read; the test is skipped without it).
TOMI_TOOLS: the directory of chorefit.py and voicefit.py (default the
repository's; a mutated copy for the mutation check).
"""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.environ.get("TOMI_TOOLS") or os.path.join(SDK, "games", "monkey1")
SRC = os.environ.get("TOMI_PACK")
sys.path.insert(0, TOOLS)
import chorefit  # noqa: E402
import voicefit  # noqa: E402

LIMIT = 12.0


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def tree(d):
    out = {}
    for root, _, names in os.walk(d):
        for n in names:
            p = os.path.join(root, n)
            out[os.path.relpath(p, d)] = (md5(p), os.stat(p).st_mtime_ns)
    return out


def samples(d):
    """a voice's decoded samples and rate"""
    if voicefit.is_vox(d):
        pcm, rate, _, _ = voicefit.vox_decode(d)
        return len(pcm) // 2, rate
    i = d.find(b"OggS")
    ch, rate, _ = voicefit._vorbis_id(d[i:])
    return len(voicefit._ff(["-i", "-", "-f", "s16le", "-ac", "1", "-"], d[i:])) // 2, rate


@unittest.skipUnless(SRC and os.path.isdir(SRC), "TOMI_PACK: a chapter's Pack")
class VoiceFit(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tomi-voicefit-")
        cls.game = os.path.join(cls.tmp, "game")
        cls.pack = os.path.join(cls.game, "Pack")
        os.makedirs(cls.pack)
        names = os.listdir(SRC)
        arch = [n for n in names if re.fullmatch(r"[12]_MonkeyIsland10\d_pc_(data|voice)\.ttarch", n)]
        for n in arch:
            shutil.copyfile(os.path.join(SRC, n), os.path.join(cls.pack, n))
        data = chorefit.Archive(os.path.join(cls.pack, [n for n in arch if "data" in n][0]))
        voice = chorefit.Archive(os.path.join(cls.pack, [n for n in arch if "voice" in n][0]))
        lines = chorefit.lengths(SRC, voice)
        files = {int(n.split(".")[0]): n for n in names if re.fullmatch(r"\d+\.(aud|vox)", n)}
        longer = {i: v for i, v in lines.items() if v[1] > v[0] + chorefit.SHORTER}
        # the lines of chores: which are in one for sure (stretch's own reading)
        in_chores = set()
        pat = re.compile(rb"(%s)\.langres" % b"|".join(str(i).encode() for i in sorted(longer)))
        cls.chore_names = []
        for n in sorted(data.files):
            if n.endswith(".chore"):
                d = data.read(n)
                if pat.search(d):
                    _, ch = chorefit.fit(d, longer, lambda s: None)
                    in_chores.update(i for i, _, _ in ch)
        need = lambda en: en - chorefit.TEMPO_MARGIN
        pick = []
        for ext in ("aud", "vox"):
            fast = [i for i in sorted(in_chores) if files[i].endswith(ext) and longer[i][1] / need(longer[i][0]) <= 1.10]
            capped = [i for i in sorted(in_chores) if files[i].endswith(ext) and longer[i][1] / need(longer[i][0]) > 1.30]
            pick += fast[:4] + capped[:4]
        short = [i for i in sorted(lines) if i not in longer and i in files][:4]
        cls.fast = {i for i in pick if longer[i][1] / need(longer[i][0]) <= 1.10}
        cls.longer = {i: longer[i] for i in pick}
        cls.short = short
        cls.files = {i: files[i] for i in pick + short}
        for i, n in cls.files.items():
            shutil.copyfile(os.path.join(SRC, n), os.path.join(cls.pack, n))
        cls.data = data
        cls.start = tree(cls.game)
        assert cls.fast and len(cls.fast) < len(pick), (cls.fast, pick)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def run_fit(self, mode, path=None):
        env = dict(os.environ)
        if path is not None:
            env["PATH"] = path
        env.pop("TOMI_VOICE_FIT", None)
        env.pop("TOMI_VOICE_LIMIT", None)
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(TOOLS, "chorefit.py"), self.pack,
                            "--mode=" + mode, "--limit=%g" % LIMIT], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def chore(self, n):
        p = os.path.join(self.pack, n)
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read()
        return self.data.read(n)

    def check_blocks(self):
        """every longer line's voice ends within each of its blocks (SHORTER allowed)"""
        seen = set()
        for n in sorted(self.data.files):
            if not n.endswith(".chore"):
                continue
            d = self.chore(n)
            for pos, end, nm in chorefit.names(d):
                m = re.fullmatch(rb"(\d+)\.langres", nm)
                if not m or int(m.group(1)) not in self.longer:
                    continue
                i = int(m.group(1))
                L = chorefit.f32(d, end)
                if abs(L - self.longer[i][0]) > 0.02 and L < self.longer[i][0]:
                    continue	# not the line's record (as fit reads it)
                with open(os.path.join(self.pack, self.files[i]), "rb") as f:
                    ru = chorefit.voice_length(f.read(4096))
                self.assertLessEqual(ru, L + chorefit.SHORTER + 1e-4, "%d in %s: %.3f s, its block %.3f" % (i, n, ru, L))
                seen.add(i)
        self.assertEqual(seen, set(self.longer))

    def check_short_untouched(self):
        for i in self.short:
            n = self.files[i]
            self.assertEqual(md5(os.path.join(self.pack, n)), self.start["Pack/" + n][0], n)

    def check_mixed(self):
        orig_dir = os.path.join(self.game, "voicefit", "orig")
        for i, (en, ru) in self.longer.items():
            n = self.files[i]
            keep = os.path.join(orig_dir, n)
            self.assertTrue(os.path.exists(keep), n)
            self.assertEqual(md5(keep), self.start["Pack/" + n][0], n)
            with open(keep, "rb") as f:
                old = f.read()
            with open(os.path.join(self.pack, n), "rb") as f:
                new = f.read()
            n0, r0 = samples(old)
            n1, r1 = samples(new)
            self.assertEqual(r0, r1)
            frame = 640 if voicefit.is_vox(new) else 1	# Speex: whole frames
            self.assertGreaterEqual(n1 + frame, n0 / (1 + LIMIT / 100), "%s: %d -> %d samples" % (n, n0, n1))
            self.assertLess(n1, n0, n)
            h0, h1 = chorefit.voice_length(old), chorefit.voice_length(new)
            self.assertGreaterEqual(h1, h0 / (1 + LIMIT / 100) - 1e-4, "%s: %.3f -> %.3f s" % (n, h0, h1))
            self.assertLess(abs(n1 / r1 - h1), 0.1, n)
            if i in self.fast:
                self.assertLessEqual(h1, en - chorefit.TEMPO_MARGIN + 0.002, n)

    def test_modes(self):
        out = self.run_fit("mixed")
        self.assertIn("made faster", out)
        self.check_mixed()
        self.check_blocks()
        self.check_short_untouched()
        after = tree(self.game)
        self.run_fit("mixed")
        self.assertEqual(tree(self.game), after, "mixed again wrote")
        # stretch: the edition's voices, the chores of a fresh stretch
        self.run_fit("stretch")
        for i in self.longer:
            n = self.files[i]
            self.assertEqual(md5(os.path.join(self.pack, n)), self.start["Pack/" + n][0], n)
        self.check_blocks()
        stretched = {k: v[0] for k, v in tree(self.pack).items() if k.endswith(".chore")}
        self.assertTrue(stretched)
        # off: the copy as it began
        self.run_fit("off")
        self.assertEqual({k: v[0] for k, v in tree(self.game).items()}, {k: v[0] for k, v in self.start.items()})
        self.run_fit("stretch")
        self.assertEqual({k: v[0] for k, v in tree(self.pack).items() if k.endswith(".chore")}, stretched)
        self.run_fit("off")
        # without ffmpeg: what stretch does, and said
        empty = os.path.join(self.tmp, "nopath")
        os.makedirs(empty, exist_ok=True)
        out = self.run_fit("mixed", path=empty)
        self.assertIn("no ffmpeg", out)
        self.assertEqual({k: v[0] for k, v in tree(self.pack).items() if k.endswith(".chore")}, stretched)
        self.check_blocks()
        # with it, then without: the faster voices stay
        self.run_fit("mixed")
        self.check_mixed()
        after = tree(self.game)
        self.run_fit("mixed", path=empty)
        self.assertEqual(tree(self.game), after, "mixed without ffmpeg changed a mixed copy")
        self.run_fit("off")
        self.assertEqual({k: v[0] for k, v in tree(self.game).items()}, {k: v[0] for k, v in self.start.items()})


class Codec(unittest.TestCase):
    """the Speex delay the encoder takes off: a tone burst comes back where it was"""

    def test_speex_delay(self):
        if not voicefit.speex():
            self.skipTest("no libspeex")
        for mode, rate, psamp in ((1, 16000, 320), (2, 32000, 640)):
            n = rate
            x = [0] * n
            on = n // 2
            for k in range(rate // 5):
                x[on + k] = int(12000 * (1 if (k * 1000 * 2 // rate) % 2 else -1) * 0.5)
            pcm = struct.pack("<%dh" % n, *x)
            pk = voicefit.vox_encode(pcm, psamp, mode, 10)
            hdr = bytearray(b"ERTM" + struct.pack("<I", 1) + bytes(12) + b"0" + struct.pack("<f", 1.0) +
                            struct.pack("<6I", 0, psamp, rate, mode, 8, 0))
            d = voicefit.vox_build(bytes(hdr), pk, 1.0)
            y, _, _, _ = voicefit.vox_decode(d)
            y = struct.unpack("<%dh" % (len(y) // 2), y)
            first = next(k for k, v in enumerate(y) if abs(v) > 1200)
            self.assertLess(abs(first - on), psamp // 4, "mode %d: the burst at %d, was at %d" % (mode, first, on))


if __name__ == "__main__":
    unittest.main()
