#!/usr/bin/env python3
"""Tests of the card's recipe files kept as the system's (scripts/cardrecipes.py,
game-install recipes; docs/update-tools-plan.md), on copies only: a recipe
root of three small games made here, a card directory in a temporary
directory (~/.cache), the real card-rw with its test hooks and a mount that
makes the card directory writable or not (chmod). No real card, no lab/, no
links to either. Run: python3 scripts/test-card-recipes.py"""
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARD_RW = os.path.join(SDK, "board/common/buildroot/rootfs-overlay/usr/sbin/card-rw")
GAME_INSTALL = os.path.join(SDK, "scripts", "game-install")

MANIFEST = """\
[image]
name = test

[alpha]
detect = a.exe
overlay = games/alpha/overlay
cover = pics/alpha.png
cover_crop = fit

[beta]
detect = b.exe | data/b.dat
overlay = games/beta/overlay
cover = pics/beta.png

[gamma]
detect = g.exe
overlay = games/gamma/overlay

[delta]
detect = d.exe
overlay = games/delta/overlay
"""

# mount -o remount,rw|ro DIR: the card's line in $MOUNTS, the card writable or
# not for this user (chmod); $T/fail-rw: a card the kernel keeps read-only
MOUNT = r"""#!/bin/sh
how=${2#remount,}
dir=$3
if [ "$how" = rw ] && [ -e "$T/fail-rw" ]; then echo "mount: $dir: read-only file system" >&2; exit 1; fi
sed -i "s#^\(\S* $dir \S* \)[a-z]*,#\1$how,#" "$T/mounts"
if [ "$how" = rw ]; then chmod -R u+w "$dir"; else chmod -R a-w "$dir"; fi
"""

CARD_RW_WRAP = """#!/bin/sh
export CARD_RW_CARD="$T/card" CARD_RW_STATE="$T/card-rw" CARD_RW_LOCK="$T/card-rw.lock" \
	CARD_RW_MOUNTS="$T/mounts" CARD_RW_MOUNT="$T/bin/mount" CARD_RW_LOG="$T/card-rw.log" CARD_RW_PAUSE=0
exec sh %s "$@"
""" % CARD_RW


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


def picture(p, colour):
    from PIL import Image
    os.makedirs(os.path.dirname(p), exist_ok=True)
    Image.new("RGB", (300, 200), colour).save(p)


def snapshot(top):
    """every path under top: its md5 (a link: where it points)"""
    out = {}
    for d, dirs, files in os.walk(top):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, top)
            if os.path.islink(p):
                out[rel] = "link:" + os.readlink(p)
            elif os.path.isfile(p):
                out[rel] = md5(p) + " %d" % os.stat(p).st_mtime_ns
            else:
                out[rel] = "dir"
    return out


