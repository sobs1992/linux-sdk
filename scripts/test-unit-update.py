#!/usr/bin/env python3
"""Tests of scripts/unit-update.py without a unit: a fake unit answers its
shell commands (Unit.sh/copy overridden, a clock of its own), the package a
small one made here in a temporary directory. No ssh, no real unit, no
real disk. Run: python3 scripts/test-unit-update.py"""
import hashlib
import importlib.util
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("unit_update", os.path.join(HERE, "unit-update.py"))
uu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uu)

REL_NEW = "FIRMWARE=ogu\nBUILT=2026-11-29\nSDK=abc1234\nBARE_APP=def5678\nBUILD=478\n"
REL_OLD = "FIRMWARE=ogu\nBUILT=2026-11-28\nSDK=0000000\nBARE_APP=1111111\n"	# before build numbers
REL_NO_BUILD = REL_NEW.replace("BUILD=478\n", "")
BIN_NEW = b"bare_app new\n"


def make_package(d, rel=REL_NEW, fw="ogu"):
    """a package as mkimage.sh makes it: BUILD= of update.ini that of rel's
    (none: made before build numbers)"""
    sysbuf = io.BytesIO()
    import lzma
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as t:
        for name, data in (("./etc/sdk-release", rel.encode()), ("./usr/bin/bare_app", BIN_NEW),
                           ("./etc/system-keep", b"etc/bare_app.conf\n")):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    sysbuf.write(lzma.compress(raw.getvalue()))
    sys_xz = sysbuf.getvalue()
    build = uu.kv(rel).get("BUILD")
    ini = ("FIRMWARE=%s\nVERSION=2026-11-29 abc1234\nSYSTEM=system.tar.xz\nSHA256=%s\nSIZE_MB=1\n%s"
           % (fw, hashlib.sha256(sys_xz).hexdigest(), "BUILD=%s\n" % build if build else "")).encode()
    path = os.path.join(d, "%s-%s2026-11-29-abc1234.upd" % (fw, build + "-" if build else ""))
    with tarfile.open(path, "w") as t:
        for name, data in (("update.ini", ini), ("system.tar.xz", sys_xz)):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return path


