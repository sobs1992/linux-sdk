#!/usr/bin/env python3
"""Tests of scripts/games-image.py --card: the files of the manifest's "data"
lines onto the card's redist folder (where the board's game-install data
finds them). A manifest of its own (a game of "install = none" with
daemonica's font lines, which read lab/redist/Fonts, nothing written there),
the card and <work> directories in ~/.cache; no real card, no links to lab/.
Run: python3 scripts/test-games-image.py"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAMES_IMAGE = os.path.join(SDK, "scripts", "games-image.py")
FONTS = os.path.join(SDK, "lab", "redist", "Fonts")
NINE = ("arial.ttf", "arialbd.ttf", "arialbi.ttf", "ariali.ttf", "pala.ttf", "palab.ttf", "palabi.ttf",
        "palai.ttf", "Meatcm__.ttf")


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def tree(top):
    out = {}
    for d, _, files in os.walk(top):
        for n in files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            out[os.path.relpath(p, top)] = (md5(p), st.st_size, st.st_mtime_ns)
    return out


@unittest.skipUnless(os.path.isdir(FONTS), "no lab/redist/Fonts on this PC")
class CardRedist(unittest.TestCase):
    def setUp(self):
        base = os.path.expanduser("~/.cache/claude-games-image")
        os.makedirs(base, exist_ok=True)
        self.t = t = tempfile.mkdtemp(prefix="gi-", dir=base)
        self.card = os.path.join(t, "card")
        os.makedirs(self.card)
        self.own = os.path.join(t, "own", "Font Of Its Own.ttf")	# a file not of lab/redist
        os.makedirs(os.path.dirname(self.own))
        with open(self.own, "w") as f:
            f.write("own font")
        self.manifest = os.path.join(t, "test.manifest")
        with open(self.manifest, "w") as f:
            f.write("[image]\nfw = ogu\n\n"
                    "[fonts]\ndir = fonts game\ninstall = none\n"
                    "data = lab/redist/Fonts/arial*.ttf -> wine/prefix/drive_c/windows/Fonts/\n"
                    "data = lab/redist/Fonts/pala*.ttf -> wine/prefix/drive_c/windows/Fonts/\n"
                    "data = lab/redist/Fonts/Meatcm__.ttf -> wine/prefix/drive_c/windows/Fonts/\n"
                    "data = %s -> wine/own.ttf\n\n"
                    "[other]\ninstall = none\n"
                    "data = lab/redist/Fonts/pala.ttf -> other/pala.ttf\n" % self.own)
        self.lab_before = tree(FONTS)

    def tearDown(self):
        self.assertEqual(tree(FONTS), self.lab_before)	# lab/ only read
        with open("/proc/mounts") as f:
            self.assertNotIn(" " + self.t, f.read())
        shutil.rmtree(self.t)

    def run_gi(self, *more):
        r = subprocess.run([sys.executable, GAMES_IMAGE, "-m", self.manifest, "--work",
                            os.path.join(self.t, "work"), "--card", self.card] + list(more),
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_fonts_onto_the_card(self):
        out = self.run_gi("--games", "fonts")
        got = sorted(os.listdir(os.path.join(self.card, "redist", "Fonts")))
        self.assertEqual(got, sorted(NINE))
        for n in NINE:
            self.assertEqual(md5(os.path.join(self.card, "redist", "Fonts", n)), md5(os.path.join(FONTS, n)))
        with open(os.path.join(self.card, "redist", "fonts game", "Font Of Its Own.ttf")) as f:
            self.assertEqual(f.read(), "own font")
        self.assertIn("[fonts] card redist: 10 data files copied, 0 there already", out)
        self.assertIn("the board copies those it has not at its start", out)
        self.assertNotIn("--board root@192.168.7.2 copies them", out)
        self.assertTrue(os.path.isdir(os.path.join(self.card, "fonts game")))
        self.assertFalse(os.path.exists(os.path.join(self.card, "other")))	# not picked
        # again: nothing copied, the card's files as they were
        before = tree(self.card)
        out = self.run_gi("--games", "fonts")
        self.assertIn("[fonts] card redist: 0 data files copied, 10 there already", out)
        self.assertNotIn("card: redist/", out)
        self.assertEqual(tree(self.card), before)

    def test_changed_and_extra(self):
        """a file of other bytes copied again; what else is in redist stays,
        --delete too (it is the games' only)"""
        self.run_gi("--games", "fonts")
        r = os.path.join(self.card, "redist")
        with open(os.path.join(r, "Fonts", "pala.ttf"), "w") as f:
            f.write("other bytes")
        os.makedirs(os.path.join(r, "DirectX"))
        with open(os.path.join(r, "DirectX", "x.cab"), "w") as f:
            f.write("cab")
        with open(os.path.join(r, "Fonts", "extra.ttf"), "w") as f:
            f.write("extra")
        out = self.run_gi("--delete")
        self.assertIn("[fonts] card redist: 1 data files copied, 9 there already", out)
        self.assertIn("[other] card redist: 0 data files copied, 1 there already", out)
        self.assertEqual(md5(os.path.join(r, "Fonts", "pala.ttf")), md5(os.path.join(FONTS, "pala.ttf")))
        self.assertTrue(os.path.isfile(os.path.join(r, "DirectX", "x.cab")))
        self.assertTrue(os.path.isfile(os.path.join(r, "Fonts", "extra.ttf")))
        self.assertEqual([n for n in os.listdir(os.path.join(r, "Fonts")) if n.startswith(".")], [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