class T(unittest.TestCase):
    def setUp(self):
        base = os.path.expanduser("~/.cache/claude-r10")
        os.makedirs(base, exist_ok=True)
        self.t = t = tempfile.mkdtemp(prefix="cardrec-", dir=base)
        # the recipes as post-build.sh makes them: the scripts copied from the SDK
        r = self.root = os.path.join(t, "recipes")
        write(os.path.join(r, "games", "games.manifest"), MANIFEST)
        write(os.path.join(r, "games/alpha/overlay/wine.ini"), "[game]\nname = Alpha\nexe = a.exe\nnew = 1\n")
        write(os.path.join(r, "games/alpha/overlay/profile/prefs.prop"), "system's first prefs\n")
        write(os.path.join(r, "games/beta/overlay/game.ini"), "[game]\nname = Beta\nnew = 1\n")
        write(os.path.join(r, "games/beta/overlay/save/player.cfg"), "system's player.cfg\n")
        write(os.path.join(r, "games/gamma/overlay/wine.ini"), "[game]\nname = Gamma\nnew = 1\n")
        write(os.path.join(r, "games/delta/overlay/wine.ini"), "[game]\nname = Delta\nnew = 1\n")
        picture(os.path.join(r, "pics/alpha.png"), (200, 30, 30))
        picture(os.path.join(r, "pics/beta.png"), (30, 30, 200))
        os.makedirs(os.path.join(r, "scripts"))
        for n in ("gamerecipe.py", "game_pictures.py", "cardrecipes.py"):
            shutil.copy(os.path.join(SDK, "scripts", n), os.path.join(r, "scripts", n))
        self.build()
        # the card: what a device has
        c = self.card = os.path.join(t, "card")
        self.data = os.path.join(t, "data")
        os.makedirs(self.data)
        self.fw_files()
        # alpha: old recipe and cover, the player's prefs and save
        write(os.path.join(c, "alpha/a.exe"), b"MZ")
        write(os.path.join(c, "alpha/wine.ini"), "[game]\nname = Alpha\nexe = a.exe\n")
        picture(os.path.join(c, "alpha/cover.png"), (0, 200, 0))
        write(os.path.join(c, "alpha/profile/prefs.prop"), "the player's prefs\n")
        write(os.path.join(c, "alpha/save1.sav"), b"save")
        # beta: as the system's
        write(os.path.join(c, "beta/b.exe"), b"MZ")
        write(os.path.join(c, "beta/data/b.dat"), b"d")
        shutil.copy(os.path.join(r, "games/beta/overlay/game.ini"), os.path.join(c, "beta/game.ini"))
        shutil.copy(os.path.join(r, "card/covers/beta.png"), os.path.join(c, "beta/cover.png"))
        write(os.path.join(c, "beta/save/player.cfg"), "the player's own player.cfg\n")
        # gamma: a link to a directory elsewhere (a copy of a game here)
        write(os.path.join(t, "elsewhere/gamma/g.exe"), b"MZ")
        write(os.path.join(t, "elsewhere/gamma/wine.ini"), "old gamma\n")
        os.symlink(os.path.join(t, "elsewhere/gamma"), os.path.join(c, "gamma"))
        # alpha in a folder of another name, a game no recipe knows, not games
        write(os.path.join(c, "alpha-copy/a.exe"), b"MZ")
        write(os.path.join(c, "alpha-copy/wine.ini"), "old alpha copy\n")
        # delta's folder holding alpha (the player's choice of a name)
        write(os.path.join(c, "delta/a.exe"), b"MZ")
        write(os.path.join(c, "delta/wine.ini"), "the player's alpha in delta\n")
        write(os.path.join(c, "zeta/z.exe"), b"MZ")
        write(os.path.join(c, "zeta/wine.ini"), "[game]\nname = Zeta\n")
        write(os.path.join(c, "recipes/alpha/wine.ini"), "[game]\nfps_limit = 30\ngone_key = 1\n")
        write(os.path.join(c, "install/readme.txt"), "x")
        # the mount and card-rw of the test
        b = os.path.join(t, "bin")
        write(os.path.join(b, "mount"), MOUNT)
        write(os.path.join(b, "card-rw"), CARD_RW_WRAP)
        for n in ("mount", "card-rw"):
            os.chmod(os.path.join(b, n), 0o755)
        write(os.path.join(t, "mounts"), "/dev/test %s exfat ro,noatime 0 0\n" % c)
        subprocess.run(["chmod", "-R", "a-w", c], check=True)
        self.run_dir = os.path.join(t, "run")
        os.makedirs(os.path.join(self.run_dir, "bare_app"))
        self.env = dict(os.environ, T=t, GAME_INSTALL_GAMES=c, GAME_INSTALL_DATA=self.data,
                        GAME_INSTALL_RECIPES=r, GAME_INSTALL_REDIST=os.path.join(t, "redist"),
                        GAME_INSTALL_LOCK=os.path.join(t, "gi.lock"), GAME_INSTALL_CARD_RW=os.path.join(b, "card-rw"),
                        GAME_INSTALL_GUIDE=os.path.join(t, "guide.html"), GAME_INSTALL_RUN=self.run_dir,
                        GAME_INSTALL_CTL=os.path.join(t, "no-ctl"), GAME_INSTALL_TRACE=os.path.join(t, "trace"))

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+w", self.t])
        # nothing mounted here: a directory of plain files and links
        with open("/proc/mounts") as f:
            self.assertNotIn(" " + self.t, f.read())
        shutil.rmtree(self.t)

    def build(self):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1] + '/scripts'); "
                            "import cardrecipes; cardrecipes.build(sys.argv[1], sys.argv[1], sys.argv[2])",
                            self.root, os.path.join(self.t, "cover-cache")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def fw_files(self):
        r = self.root
        self.fw = {"alpha/wine.ini": md5(os.path.join(r, "games/alpha/overlay/wine.ini")),
                   "alpha/cover.png": md5(os.path.join(r, "card/covers/alpha.png")),
                   "beta/game.ini": md5(os.path.join(r, "games/beta/overlay/game.ini")),
                   "beta/cover.png": md5(os.path.join(r, "card/covers/beta.png"))}
        self.fw_id = open(os.path.join(r, "card/id")).read().strip()

    def run_gi(self, *args, env=None):
        r = subprocess.run([sys.executable, GAME_INSTALL, "recipes"] + list(args), env=env or self.env,
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def card_rw_status(self):
        r = subprocess.run([os.path.join(self.t, "bin", "card-rw"), "status"], env=self.env,
                           capture_output=True, text=True)
        return r.stdout.strip()

    def assert_ro(self):
        self.assertEqual(self.card_rw_status(), "mounted=1 rw=0 writers=0 ours=0")
        self.assertIn(" ro,", open(os.path.join(self.t, "mounts")).read())

    def mark(self):
        try:
            return open(os.path.join(self.card, ".recipes")).read()
        except OSError:
            return None

    # what must never change: the player's files, other games, not games
    UNTOUCHED = ("alpha/profile/prefs.prop", "alpha/save1.sav", "alpha/a.exe", "beta/save/player.cfg",
                 "alpha-copy/wine.ini", "delta/wine.ini", "zeta/wine.ini", "recipes/alpha/wine.ini", "install/readme.txt")

    def assert_untouched(self, before, after):
        for k in self.UNTOUCHED:
            self.assertEqual(before[k], after[k], k)
        self.assertEqual(after["gamma"], before["gamma"])
        self.assertEqual(open(os.path.join(self.t, "elsewhere/gamma/wine.ini")).read(), "old gamma\n")

    # ---- the matrix -------------------------------------------------------------

    def test_old_card(self):
        before = snapshot(self.card)
        old_ini = open(os.path.join(self.card, "alpha/wine.ini"), "rb").read()
        old_cover = open(os.path.join(self.card, "alpha/cover.png"), "rb").read()
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("changed alpha", out)
        self.assertNotIn("changed beta", out)
        self.assertIn("done 1", out)
        after = snapshot(self.card)
        for k, v in self.fw.items():
            self.assertEqual(md5(os.path.join(self.card, k)), v, k)	# invariant 5
        self.assertEqual(after["beta/game.ini"], before["beta/game.ini"])	# same: not written
        self.assertEqual(after["beta/cover.png"], before["beta/cover.png"])
        self.assert_untouched(before, after)	# invariant 1
        self.assert_ro()	# invariant 3
        # the old ones on /data
        bk = os.path.join(self.data, "sdk-backup", "recipes")
        runs = os.listdir(bk)
        self.assertEqual(len(runs), 1)
        self.assertEqual(open(os.path.join(bk, runs[0], "alpha/wine.ini"), "rb").read(), old_ini)
        self.assertEqual(open(os.path.join(bk, runs[0], "alpha/cover.png"), "rb").read(), old_cover)
        m = self.mark()
        self.assertTrue(m.startswith("id %s\n" % self.fw_id), m)
        self.assertIn("cover alpha ", m)
        self.assertIn("cover beta ", m)
        self.assertNotIn("gamma", m)
        # invariant 4: again, nothing written, card-rw not even asked
        log = open(os.path.join(self.t, "card-rw.log")).read()
        snap = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual((rc, out.strip()), (0, "done current"), err)
        self.assertEqual(snapshot(self.card), snap)
        self.assertEqual(open(os.path.join(self.t, "card-rw.log")).read(), log)
        # --force: every game looked at, still nothing written
        rc, out, err = self.run_gi("--force")
        self.assertEqual((rc, out.strip()), (0, "done 0"), err)
        self.assertEqual(snapshot(self.card), snap)
        self.assertEqual(open(os.path.join(self.t, "card-rw.log")).read(), log)

    def test_fresh_card(self):
        # all as the system's, no mark: only the mark written
        subprocess.run(["chmod", "-R", "u+w", self.card], check=True)
        shutil.copy(os.path.join(self.root, "games/alpha/overlay/wine.ini"), os.path.join(self.card, "alpha/wine.ini"))
        shutil.copy(os.path.join(self.root, "card/covers/alpha.png"), os.path.join(self.card, "alpha/cover.png"))
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, err)
        self.assertIn("done 0", out)
        after = snapshot(self.card)
        self.assertEqual(set(after) - set(before), {".recipes"})
        self.assertEqual({k: v for k, v in after.items() if k != ".recipes"}, before)
        self.assertFalse(os.path.exists(os.path.join(self.data, "sdk-backup")))
        self.assert_ro()

    def test_mark_current_reads_nothing(self):
        # the mark is the system's: the old alpha is not even looked at
        subprocess.run(["chmod", "u+w", self.card], check=True)
        write(os.path.join(self.card, ".recipes"), "id %s\n" % self.fw_id)
        subprocess.run(["chmod", "a-w", self.card], check=True)
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual((rc, out.strip()), (0, "done current"), err)
        self.assertEqual(snapshot(self.card), before)
        self.assertFalse(os.path.exists(os.path.join(self.t, "card-rw.log")))
        self.assertFalse(os.path.exists(os.path.join(self.t, "trace")))

    def test_system_changed(self):
        # the next system: alpha's recipe changes again, beta's cover's inputs
        self.run_gi()
        write(os.path.join(self.root, "games/alpha/overlay/wine.ini"), "[game]\nname = Alpha\nexe = a.exe\nnew = 2\n")
        picture(os.path.join(self.root, "pics/beta.png"), (30, 200, 200))
        os.utime(os.path.join(self.root, "pics/beta.png"), ns=(1, 1))
        self.build()
        self.fw_files()
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, err)
        self.assertIn("changed alpha", out)
        self.assertIn("changed beta", out)
        for k, v in self.fw.items():
            self.assertEqual(md5(os.path.join(self.card, k)), v, k)
        self.assertTrue(self.mark().startswith("id %s\n" % self.fw_id))
        self.assert_ro()

    def test_cover_by_inputs_not_bytes(self):
        # the cover made on the board (other bytes, same inputs) recorded in
        # the mark: a new system with the same cover inputs leaves it
        rc, out, err = self.run_gi()
        subprocess.run(["chmod", "-R", "u+w", self.card], check=True)
        picture(os.path.join(self.card, "beta/cover.png"), (31, 30, 200))	# "made on the board"
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        write(os.path.join(self.root, "games/alpha/overlay/wine.ini"), "new = 3\n")	# a new system
        self.build()
        self.fw_files()
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, err)
        self.assertNotIn("changed beta", out)
        self.assertEqual(snapshot(self.card)["beta/cover.png"], before["beta/cover.png"])

    def test_read_only_card(self):
        write(os.path.join(self.t, "fail-rw"), "")
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 1)
        self.assertIn("fail error", out)
        self.assertIn("cannot be made writable", out)
        self.assertEqual(snapshot(self.card), before)
        self.assertIsNone(self.mark())
        self.assert_ro()

    def test_game_running(self):
        write(os.path.join(self.run_dir, "bare_app/state.json"), json.dumps({"running": "alpha"}))
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 1)
        self.assertIn("fail game alpha", out)
        self.assertEqual(snapshot(self.card), before)
        self.assertFalse(os.path.exists(os.path.join(self.t, "card-rw.log")))
        # an old state.json says nothing
        os.utime(os.path.join(self.run_dir, "bare_app/state.json"), (time.time() - 10, time.time() - 10))
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, out + err)

    def test_game_running_games_json(self):
        write(os.path.join(self.run_dir, "bare_app/games.json"),
              json.dumps({"version": 1, "pid": 1, "running": {"folder": "beta"}, "games": []}))
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 1)
        self.assertIn("fail game beta", out)

    def test_usb_disk(self):
        write(os.path.join(self.run_dir, "usb-disk"), "/dev/x\n")
        before = snapshot(self.card)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 1)
        self.assertIn("fail usb-disk", out)
        self.assertEqual(snapshot(self.card), before)

    def test_one_game_fails(self):
        # beta cannot be done (a directory where its temporary file goes):
        # alpha is, no mark
        subprocess.run(["chmod", "-R", "u+w", self.card], check=True)
        write(os.path.join(self.card, "beta/game.ini"), "old beta\n")
        os.makedirs(os.path.join(self.card, "beta/.game.ini.recipe-new/x"))
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 1, out)
        self.assertIn("changed alpha", out)
        self.assertIn("fail error beta", out)
        self.assertEqual(md5(os.path.join(self.card, "alpha/wine.ini")), self.fw["alpha/wine.ini"])
        self.assertIsNone(self.mark())
        self.assert_ro()

    def test_stopped_between_games(self):
        # killed (power gone) after alpha's files, before beta's: then again
        subprocess.run(["chmod", "-R", "u+w", self.card], check=True)
        write(os.path.join(self.card, "beta/game.ini"), "old beta\n")
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        env = dict(self.env, GAME_INSTALL_TRACE_PAUSE="0.3")
        trace = os.path.join(self.t, "trace")
        p = subprocess.Popen([sys.executable, GAME_INSTALL, "recipes"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        pid = p.pid
        t0 = time.time()
        while time.time() - t0 < 30:
            if os.path.exists(trace) and "game beta" in open(trace).read():
                break
            time.sleep(0.02)
        os.kill(pid, signal.SIGKILL)
        p.wait()
        self.assertIn("write alpha cover.png", open(trace).read())
        self.assertNotIn("write beta", open(trace).read())
        self.assertEqual(md5(os.path.join(self.card, "alpha/wine.ini")), self.fw["alpha/wine.ini"])
        self.assertEqual(open(os.path.join(self.card, "beta/game.ini")).read(), "old beta\n")
        self.assertIsNone(self.mark())
        # every recipe file whole: old or new
        for k in self.fw:
            self.assertIn(md5(os.path.join(self.card, k)), (self.fw[k], md5(os.path.join(self.card, k))))
        os.remove(trace)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("changed beta", out)
        self.assertNotIn("changed alpha", out)
        for k, v in self.fw.items():
            self.assertEqual(md5(os.path.join(self.card, k)), v, k)
        self.assertTrue(self.mark().startswith("id "))
        self.assert_ro()	# the killed writer dropped by card-rw

    def test_left_by_power_loss(self):
        # a temporary file left beside alpha's wine.ini, its cover gone
        subprocess.run(["chmod", "-R", "u+w", self.card], check=True)
        write(os.path.join(self.card, "alpha/.wine.ini.recipe-new"), "[game]\nname = Al")
        write(os.path.join(self.card, "beta/.game.ini.recipe-new"), "[game]\nna")	# beta's own is current
        os.remove(os.path.join(self.card, "alpha/cover.png"))
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.card, "alpha/.wine.ini.recipe-new")))
        self.assertFalse(os.path.exists(os.path.join(self.card, "beta/.game.ini.recipe-new")))
        for k, v in self.fw.items():
            self.assertEqual(md5(os.path.join(self.card, k)), v, k)

    def test_backups_kept(self):
        for i in range(7):
            os.makedirs(os.path.join(self.data, "sdk-backup/recipes/2026-01-0%d-000000" % (i + 1)))
        os.makedirs(os.path.join(self.data, "sdk-backup/recipes/mine"))
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, err)
        left = sorted(os.listdir(os.path.join(self.data, "sdk-backup/recipes")))
        self.assertEqual(len([n for n in left if n[0].isdigit()]), 5)
        self.assertIn("mine", left)	# not one of these: left

    def test_backups_clock_wrong(self):
        # the clock at a year 2000 (a flat RTC): this run's copies sort
        # first by name and are the only ones of what it replaced: kept
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import cardrecipes
        top = os.path.join(self.data, "sdk-backup/recipes")
        for i in range(5):
            os.makedirs(os.path.join(top, "2026-11-2%d-100000" % i))
        os.makedirs(os.path.join(top, "2000-01-01-000012"))
        cardrecipes.prune_backups(top, current="2000-01-01-000012")
        left = sorted(os.listdir(top))
        self.assertIn("2000-01-01-000012", left)
        self.assertEqual(len(left), 5)
        self.assertNotIn("2026-11-20-100000", left)	# the oldest other went

    def site_recipe(self, folder):
        """the site's view of a game's recipe (bare_web.Recipe.describe), its
        places this test's"""
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import bare_web; "
                "r = bare_web.Recipe({'folder': sys.argv[2], 'kind': 'wine', 'dir': sys.argv[3]}); "
                "d = r.describe({}); print(json.dumps({k: d.get(k) for k in "
                "('layer_version', 'layer_problem', 'effective', 'layer', 'editable')}))")
        env = {k: v for k, v in os.environ.items() if not k.startswith("BARE_WEB_")}
        # every place of the site in this test's directory (none of the device's)
        nowhere = os.path.join(self.t, "web-none")
        for k in ("LOGS", "POWER", "RELEASE", "GAME_INSTALL", "BARE_REPORT", "SYSTEM_UPDATE", "AB_STATE",
                  "USB_DISK", "UNIT", "REBOOT", "BARE_BACKUP", "UPDATE_LOCK", "CTL", "WINE", "SHOT",
                  "SYS_INPUT", "DEV_INPUT", "CARD_RW", "IP", "ERRORS", "INSTALL_LOCK", "BACKUP_LOCK",
                  "MOUNTS"):
            env["BARE_WEB_" + k] = os.path.join(nowhere, k.lower())
        env.update(BARE_WEB_GAMES=self.card, BARE_WEB_DATA=self.data, BARE_WEB_RUN=self.run_dir,
                   BARE_WEB_STATIC=os.path.join(self.t, "static"), BARE_WEB_LOG=os.path.join(self.t, "web.log"),
                   BARE_WEB_CONF=os.path.join(self.t, "bare_app.conf"), BARE_WEB_NATIVE_DIRS=self.card,
                   BARE_WEB_STREAM="1")
        r = subprocess.run([sys.executable, "-c", code,
                            os.path.join(SDK, "board/common/buildroot/rootfs-overlay/usr/lib/bare-web"),
                            folder, os.path.join(self.card, folder)], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_layer_over_new_base(self):
        # the player's layer of alpha (fps_limit, gone_key: a key the base
        # does not have) read by the site over the old base and the new one
        before = self.site_recipe("alpha")
        layer = open(os.path.join(self.card, "recipes/alpha/wine.ini"), "rb").read()
        rc, out, err = self.run_gi()
        self.assertEqual(rc, 0, err)
        after = self.site_recipe("alpha")
        self.assertEqual(open(os.path.join(self.card, "recipes/alpha/wine.ini"), "rb").read(), layer)
        self.assertEqual(after["layer_version"], before["layer_version"])
        self.assertIsNone(after["layer_problem"])
        game = after["effective"]["game"]
        self.assertEqual(game.get("fps_limit"), "30")
        self.assertEqual(game.get("gone_key"), "1")	# kept: a key of the layer only
        self.assertEqual(game.get("new"), "1")	# the new base's
        self.assertNotIn("new", before["effective"]["game"])

    def test_hooks_all_or_none(self):
        env = dict(self.env)
        del env["GAME_INSTALL_CARD_RW"]
        rc, out, err = self.run_gi(env=env)
        self.assertEqual(rc, 2)
        self.assertIn("refused", err)


class RealManifest(unittest.TestCase):
    """the SDK's games.manifest: every game's folder on a card known by the
    recipes' engine, as the card has it after the install (its "detect"
    files there, none of them one its excludes leave out); one game a
    folder; Doom's folder (nothing of the game: the firmware has it) by its
    name, and only by the card's recipes. Folders made in ~/.cache, never
    the card nor lab/"""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(SDK, "scripts"))
        import gamerecipe
        import cardrecipes
        cls.gr, cls.cr = gamerecipe, cardrecipes
        cls.secs = [(n, g) for n, g in gamerecipe.read_manifest(os.path.join(SDK, "games", "games.manifest"))
                    if n != "image"]

    def setUp(self):
        base = os.path.expanduser("~/.cache/claude-r11")
        os.makedirs(base, exist_ok=True)
        self.t = tempfile.mkdtemp(prefix="manifest-", dir=base)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def folder(self, name, g):
        """a game's folder as the install leaves it: its detect files (a
        name without a dot as a directory with a file in it)"""
        d = os.path.join(self.t, name)
        for f in self.gr.detect_files(g):
            p = os.path.join(d, f)
            if "." in os.path.basename(f):
                write(p, "x")
            else:
                write(os.path.join(p, "x.bin"), "x")
        return d

    def test_detect_kept_by_the_install(self):
        """no detect file is one the section's own excludes leave out (the
        install would remove what tells the game: daemonica's GameRus.exe,
        doom3's Doom3BFG.exe before 2026-11-30)"""
        for name, g in self.secs:
            excl = [e.strip() for e in g.get("exclude", [])] if isinstance(g.get("exclude"), list) else \
                [e.strip() for e in g.get("exclude", "").split("\n") if e.strip()]
            for f in self.gr.detect_files(g):
                with self.subTest(game=name, file=f):
                    self.assertFalse(self.gr.excluded(f, os.path.basename(f), excl))

    def test_every_game_known_once(self):
        """each section with "detect" or "gog" is known in its folder, as
        that section only (a section whose detect holds another's whole,
        Neighbours 2 over 1, wins by having more)"""
        known = 0
        for name, g in self.secs:
            if not self.gr.detect_files(g):
                continue
            d = self.folder(name, g)
            with self.subTest(game=name):
                hit = self.gr.recipe_of(d, self.secs)
                self.assertIsNotNone(hit)
                self.assertEqual(hit[0], name)
                full = [n for n, h in self.secs if self.gr.detect_files(h) and
                        all(os.path.exists(os.path.join(d, f)) for f in self.gr.detect_files(h))]
                for other in full:
                    if other != name:	# only a section whose files are a part of this one's
                        self.assertTrue(set(self.gr.detect_files(dict(self.secs)[other])) <
                                        set(self.gr.detect_files(g)), (name, other))
                known += 1
        self.assertGreaterEqual(known, 28)

    def test_the_four(self):
        """the four the card's recipes did not know (docs/update-tools-plan.md;
        UT2004, the fourth, is no longer in the manifest)"""
        for name in ("daemonica", "doom3"):
            g = dict(self.secs)[name]
            d = self.folder(name, g)
            with self.subTest(game=name):
                self.assertEqual(self.gr.recipe_of(d, self.secs)[0], name)
        # Doom: the card's folder holds the cover alone
        d = os.path.join(self.t, "doom")
        write(os.path.join(d, "cover.png"), "png")
        self.assertIsNone(self.gr.recipe_of(d, self.secs))	# the install: never by a name
        self.assertEqual(self.cr.by_name("doom", self.secs)[0], "doom")
        # by name only a game with nothing to know it by
        for name, g in self.secs:
            if self.gr.detect_files(g) or g.get("gog"):
                with self.subTest(game=name):
                    self.assertIsNone(self.cr.by_name(g.get("dir", name), self.secs))
        self.assertIsNone(self.cr.by_name("unknown", self.secs))