class FakeUnit(uu.Unit):
    """a unit: its state in fields; the commands of unit-update.py answered
    by their first word or tag"""

    def __init__(self, name="u1", **kw):
        super().__init__(name, lambda m: self.log.append(m))
        self.log = []
        self.clock = 0.0
        self.boot = "11111111-1111-1111-1111-111111111111"
        self.rel = REL_OLD
        self.slot, self.ab_slot, self.ab_try = "a", "a", "none"
        self.updates = {"other.upd": "x", "ogu-old.upd": "y"}	# /data/updates
        self.record = ["ogu-old.upd"]
        self.keep = {"/etc/bare_app.conf": "a" * 32}
        self.bin_new = True		# the new slot's bare_app as the package's
        self.extra = ""			# lines added to the probe
        self.free_kb = 4 << 20
        self.up = True
        self.reboots = False	# None: never comes back; "same": no restart
        self.falls_back = False
        self.commits = True
        self.install_err = None
        self.keep_changes = False
        self.down_until = None
        self.down_at = None
        self.lag = 0		# s the old system still answers after the reboot command
        self.glitch = False	# its first answer after that command lost (ssh)
        self.cmds = []
        self.rel_after = REL_NEW	# the new slot's /etc/sdk-release
        self.__dict__.update(kw)

    def now(self):
        return self.clock

    def going_down(self):
        if self.down_at is not None and self.clock >= self.down_at:
            self.down_at = None
            self.up = False

    def sleep(self, s):
        self.clock += s
        self.going_down()
        if self.down_until is not None and self.clock >= self.down_until:
            self.down_until = None
            if self.reboots is None:
                self.up = False
                return
            self.up = True
            if self.falls_back:
                self.boot = "33333333-3333-3333-3333-333333333333"
                self.ab_try, self.ab_slot = "none", self.slot
                return
            self.boot = "22222222-2222-2222-2222-222222222222"
            self.slot = self.ab_try
            self.rel = self.rel_after
            self.ab_try_started = True
            self.commit_at = self.clock + 30

    def ab(self):
        if getattr(self, "commit_at", None) is not None and self.clock >= self.commit_at and self.commits:
            self.ab_slot, self.ab_try = self.slot, "none"
        return "running=%s\nab_slot=%s\nab_try=%s\nab_left=0\nab_failed=none\n" % (
            self.slot, self.ab_slot, self.ab_try)

    def sh(self, cmd, timeout=60, stdin=None):
        self.cmds.append(cmd)
        self.clock += 0.5
        self.going_down()
        if not self.up:
            return 255, ""
        if cmd.startswith(": probe"):
            o = "boot_id=%s\n" % self.boot
            o += "".join("rel_" + l + "\n" for l in self.rel.splitlines())
            o += "".join("ab." + l + "\n" for l in self.ab().splitlines())
            o += "data_free_kb=%d\nbare_app=123\nstate_age=1\nproc=sh\nproc=bare_app\n" % self.free_kb
            return 0, o + self.extra
        if cmd.startswith(": keep"):
            k = dict(self.keep)
            if self.keep_changes and self.rel == self.rel_after:
                k["/etc/bare_app.conf"] = "b" * 32
            return 0, "".join("%s  %s\n" % (v, f) for f, v in sorted(k.items()))
        if cmd.startswith("cat /proc/sys/kernel/random/boot_id"):
            if self.glitch and self.down_at is not None:
                self.glitch = False
                return 255, ""
            return 0, self.boot + "\n"
        if cmd.startswith("mkdir -p /data/updates && md5sum"):
            n = cmd.split("/data/updates/")[-1].split()[0].strip("'")
            return (0, self.updates[n] + "  x\n") if n in self.updates else (1, "")
        if cmd.startswith("md5sum /data/updates/"):
            n = cmd.split("/data/updates/")[-1].strip().strip("'")
            return 0, self.updates.get(n, "") + "  x\n"
        if cmd.startswith("mv -f"):
            a, b = [x.strip("'").split("/data/updates/")[-1] for x in cmd.split()[2:4]]
            self.updates[b] = self.updates.pop(a)
            return 0, ""
        if cmd.startswith("grep -qx"):
            n = cmd.split()[2].strip("'")
            if n not in self.record:
                self.record.append(n)
            return 0, ""
        if cmd.startswith("rm -f /data/updates/"):
            self.updates.pop(cmd.split("/data/updates/")[-1].strip("'"), None)
            return 0, ""
        if cmd.startswith("system-update"):
            if self.install_err:
                return 1, "step 1/6 check\nsystem-update: %s\n" % self.install_err
            self.ab_try = "b" if self.slot == "a" else "a"
            return 0, "step 1/6 check\nstep 2/6 verify\nprogress 100\nstep 6/6 boot\ndone 2026-11-29 abc1234\n"
        if cmd == "ab-state":
            return 0, self.ab()
        if cmd.startswith("(sleep 1; /sbin/reboot)"):
            if self.reboots == "same":
                return 0, ""
            self.down_at = self.clock + self.lag
            self.down_until = self.clock + self.lag + 25
            self.going_down()
            return 0, ""
        if cmd.startswith("cat /etc/sdk-release"):
            return 0, self.rel
        if cmd.startswith(": sums"):
            out = ""
            for n in cmd.split("\n", 1)[1].split()[1:]:
                if n == "/etc/sdk-release":
                    out += "%s  %s\n" % (hashlib.md5(self.rel.encode()).hexdigest(), n)
                elif n == "/usr/bin/bare_app":
                    out += "%s  %s\n" % (hashlib.md5(BIN_NEW if self.bin_new else b"x").hexdigest(), n)
                elif n == "/etc/system-keep":
                    out += "%s  %s\n" % (hashlib.md5(b"etc/bare_app.conf\n").hexdigest(), n)
            return 0, out
        if cmd.startswith(": clean"):
            return 0, "\n".join(self.record) + "\n----\n" + "\n".join(sorted(self.updates)) + "\n"
        if cmd.startswith("cd /data/updates && rm -f"):
            for n in cmd.split()[5:]:
                self.updates.pop(n.strip("'"), None)
            return 0, ""
        if cmd.startswith("printf"):
            self.record = [x.strip("'") for x in cmd.split()[2:-2]]
            return 0, ""
        raise AssertionError("unexpected command: " + cmd[:80])

    def copy(self, local, remote):
        self.updates[remote.split("/data/updates/")[-1]] = uu.md5_file(local)
        return True, ""


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="unit-update-", dir=os.path.expanduser("~/.cache"))
        cls.pkg = uu.package_info(make_package(cls.tmp))

    def run1(self, pkg=None, **kw):
        u = FakeUnit(**kw)
        res = uu.run_units([u], pkg or self.pkg, lambda m: None)
        return u, res[u.name]

    def test_package_info(self):
        p = self.pkg
        self.assertEqual(p["ini"]["VERSION"], "2026-11-29 abc1234")
        self.assertEqual(p["release"]["SDK"], "abc1234")
        self.assertEqual(p["sums"]["usr/bin/bare_app"], hashlib.md5(BIN_NEW).hexdigest())
        self.assertNotIn("usr/bin/bare_app_wine", p["sums"])	# absent ones skipped

    def test_ok(self):
        u, (code, line) = self.run1()
        self.assertEqual(code, 0, line)
        self.assertIn("slot b", line)
        self.assertEqual([n for n, _ in u.times], ["check", "copy", "install", "reboot", "commit", "verify", "clean"])
        # the old own package gone, another's stays, the installed one stays
        self.assertEqual(sorted(u.updates), ["ogu-478-2026-11-29-abc1234.upd", "other.upd"])
        self.assertEqual(u.record, ["ogu-478-2026-11-29-abc1234.upd"])
        # the build number in the unit's line and in what it said
        self.assertTrue(line.startswith("OK build 478, 2026-11-29 abc1234, slot b"), line)
        self.assertTrue(any("runs slot a, 2026-11-28 0000000; installs build 478, 2026-11-29 abc1234" in m
                            for m in u.log), u.log)

    def test_build_verified(self):
        # the new system's BUILD not the package's: verify says it
        u, (code, line) = self.run1(rel_after=REL_NEW.replace("BUILD=478", "BUILD=477"))
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("sdk-release BUILD=477, the package 478", line)
        u, (code, line) = self.run1(rel_after=REL_NO_BUILD)
        self.assertIn("sdk-release BUILD=None, the package 478", line)

    def test_package_without_build(self):
        # a package made before build numbers (ec7dc7d's): installed, said as before
        pkg = uu.package_info(make_package(tempfile.mkdtemp(dir=self.tmp), rel=REL_NO_BUILD))
        self.assertEqual((pkg["name"], pkg["label"]), ("ogu-2026-11-29-abc1234.upd", "2026-11-29 abc1234"))
        u, (code, line) = self.run1(pkg=pkg, rel_after=REL_NO_BUILD)
        self.assertEqual(code, 0, line)
        self.assertTrue(line.startswith("OK 2026-11-29 abc1234, slot b"), line)

    def test_older_said(self):
        u, (code, line) = self.run1(rel=REL_OLD + "BUILD=480\n")
        self.assertEqual(code, 0, line)
        self.assertTrue(any("installs build 478, 2026-11-29 abc1234 (older than the one running" in m
                            for m in u.log), u.log)
        self.assertEqual(uu.build_number("478-dirty"), 478)
        self.assertEqual([uu.build_number(x) for x in ("", None, "12x", "-1", "478-clean")], [None] * 5)
        self.assertTrue(any(c.startswith("system-update /data/updates/") for c in u.cmds))

    def refused(self, why, **kw):
        u, (code, line) = self.run1(**kw)
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("refused", line)
        self.assertIn(why, line)
        self.assertFalse(any(c.startswith("system-update") or c.startswith("(sleep") for c in u.cmds), u.cmds)
        self.assertEqual(sorted(u.updates), ["ogu-old.upd", "other.upd"])	# not copied
        return line

    def test_refuse_game_state(self):
        self.refused("a game runs: worms", extra='state_running="worms"\n')

    def test_state_stale_is_no_game(self):
        u, (code, line) = self.run1(extra='state_age=10\nstate_running="worms"\n')
        self.assertEqual(code, 0, line)

    def test_refuse_game_games_json(self):
        self.refused("a game runs: nfsu", extra="games_running=nfsu\n")

    def test_refuse_game_proc(self):
        self.refused("bare_app_wine", extra="proc=bare_app_wine\n")

    def test_refuse_usb_disk(self):
        self.refused("USB disk", extra="usb_disk=1\n")

    def test_refuse_update_lock(self):
        self.refused("system-update", extra="lock_update=1\n")

    def test_refuse_install_lock(self):
        self.refused("game-install", extra="lock_install=1\n")

    def test_refuse_space(self):
        self.refused("/data has 0 MiB free", free_kb=10)

    def test_refuse_pending_try(self):
        self.refused("a try of slot b is pending", ab_try="b")

    def test_refuse_firmware(self):
        self.refused('the unit is "oga"', rel=REL_OLD.replace("ogu", "oga"))

    def test_unreachable(self):
        u, (code, line) = self.run1(up=False)
        self.assertEqual(code, uu.EXIT_FAIL)
        self.assertIn("not reachable", line)

    def test_install_error(self):
        u, (code, line) = self.run1(install_err="cannot format /dev/mmcblk1p4")
        self.assertEqual(code, uu.EXIT_FAIL)
        self.assertIn("cannot format", line)
        self.assertFalse(any(c.startswith("(sleep") for c in u.cmds))	# no reboot

    def test_game_started_during_install(self):
        # the check passed, then a game was started while the package was
        # copied and installed: installed, not restarted
        class Late(FakeUnit):
            def sh(self, cmd, timeout=60, stdin=None):
                r = super().sh(cmd, timeout, stdin)
                if cmd.startswith("system-update"):
                    self.extra = 'state_running="worms"\n'
                return r
        u = Late()
        res = uu.run_units([u], self.pkg, lambda m: None)
        code, line = res[u.name]
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("NOT restarted: a game runs: worms", line)
        self.assertTrue(any(c.startswith("system-update") for c in u.cmds))
        self.assertFalse(any(c.startswith("(sleep") for c in u.cmds), u.cmds)	# no reboot

    def test_no_restart(self):
        u, (code, line) = self.run1(reboots="same")
        self.assertEqual(code, uu.EXIT_LOST, line)
        self.assertIn("did not restart", line)

    def test_old_system_answers_a_while(self):
        # the old system's answers after the reboot command are not its return
        u, (code, line) = self.run1(lag=12, glitch=True)
        self.assertEqual(code, 0, line)

    def test_never_back(self):
        u, (code, line) = self.run1(reboots=None)
        self.assertEqual(code, uu.EXIT_LOST, line)
        self.assertIn("no answer for 180 s", line)
        # nothing after: no clean, the old packages stay
        self.assertIn("ogu-old.upd", u.updates)
        self.assertLessEqual(u.clock, uu.BACK_S + 30)

    def test_fell_back(self):
        u, (code, line) = self.run1(falls_back=True)
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("not the new b", line)
        self.assertIn("ogu-old.upd", u.updates)

    def test_not_committed(self):
        u, (code, line) = self.run1(commits=False)
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("not committed", line)

    def test_key_file_differs(self):
        u, (code, line) = self.run1(bin_new=False)
        self.assertIn("/usr/bin/bare_app differs", line)
        self.assertEqual(code, uu.EXIT_FAIL)

    def test_own_file_changed(self):
        u, (code, line) = self.run1(keep_changes=True)
        self.assertEqual(code, uu.EXIT_FAIL, line)
        self.assertIn("own file /etc/bare_app.conf", line)

    def test_copy_damaged(self):
        class Bad(FakeUnit):
            def copy(self, local, remote):
                self.updates[remote.split("/data/updates/")[-1]] = "0" * 32
                return True, ""
        u = Bad()
        code, line = uu.run_units([u], self.pkg, lambda m: None)[u.name]
        self.assertEqual(code, uu.EXIT_FAIL)
        self.assertIn("damaged", line)
        self.assertNotIn("ogu-478-2026-11-29-abc1234.upd.part", u.updates)
        self.assertNotIn("ogu-478-2026-11-29-abc1234.upd", u.updates)

    def test_two_units_one_refused(self):
        a, b = FakeUnit("u1", extra="usb_disk=1\n"), FakeUnit("u2")
        res = uu.run_units([a, b], self.pkg, lambda m: None)
        self.assertEqual(res["u1"][0], uu.EXIT_FAIL)
        self.assertEqual(res["u2"][0], 0, res["u2"][1])

    def test_parse_probe_real(self):
        # the probe's shell lines on a state.json and games.json as bare_app writes them
        d = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(d, "state.json"), "w") as f:
            f.write('{"running": "worms", "pid": 7, "minimized": false}\n')
        with open(os.path.join(d, "games.json"), "w") as f:
            f.write('{"version": 1, "pid": 3145, "running": {"folder": "nfsu", "pid": 9},\n "games": []}\n')
        sh = [l for l in uu.PROBE.splitlines() if "state.json" in l or "games.json" in l or l.startswith("if [ -f")]
        script = "\n".join(sh).replace("/run/bare_app", d)
        o = subprocess.run(["sh", "-c", script], capture_output=True, text=True).stdout
        p = uu.parse_probe(o)
        self.assertEqual(p.get("state_running"), '"worms"')
        self.assertEqual(p.get("games_running"), "nfsu")

    def test_dirty_tree(self):
        d = tempfile.mkdtemp(dir=self.tmp)
        g = lambda *a: subprocess.run(["git", "-C", d] + list(a), capture_output=True, check=True)
        g("init", "-q", "-b", "master")
        with open(os.path.join(d, "f"), "w") as f:
            f.write("1")
        g("add", "f")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "1")
        self.assertEqual(uu.tree_dirty(d), "")
        with open(os.path.join(d, "untracked"), "w") as f:
            f.write("1")
        self.assertEqual(uu.tree_dirty(d), "")	# as git describe --dirty
        with open(os.path.join(d, "f"), "w") as f:
            f.write("2")
        self.assertIn("f", uu.tree_dirty(d))
        old = uu.SDK
        uu.SDK = d
        try:
            with self.assertRaises(uu.Fail) as e:
                uu.build("ogu", False, lambda m: None)
            self.assertIn("--dirty", str(e.exception))
        finally:
            uu.SDK = old

    def git_repo(self, commits=2):
        d = tempfile.mkdtemp(dir=self.tmp)
        g = lambda *a: subprocess.run(["git", "-C", d] + list(a), capture_output=True, check=True)
        g("init", "-q", "-b", "master")
        for i in range(commits):
            with open(os.path.join(d, "f"), "w") as f:
                f.write(str(i))
            g("add", "f")
            g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", str(i))
        return d, g

    def test_shallow_refused(self):
        """a shallow clone: no package (its build number would be wrong), said
        before anything is built, with what to do"""
        d, _ = self.git_repo(3)
        c = os.path.join(self.tmp, "shallow")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + d, c], capture_output=True, check=True)
        self.assertIsNone(uu.history_whole(d))
        self.assertIn("shallow", uu.history_whole(c))
        old = uu.SDK
        uu.SDK = c
        try:
            with self.assertRaises(uu.Fail) as e:
                uu.build("ogu", True, lambda m: self.fail("built"))
            self.assertEqual(e.exception.code, uu.EXIT_BUILD)
            self.assertIn("fetch --unshallow", str(e.exception))
        finally:
            uu.SDK = old

    def test_post_build_number(self):
        """board/common/buildroot/post-build.sh's /etc/sdk-release: BUILD= the
        count of the SDK's commits, -dirty with changes; none (and said) in a
        shallow clone or out of git; the other lines as before. A copy of the
        script in a repository of its own (its SDK is where it lies)"""
        src = os.path.join(os.path.dirname(HERE), "board", "common", "buildroot", "post-build.sh")

        def sdk_with_script(d, g):
            p = os.path.join(d, "board", "common", "buildroot")
            os.makedirs(p)
            with open(src) as f, open(os.path.join(p, "post-build.sh"), "w") as o:
                o.write(f.read())
            if g:
                g("add", "board")
                g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "script")
            return os.path.join(p, "post-build.sh")

        def run(script):
            t = tempfile.mkdtemp(dir=self.tmp)
            os.makedirs(os.path.join(t, "etc"))
            env = dict(os.environ, BASE_DIR="/x/output/ogu/buildroot", GIT_CEILING_DIRECTORIES=self.tmp)
            r = subprocess.run(["sh", script, t], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(t, "etc", "sdk-release")) as f:
                return uu.kv(f.read()), r.stderr

        d, g = self.git_repo(4)
        script = sdk_with_script(d, g)	# 5 commits
        rel, err = run(script)
        self.assertEqual(rel.get("BUILD"), "5")
        self.assertEqual((rel["FIRMWARE"], rel["BARE_APP"]), ("ogu", "unknown"))
        self.assertNotIn("-dirty", rel["SDK"])
        with open(os.path.join(d, "f"), "w") as f:
            f.write("changed")
        rel, err = run(script)
        self.assertEqual(rel.get("BUILD"), "5-dirty")
        self.assertTrue(rel["SDK"].endswith("-dirty"))
        c = os.path.join(self.tmp, "shallow-sdk")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + d, c], capture_output=True, check=True)
        rel, err = run(os.path.join(c, "board", "common", "buildroot", "post-build.sh"))
        self.assertNotIn("BUILD", rel)
        self.assertIn("git fetch --unshallow", err)
        n = tempfile.mkdtemp(dir=self.tmp)
        rel, err = run(sdk_with_script(n, None))
        self.assertNotIn("BUILD", rel)
        self.assertEqual(rel["SDK"], "unknown")

    def test_clean_plan(self):
        rm, rec = uu.clean_plan(["a.upd", "b.upd", "../x.upd", "gone.upd"], ["a.upd", "b.upd", "c.upd"], "b.upd")
        self.assertEqual(rm, ["a.upd"])
        self.assertEqual(rec, ["b.upd"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