class IniSetOldCard(unittest.TestCase):
    """a game whose recipe sets lines of its own settings file (wine.ini
    "ini_set", bare_app_wine): on a card written before, the update writes
    its wine.ini and nothing else of the game, and the game's file as
    bare_app_wine gives it agrees with the desktop's mode at once.
    Pirates of the Caribbean (854x480 since 2026-11-30, 640x480 for a while; engine.ini was 800x600
    by its install). With $TEST_BARE_APP_WINE (a host build of bare_app_wine)
    also the tree its start makes. Copies in ~/.cache only."""

    OLD_INI = ("name = Корсары\nexe = ENGINE.exe\nmode = 800x600\n"
               "writable = SAVE options system.log compile.log\n")
    ENGINE = (b"modules path = modules\r\nfull_screen = 0\r\nscreen_x = 800\r\nscreen_y = 600\r\n"
              b";screen_x = 1024\r\n;screen_y = 768\r\nscreen_bpp = D3DFMT_X8R8G8B8\r\n[script]\r\n")

    def setUp(self):
        sys.path.insert(0, os.path.join(SDK, "scripts"))
        import gamerecipe
        import cardrecipes
        self.gr, self.cr = gamerecipe, cardrecipes
        base = os.path.expanduser("~/.cache/claude-r14")
        os.makedirs(base, exist_ok=True)
        self.t = tempfile.mkdtemp(prefix="iniset-", dir=base)
        # the recipes: the real [corsairs] section (no cover: none made from
        # lab/ here) and its real overlay
        secs = dict(gamerecipe.read_manifest(os.path.join(SDK, "games", "games.manifest")))
        g = secs["corsairs"]
        r = self.root = os.path.join(self.t, "recipes")
        write(os.path.join(r, "games", "games.manifest"), "[image]\nname = test\n\n[corsairs]\ndetect = %s\n"
              "overlay = %s\n" % (g["detect"], g["overlay"]))
        shutil.copytree(os.path.join(SDK, g["overlay"]), os.path.join(r, g["overlay"]))
        cardrecipes.build(r, r, os.path.join(self.t, "cover-cache"), log=lambda *a: None)
        # the card as the install before 2026-11-30 left it
        c = self.card = os.path.join(self.t, "card")
        for f in gamerecipe.detect_files(g):
            write(os.path.join(c, "corsairs", f), b"MZ")
        write(os.path.join(c, "corsairs", "wine.ini"), self.OLD_INI)
        write(os.path.join(c, "corsairs", "engine.ini"), self.ENGINE)
        write(os.path.join(c, "corsairs", "options"), "controls=1\n")
        os.makedirs(os.path.join(c, "corsairs", "SAVE"))
        self.data = os.path.join(self.t, "data")
        os.makedirs(self.data)

    def tearDown(self):
        with open("/proc/mounts") as f:
            self.assertNotIn(" " + self.t, f.read())
        shutil.rmtree(self.t)

    @staticmethod
    def keys(text):
        out = {}
        for line in text.splitlines():
            line = re.sub(r"(^|\s)[;#].*$", "", line).strip()
            if line.startswith("["):
                break
            if "=" in line:
                k, v = (x.strip() for x in line.split("=", 1))
                out[k] = v
        return out

    def test_update_then_start(self):
        before = snapshot(self.card)
        res = self.cr.refresh(self.card, self.data, self.root, lambda: True, lambda: None, log=lambda *a: None)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["changed"], ["corsairs"])
        after = snapshot(self.card)
        # the update wrote wine.ini (and the mark) only: engine.ini as it was
        self.assertEqual({k for k in after if after[k] != before.get(k)}, {"corsairs/wine.ini", ".recipes"})
        ini = self.keys(open(os.path.join(self.card, "corsairs", "wine.ini"), encoding="utf-8").read())
        w, h = ini["mode"].split("x")
        spec = ini.get("ini_set", "").split()
        self.assertEqual(spec[:1], ["engine.ini"], ini)
        self.assertEqual(dict(p.split("=") for p in spec[1:]), {"screen_x": w, "screen_y": h})
        # nothing of the install writes the size any more: the card's copy
        # stays the edition's, the size only from wine.ini
        prep = open(os.path.join(SDK, "games", "corsairs", "prepare.sh"), encoding="utf-8").read()
        self.assertNotRegex(prep, r"screen_[xy]")
        wine = os.environ.get("TEST_BARE_APP_WINE")
        if not wine:
            self.skipTest("no $TEST_BARE_APP_WINE: the tree not made")
        prefix = os.path.join(self.t, "wine", "prefix")
        os.makedirs(prefix)
        r = subprocess.run([wine, "--tree", os.path.join(self.card, "corsairs")], capture_output=True, text=True,
                           env=dict({k: v for k, v in os.environ.items() if k != "BARE_APP_WINE_INI"},
                                    WINEPREFIX=prefix))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = open(os.path.join(r.stdout.strip(), "engine.ini"), "rb").read().decode()
        self.assertIn("\r\nscreen_x = %s\r\nscreen_y = %s\r\n" % (w, h), got)
        self.assertEqual(snapshot(self.card), after)	# the start writes nothing on the card


CARD_RECIPES = os.path.join(SDK, "board/ogu/buildroot/rootfs-overlay/usr/sbin/card-recipes")

DATA_MANIFEST = """\
[image]
name = test

[alpha]
detect = a.exe
data = pc/Fonts/al*.ttf -> wine/prefix/drive_c/windows/Fonts/
data = pc/Fonts/Gone.ttf -> wine/prefix/drive_c/windows/Fonts/
data = pc/other/sys.fon -> wine/sys.fon

[beta]
detect = b.exe
data = pc/Fonts/beta.ttf -> wine/prefix/drive_c/windows/Fonts/

[gamma]
detect = g.exe
overlay = games/gamma/overlay
"""

# a game-install that says it was run (card-recipes' tests: is Python run?)
FAKE_GI = """#!/bin/sh
echo "$*" >> "$T/gi-calls"
echo "done 0"
"""

# a game-install whose data step hangs (a bad card's read), recipes as FAKE_GI
SLOW_GI = """#!/bin/sh
echo "$*" >> "$T/gi-calls"
[ "$1" = data ] && exec sleep 30
echo "done 0"
"""

# a cabextract that says it was run
FAKE_CABEXTRACT = """#!/bin/sh
echo "$*" >> "$T/cabextract-calls"
"""

REAL_GI = """#!/bin/sh
exec %s %s "$@"
""" % (sys.executable, GAME_INSTALL)


class CardData(unittest.TestCase):
    """the files of the manifest's data lines onto /data from the card's
    redist folders (game-install data; card-recipes' look in the shell
    first; cardrecipes.data_list at the build). Copies in ~/.cache only:
    a recipe root, a card (read-only: chmod), a /data, redist folders"""

    def setUp(self):
        sys.path.insert(0, os.path.join(SDK, "scripts"))
        import cardrecipes
        self.cr = cardrecipes
        base = os.path.expanduser("~/.cache/claude-data-card")
        os.makedirs(base, exist_ok=True)
        self.t = t = tempfile.mkdtemp(prefix="data-", dir=base)
        r = self.root = os.path.join(t, "recipes")
        write(os.path.join(r, "games", "games.manifest"), DATA_MANIFEST)
        write(os.path.join(r, "games/gamma/overlay/wine.ini"), "[game]\nname = Gamma\n")
        # the PC's files of the data lines (only their names reach the board)
        for n in ("alpha.ttf", "alpha2.ttf", "Gone.ttf", "beta.ttf"):
            write(os.path.join(r, "pc/Fonts", n), "pc " + n)
        write(os.path.join(r, "pc/other/sys.fon"), "pc sys.fon")
        os.makedirs(os.path.join(r, "scripts"))
        for n in ("gamerecipe.py", "game_pictures.py", "cardrecipes.py"):
            shutil.copy(os.path.join(SDK, "scripts", n), os.path.join(r, "scripts", n))
        self.assertEqual(cardrecipes.build(r, r, os.path.join(t, "cover-cache"), log=lambda *a: None), 1)
        os.remove(os.path.join(r, "pc/Fonts/Gone.ttf"))	# the board: found nowhere
        shutil.rmtree(os.path.join(r, "pc"))			# the board has not the PC's files
        # the card: alpha (and gamma), not beta; its redist folder
        c = self.card = os.path.join(t, "card")
        write(os.path.join(c, "alpha/a.exe"), b"MZ")
        write(os.path.join(c, "gamma/g.exe"), b"MZ")
        write(os.path.join(c, "redist/Fonts/ALPHA.TTF"), "card alpha.ttf")	# any case
        write(os.path.join(c, "redist/deep/er/alpha2.ttf"), "card alpha2.ttf")
        write(os.path.join(c, "redist/Fonts/beta.ttf"), "card beta.ttf")
        self.sysredist = os.path.join(t, "sysredist")
        write(os.path.join(self.sysredist, "sys.fon"), "system sys.fon")
        self.data = os.path.join(t, "data")
        self.fonts = os.path.join(self.data, "wine/prefix/drive_c/windows/Fonts")
        os.makedirs(self.data)
        self.run_dir = os.path.join(t, "run")
        os.makedirs(self.run_dir)
        b = os.path.join(t, "bin")
        write(os.path.join(b, "card-rw"), "#!/bin/sh\necho \"$*\" >> \"%s/card-rw-calls\"\nexit 1\n" % t)
        os.chmod(os.path.join(b, "card-rw"), 0o755)
        self.env = dict(os.environ, T=t, GAME_INSTALL_GAMES=c, GAME_INSTALL_DATA=self.data,
                        GAME_INSTALL_RECIPES=r, GAME_INSTALL_REDIST=self.sysredist,
                        GAME_INSTALL_LOCK=os.path.join(t, "gi.lock"), GAME_INSTALL_CARD_RW=os.path.join(b, "card-rw"),
                        GAME_INSTALL_GUIDE=os.path.join(t, "guide.html"), GAME_INSTALL_RUN=self.run_dir,
                        GAME_INSTALL_CTL=os.path.join(t, "no-ctl"))
        subprocess.run(["chmod", "-R", "a-w", c], check=True)
        self.card_before = snapshot(c)

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+w", self.t])
        with open("/proc/mounts") as f:
            self.assertNotIn(" " + self.t, f.read())
        shutil.rmtree(self.t)

    def gi(self, env=None):
        r = subprocess.run([sys.executable, GAME_INSTALL, "data"], env=env or self.env,
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def text(self, p):
        return open(p).read()

    def assert_card_untouched(self):
        self.assertEqual(snapshot(self.card), self.card_before)
        self.assertFalse(os.path.exists(os.path.join(self.t, "card-rw-calls")))

    def test_list_built(self):
        lines = open(os.path.join(self.root, "card/data.list")).read().splitlines()
        self.assertEqual(lines, [
            "alpha\twine/prefix/drive_c/windows/Fonts/alpha.ttf\talpha.ttf",
            "alpha\twine/prefix/drive_c/windows/Fonts/alpha2.ttf\talpha2.ttf",
            "alpha\twine/prefix/drive_c/windows/Fonts/Gone.ttf\tGone.ttf",
            "alpha\twine/sys.fon\tsys.fon",
            "beta\twine/prefix/drive_c/windows/Fonts/beta.ttf\tbeta.ttf"])

    def test_list_empty_without_data_lines(self):
        r = os.path.join(self.t, "r2")
        write(os.path.join(r, "games", "games.manifest"), "[image]\nname = t\n\n[x]\ndetect = x.exe\n")
        self.assertEqual(self.cr.data_list(r, r, log=lambda *a: None), 0)
        self.assertEqual(open(os.path.join(r, "card/data.list")).read(), "")

    def test_list_of_the_sdk(self):
        """the SDK's manifest: daemonica's nine fonts (lab/ read only)"""
        if not os.path.isdir(os.path.join(SDK, "lab", "redist", "Fonts")):
            self.skipTest("no lab/redist/Fonts on this PC")
        out = os.path.join(self.t, "sdk-list")
        self.cr.data_list(SDK, out, log=lambda *a: None)
        lines = [l.split("\t") for l in open(os.path.join(out, "card/data.list")).read().splitlines()]
        self.assertEqual(len(lines), 9)
        self.assertEqual({l[0] for l in lines}, {"daemonica"})
        self.assertEqual({l[2] for l in lines}, {"arial.ttf", "arialbd.ttf", "arialbi.ttf", "ariali.ttf",
                                                 "pala.ttf", "palab.ttf", "palabi.ttf", "palai.ttf",
                                                 "Meatcm__.ttf"})
        for f, rel, n in lines:
            self.assertEqual(rel, "wine/prefix/drive_c/windows/Fonts/" + n)

    def test_copies_what_is_missing(self):
        # one there already, with other bytes: never replaced
        write(os.path.join(self.fonts, "alpha2.ttf"), "the player's alpha2")
        old = os.stat(os.path.join(self.fonts, "alpha2.ttf"))
        rc, out, err = self.gi()
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(out), sorted([
            "copied wine/prefix/drive_c/windows/Fonts/alpha.ttf",
            "missing alpha Gone.ttf",
            "copied wine/sys.fon",
            "done 2"]))
        self.assertEqual(self.text(os.path.join(self.fonts, "alpha.ttf")), "card alpha.ttf")
        self.assertEqual(self.text(os.path.join(self.data, "wine/sys.fon")), "system sys.fon")
        self.assertEqual(self.text(os.path.join(self.fonts, "alpha2.ttf")), "the player's alpha2")
        self.assertEqual(os.stat(os.path.join(self.fonts, "alpha2.ttf")).st_mtime_ns, old.st_mtime_ns)
        self.assertEqual(os.stat(os.path.join(self.fonts, "alpha2.ttf")).st_ino, old.st_ino)
        self.assertFalse(os.path.exists(os.path.join(self.fonts, "beta.ttf")))	# beta not on the card
        self.assertFalse(os.path.exists(os.path.join(self.fonts, "Gone.ttf")))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.fonts, "alpha.ttf")).st_mode), 0o644)
        self.assertEqual(sorted(os.listdir(self.fonts)), ["alpha.ttf", "alpha2.ttf"])	# no temp file left
        self.assert_card_untouched()
        # again: nothing copied, the files as they were
        before = snapshot(self.data)
        rc, out, err = self.gi()
        self.assertEqual((rc, out), (0, ["missing alpha Gone.ttf", "done 0"]), err)
        self.assertEqual(snapshot(self.data), before)
        self.assert_card_untouched()

    def test_no_cabinets_looked_at(self):
        """data files are plain files: DirectX's cabinets in the redist
        folder are neither listed nor unpacked (cabextract not run), a file
        found nowhere is "missing" all the same"""
        subprocess.run(["chmod", "u+w", self.card, os.path.join(self.card, "redist")], check=True)
        for n in ("Jun2010_d3dx9_43_x86.cab", "gone.ttf.cab", "directx_Jun2010_redist.exe"):
            write(os.path.join(self.card, "redist/DirectX", n), b"MSCF fake")
        subprocess.run(["chmod", "-R", "a-w", self.card], check=True)
        self.card_before = snapshot(self.card)
        b = os.path.join(self.t, "cabbin")
        write(os.path.join(b, "cabextract"), FAKE_CABEXTRACT)
        os.chmod(os.path.join(b, "cabextract"), 0o755)
        rc, out, err = self.gi(env=dict(self.env, PATH=b + ":" + os.environ["PATH"]))
        self.assertEqual(rc, 0, err)
        self.assertIn("missing alpha Gone.ttf", out)
        self.assertIn("done 3", out)
        self.assertFalse(os.path.exists(os.path.join(self.t, "cabextract-calls")))
        self.assert_card_untouched()

    def test_all_there(self):
        for n in ("alpha.ttf", "alpha2.ttf", "Gone.ttf"):
            write(os.path.join(self.fonts, n), "mine " + n)
        write(os.path.join(self.data, "wine/sys.fon"), "mine")
        before = snapshot(self.data)
        rc, out, err = self.gi()
        self.assertEqual((rc, out), (0, ["done 0"]), err)
        self.assertEqual(snapshot(self.data), before)
        self.assertFalse(os.path.exists(os.path.join(self.t, "gi.lock")))	# not even the lock

    def test_link_kept(self):
        """a link at the path (to nothing) is there: not replaced"""
        os.makedirs(self.fonts)
        os.symlink("/nonexistent/alpha.ttf", os.path.join(self.fonts, "alpha.ttf"))
        rc, out, err = self.gi()
        self.assertEqual(rc, 0, err)
        self.assertNotIn("copied wine/prefix/drive_c/windows/Fonts/alpha.ttf", out)
        self.assertEqual(os.readlink(os.path.join(self.fonts, "alpha.ttf")), "/nonexistent/alpha.ttf")

    def test_left_by_a_stop(self):
        """a temp file of a cut run: removed, the file copied whole"""
        write(os.path.join(self.fonts, ".alpha.ttf.data-new"), "half")
        rc, out, err = self.gi()
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.text(os.path.join(self.fonts, "alpha.ttf")), "card alpha.ttf")
        self.assertFalse(os.path.exists(os.path.join(self.fonts, ".alpha.ttf.data-new")))

    def test_no_game_on_the_card(self):
        subprocess.run(["chmod", "u+w", self.card, os.path.join(self.card, "alpha")], check=True)
        os.rename(os.path.join(self.card, "alpha"), os.path.join(self.card, "alpha-renamed"))
        rc, out, err = self.gi()
        self.assertEqual((rc, out), (0, ["done 0"]), err)
        self.assertEqual(os.listdir(self.data), [])

    def test_game_folder_a_link(self):
        """/games of joined partitions: the game's folder a link"""
        subprocess.run(["chmod", "u+w", self.card, os.path.join(self.card, "alpha")], check=True)
        os.rename(os.path.join(self.card, "alpha"), os.path.join(self.t, "alpha-elsewhere"))
        os.symlink(os.path.join(self.t, "alpha-elsewhere"), os.path.join(self.card, "alpha"))
        rc, out, err = self.gi()
        self.assertEqual(rc, 0, err)
        self.assertIn("done 3", out)

    def test_usb_disk(self):
        write(os.path.join(self.run_dir, "usb-disk"), "/dev/x")
        rc, out, err = self.gi()
        self.assertEqual(rc, 1)
        self.assertEqual(out, ["fail usb-disk "])
        self.assertEqual(os.listdir(self.data), [])

    def test_busy(self):
        import fcntl
        with open(os.path.join(self.t, "gi.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out, err = self.gi()
        self.assertEqual(rc, 1)
        self.assertTrue(out and out[-1].startswith("fail busy"), out)
        self.assertEqual(os.listdir(self.data), [])

    def test_hooks_all_or_none(self):
        env = dict(self.env)
        del env["GAME_INSTALL_DATA"]
        rc, out, err = self.gi(env=env)
        self.assertEqual(rc, 2)
        self.assertIn("refused", err)
        self.assertEqual(os.listdir(self.data), [])

    # ---- card-recipes: its look in the shell ----

    def card_recipes(self, gi=FAKE_GI, mark=True, env=None, shell="sh"):
        b = os.path.join(self.t, "path")
        os.makedirs(b, exist_ok=True)
        write(os.path.join(b, "game-install"), gi)
        os.chmod(os.path.join(b, "game-install"), 0o755)
        subprocess.run(["chmod", "u+w", self.card], check=True)
        mark_file = os.path.join(self.card, ".recipes")
        if mark:
            write(mark_file, "id %s\n" % open(os.path.join(self.root, "card/id")).read().strip())
        elif os.path.exists(mark_file):
            os.remove(mark_file)
        subprocess.run(["chmod", "a-w", self.card], check=True)
        self.card_before = snapshot(self.card)	# the mark as this test put it
        e = dict(self.env, PATH=b + ":" + os.environ["PATH"], CARD_RECIPES_GAMES=self.card,
                 CARD_RECIPES_DATA=self.data, CARD_RECIPES_ROOT=self.root,
                 CARD_RECIPES_LOG=os.path.join(self.t, "card-recipes.log"),
                 CARD_RECIPES_CTL=os.path.join(self.t, "no-ctl"))
        e.update(env or {})
        r = subprocess.run([shell, CARD_RECIPES], env=e, capture_output=True, text=True, timeout=60)
        calls = open(os.path.join(self.t, "gi-calls")).read().splitlines() \
            if os.path.exists(os.path.join(self.t, "gi-calls")) else []
        if os.path.exists(os.path.join(self.t, "gi-calls")):
            os.remove(os.path.join(self.t, "gi-calls"))
        return r.returncode, calls, r.stderr

    def fill_data(self):
        for n in ("alpha.ttf", "alpha2.ttf", "Gone.ttf"):
            write(os.path.join(self.fonts, n), "mine " + n)
        write(os.path.join(self.data, "wine/sys.fon"), "mine")

    def test_shell_all_there_no_python(self):
        self.fill_data()
        rc, calls, err = self.card_recipes()
        self.assertEqual((rc, calls), (0, []), err)
        rc, calls, err = self._bb()
        self.assertEqual((rc, calls), (0, []), err)
        # the mark not the system's: the recipes only
        rc, calls, err = self.card_recipes(mark=False)
        self.assertEqual(calls, ["recipes"], err)

    def _bb(self, **kw):
        """busybox's sh, as the board's"""
        if not shutil.which("busybox"):
            self.skipTest("no busybox")
        d = os.path.join(self.t, "bb")
        os.makedirs(d, exist_ok=True)
        if not os.path.exists(os.path.join(d, "bbsh")):
            write(os.path.join(d, "bbsh"), "#!/bin/sh\nexec busybox sh \"$@\"\n")
            os.chmod(os.path.join(d, "bbsh"), 0o755)
        return self.card_recipes(shell=os.path.join(d, "bbsh"), **kw)

    def test_shell_missing_runs_data(self):
        self.fill_data()
        os.remove(os.path.join(self.fonts, "alpha2.ttf"))
        rc, calls, err = self.card_recipes()
        self.assertEqual((rc, calls), (0, ["data"]), err)	# the mark current: data only
        rc, calls, err = self._bb()
        self.assertEqual((rc, calls), (0, ["data"]), err)
        rc, calls, err = self.card_recipes(mark=False)
        self.assertEqual(calls, ["data", "recipes"], err)

    def test_shell_game_not_on_card(self):
        """beta's file is not on /data, beta is not on the card: nothing"""
        self.fill_data()
        rc, calls, err = self.card_recipes()
        self.assertFalse(os.path.exists(os.path.join(self.fonts, "beta.ttf")))
        self.assertEqual((rc, calls), (0, []), err)

    def test_shell_link_there(self):
        """as game-install data: a link (to nothing) at the path is there"""
        self.fill_data()
        os.remove(os.path.join(self.fonts, "alpha.ttf"))
        os.symlink("/nonexistent/x", os.path.join(self.fonts, "alpha.ttf"))
        rc, calls, err = self.card_recipes()
        self.assertEqual((rc, calls), (0, []), err)

    def test_shell_no_list(self):
        subprocess.run(["chmod", "-R", "u+w", self.root], check=True)
        os.remove(os.path.join(self.root, "card/data.list"))
        rc, calls, err = self.card_recipes()
        self.assertEqual((rc, calls), (0, []), err)

    def test_shell_data_cut(self):
        """game-install data hanging past the limit: stopped, said in the log,
        card-recipes goes on (the recipes still run when the mark is not the
        system's) and ends as the recipes say; nothing left in TMPDIR"""
        import time as _time
        self.fill_data()
        os.remove(os.path.join(self.fonts, "alpha.ttf"))
        tmp = os.path.join(self.t, "tmp")
        os.makedirs(tmp)
        t0 = _time.monotonic()
        rc, calls, err = self.card_recipes(gi=SLOW_GI, mark=False,
                                           env={"CARD_RECIPES_DATA_LIMIT": "1", "TMPDIR": tmp})
        took = _time.monotonic() - t0
        self.assertEqual((rc, calls), (0, ["data", "recipes"]), err)
        self.assertLess(took, 10)
        log = self.text(os.path.join(self.t, "card-recipes.log"))
        self.assertIn(": data: rc 124 in ", log)
        self.assertIn("cut after 1 s: the next start tries again", log)
        self.assertIn(": recipes: rc 0 in ", log)
        # the stopped game-install's runner cleans up once it is gone
        for _ in range(50):
            if not os.listdir(tmp):
                break
            _time.sleep(0.1)
        self.assertEqual(os.listdir(tmp), [])
        # busybox's sh, as the board's
        rc, calls, err = self._bb(gi=SLOW_GI, mark=False, env={"CARD_RECIPES_DATA_LIMIT": "1", "TMPDIR": tmp})
        self.assertEqual((rc, calls), (0, ["data", "recipes"]), err)
        for _ in range(50):
            if not os.listdir(tmp):
                break
            _time.sleep(0.1)
        self.assertEqual(os.listdir(tmp), [])
        # the mark current: card-recipes ends after the cut data step, 0
        rc, calls, err = self.card_recipes(gi=SLOW_GI, env={"CARD_RECIPES_DATA_LIMIT": "1", "TMPDIR": tmp})
        self.assertEqual((rc, calls), (0, ["data"]), err)

    def test_shell_hooks_all_or_none(self):
        rc, calls, err = self.card_recipes(env={"CARD_RECIPES_DATA": ""})
        self.assertEqual((rc, calls), (2, []))
        self.assertIn("refused", err)

    def test_shell_with_game_install(self):
        """card-recipes with the real game-install: the files copied, said in
        the log; the next start runs no Python (a file of none of the redist
        folders aside: Gone.ttf put there by hand)"""
        rc, calls, err = self.card_recipes(gi=REAL_GI)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.text(os.path.join(self.fonts, "alpha.ttf")), "card alpha.ttf")
        self.assertEqual(self.text(os.path.join(self.fonts, "alpha2.ttf")), "card alpha2.ttf")
        log = self.text(os.path.join(self.t, "card-recipes.log"))
        self.assertIn(": data: rc 0 in ", log)
        self.assertIn("copied wine/prefix/drive_c/windows/Fonts/alpha.ttf", log)
        self.assertIn("missing alpha Gone.ttf", log)
        write(os.path.join(self.fonts, "Gone.ttf"), "by hand")
        before = snapshot(self.data)
        rc, calls, err = self.card_recipes(gi=FAKE_GI)
        self.assertEqual((rc, calls), (0, []), err)
        self.assertEqual(snapshot(self.data), before)
        self.assert_card_untouched()


if __name__ == "__main__":
    unittest.main(verbosity=1, warnings="ignore")
