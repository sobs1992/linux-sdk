#!/usr/bin/env python3
"""unit-update.py: a system update of GO Ultra units from the PC, one command
(docs/boards/ogu.md, "Обновление системы"; the A/B mechanism: ab-state,
system-update).

  scripts/unit-update.py FW HOST... [--dirty] [--upd FILE]

  FW      the firmware (ogu)
  HOST    a unit: an address or ogu1 (192.168.7.2), ogu2 (192.168.8.2)
  --dirty build even with changes not committed (the version says -dirty)
  --upd   install this package instead of building one

Steps:
  1. build   the package of the current commit: bare_app and the SDK's own
             packages rebuilt (rootfs-make BR=<pkg>-rebuild), rootfs, update
             (make FW=FW update); a tree with changes is refused without --dirty,
             a history not whole (a shallow clone: no build number) always
  then for every unit at the same time (one unit's failure stops only it):
  2. check   reachable; no game running, not a USB disk, no install going on
             (system-update, game-install), room on /data; the md5 of the
             unit's own files (/etc/system-keep)
  3. copy    to /data/updates/<name>.part, md5 checked, renamed
  4. install /usr/sbin/system-update, the same program as the update screen's
  5. reboot  /sbin/reboot (as the screen's "Перезагрузить сейчас"), then waits
             for a new start (another boot_id) for 3 minutes; past that nothing
             more is done (exit status 3, what to check printed)
  6. commit  the new system runs from the other slot and S99ab committed it
             (ab_slot = running, ab_try none)
  7. verify  /etc/sdk-release (with its build number, BUILD) and key files
             equal to the package's, the unit's own files the same as before
  8. clean   the packages this tool copied there before are removed (the list
             /data/updates/.unit-update); the installed one stays, others too

A version is said with its build number first ("build 478, 2026-11-30
abc1234"; packages and systems made before build numbers: without it). The
time of every step is printed, and one line per unit at the end. Exit
status: 0 all done, 1 a unit failed, 2 the build or the arguments, 3 a unit
did not come back.

Tests (scripts/test-unit-update.py) import this file and give Unit a fake
shell (Unit.sh, Unit.copy); there is no fallback to a real unit in them.
"""
import argparse
import hashlib
import io
import os
import re
import shlex
import subprocess
import sys
import tarfile
import threading
import time

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALIASES = {"ogu1": "192.168.7.2", "ogu2": "192.168.8.2"}
UPDATES = "/data/updates"
RECORD = UPDATES + "/.unit-update"	# the packages this tool copied
BACK_S = 180		# a unit has this long to come back after its reboot
DOWN_S = 60		# ... and to go down after the reboot command
COMMIT_S = 120		# S99ab commits 30 s after bare_app is up
POLL_S = 3
# files of a slot compared with the package after the start (those absent
# from the package are skipped)
KEY_FILES = ("etc/sdk-release", "usr/bin/bare_app", "usr/bin/bare_app_wine",
             "usr/lib/bare-web/bare_web.py", "usr/sbin/system-update", "usr/sbin/ab-state",
             "usr/bin/game-install", "usr/share/game-recipes/scripts/gamerecipe.py",
             "usr/share/game-recipes/games/games.manifest", "etc/system-keep")
# the processes of a game (bare_app's state.json says it too while bare_app runs)
GAME_PROCS = re.compile(r"^(bare_app_wine|bare_app_doom|wine.*|.*\.exe|xash3d|vcmiclient|"
                        r"rbdoom.*|iortcw.*|ioquake.*|chocolate-doom|Sam.*|ssam.*)$")

EXIT_OK, EXIT_FAIL, EXIT_BUILD, EXIT_LOST = 0, 1, 2, 3


class Fail(Exception):
    """a unit's update stops here"""
    def __init__(self, msg, code=EXIT_FAIL):
        super().__init__(msg)
        self.code = code


# ---- the package ------------------------------------------------------------

def kv(text, prefix=""):
    out = {}
    for line in text.splitlines():
        k, eq, v = line.partition("=")
        if eq and k.startswith(prefix):
            out[k[len(prefix):].strip()] = v.strip()
    return out


def package_info(path):
    """update.ini of a package and the md5 of its KEY_FILES (one pass through
    its system.tar.xz)"""
    with tarfile.open(path) as outer:
        ini = kv(outer.extractfile("update.ini").read().decode())
        system = ini.get("SYSTEM")
        if not system or not ini.get("FIRMWARE") or not ini.get("VERSION"):
            raise Fail("%s: update.ini without FIRMWARE, VERSION or SYSTEM" % path, EXIT_BUILD)
        want = set(KEY_FILES)
        sums, release = {}, None
        with tarfile.open(fileobj=outer.extractfile(system), mode="r|xz") as inner:
            for m in inner:
                n = m.name[2:] if m.name.startswith("./") else m.name
                if n in want and m.isfile():
                    data = inner.extractfile(m).read()
                    sums[n] = hashlib.md5(data).hexdigest()
                    if n == "etc/sdk-release":
                        release = kv(data.decode())
    if release is None:
        raise Fail("%s: no /etc/sdk-release in it" % path, EXIT_BUILD)
    return {"ini": ini, "sums": sums, "release": release, "md5": md5_file(path),
            "name": os.path.basename(path), "path": path, "size": os.path.getsize(path),
            "label": label(ini.get("BUILD"), ini["VERSION"])}


def build_number(build):
    """the number of BUILD= ("478", "478-dirty"), None none"""
    m = re.match(r"^(\d{1,9})(-dirty)?$", build or "")
    return int(m.group(1)) if m else None


def label(build, version):
    """a version with its build number first, as it was without one"""
    return "build %s, %s" % (build, version) if build_number(build) is not None else version


def release_label(rel):
    """a /etc/sdk-release's version: build N, <built> <SDK commit>"""
    return label(rel.get("BUILD"), " ".join(x for x in (rel.get("BUILT"), rel.get("SDK")) if x))


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---- the build ----------------------------------------------------------------

def tree_dirty(repo):
    """the changes git describe --dirty sees (tracked files, a submodule's
    commit), "" none"""
    r = subprocess.run(["git", "-C", repo, "status", "--porcelain", "--untracked-files=no"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return "git status failed: " + r.stderr.strip()
    return r.stdout.strip()


def local_packages(fw):
    """the SDK's own Buildroot packages (SITE_METHOD local) this firmware
    built: their rebuild takes the tree as it is now"""
    build = os.path.join(SDK, "output", fw, "buildroot", "build")
    names = []
    for mk in ("bare-app", "game-frame", "ddr-tools", "oga-pad"):
        if any(d.startswith(mk + "-") and d[len(mk) + 1:][:1].isdigit()
               for d in (os.listdir(build) if os.path.isdir(build) else ())):
            names.append(mk)
    return names


def history_whole(repo):
    """None: the history is whole (the build number, git rev-list --count,
    is right); else why not"""
    r = subprocess.run(["git", "-C", repo, "rev-parse", "--is-shallow-repository"], capture_output=True, text=True)
    if r.returncode != 0:
        return "not a git tree (%s)" % r.stderr.strip()
    if r.stdout.strip() != "false":
        return "a shallow clone: its commits are not all there, the build number would be wrong"
    return None


def build(fw, dirty_ok, log):
    why = history_whole(SDK)
    if why:
        raise Fail("%s: %s; get the whole history first: git -C %s fetch --unshallow" % (SDK, why, SDK), EXIT_BUILD)
    for repo in (SDK, os.path.join(SDK, "apps", "bare_app")):
        d = tree_dirty(repo)
        if d and not dirty_ok:
            raise Fail("%s has changes not committed:\n%s\n"
                       "commit them, or --dirty for a package named -dirty" % (repo, d), EXIT_BUILD)
    pkgs = local_packages(fw)
    steps = []
    if pkgs:
        steps.append(["make", "FW=" + fw, "rootfs-make", "BR=" + " ".join(p + "-rebuild" for p in pkgs)])
    steps += [["make", "FW=" + fw, "rootfs"], ["make", "FW=" + fw, "update"]]
    out_log = os.path.join(os.path.expanduser("~/.cache"), "unit-update-build.log")
    os.makedirs(os.path.dirname(out_log), exist_ok=True)
    upd = None
    with open(out_log, "w") as f:
        for cmd in steps:
            # a scope of its own with a memory cap: an OOM kill stays in it
            # (the build machine's rule, 14 GB)
            run = cmd
            if subprocess.run(["sh", "-c", "command -v systemd-run"], capture_output=True).returncode == 0:
                run = ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=9G", "--"] + cmd
            log("  " + " ".join(cmd))
            f.write("$ %s\n" % " ".join(cmd))
            f.flush()
            p = subprocess.Popen(run, cwd=SDK, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                f.write(line)
                m = re.match(r"^Update: (\S+\.upd) ", line)
                if m:
                    upd = m.group(1)
            if p.wait() != 0:
                raise Fail("%s failed (exit %d), the log: %s" % (" ".join(cmd), p.returncode, out_log), EXIT_BUILD)
    if not upd or not os.path.isfile(upd):
        raise Fail("make update named no package, the log: " + out_log, EXIT_BUILD)
    return upd


# ---- a unit ---------------------------------------------------------------------

# what check reads of a unit, a "name=value" line each
PROBE = r""": probe
echo boot_id=$(cat /proc/sys/kernel/random/boot_id)
sed 's/^/rel_/' /etc/sdk-release 2>/dev/null
ab-state 2>/dev/null | sed 's/^/ab./'
[ -e /run/usb-disk ] && echo usb_disk=1
[ -d /run/system-update.lock ] && echo lock_update=1
if [ -e /run/game-install.lock ] && ! flock -n /run/game-install.lock true 2>/dev/null; then echo lock_install=1; fi
echo data_free_kb=$(df -k /data | awk 'NR == 2 { print $4 }')
echo bare_app=$(pidof bare_app)
s=/run/bare_app/state.json
if [ -f $s ]; then echo state_age=$(( $(date +%s) - $(stat -c %Y $s) )); sed -n 's/^{"running": \("[^"]*"\).*/state_running=\1/p' $s; fi
sed -n 's/^{"version": [0-9]*, "pid": [0-9]*, "running": {"folder": "\([^"]*\)".*/games_running=\1/p' /run/bare_app/games.json 2>/dev/null
for p in /proc/[0-9]*; do c=$(cat $p/comm 2>/dev/null) && echo "proc=$c"; done
"""

# the md5 of the unit's own files: every file under a /etc/system-keep path,
# links not followed (as system-update copies them)
KEEP_SUMS = r""": keep
for p in $(sed 's/#.*//' /etc/system-keep); do
	[ -e "/$p" ] || [ -L "/$p" ] || continue
	find "/$p" \( -type f -o -type l \) 2>/dev/null | sort | while IFS= read -r f; do
		if [ -L "$f" ]; then echo "link:$(readlink "$f")  $f"; else md5sum "$f"; fi
	done
done
"""


def parse_probe(text):
    v, procs = {}, []
    for line in text.splitlines():
        k, eq, val = line.partition("=")
        if not eq:
            continue
        if k == "proc":
            procs.append(val)
        else:
            v[k] = val
    v["procs"] = procs
    return v


def in_use(p):
    """what a restart of the unit would break now, None: nothing"""
    if p.get("usb_disk"):
        return "the card is given to a computer as a USB disk"
    if p.get("lock_install"):
        return "a game is being installed or removed (game-install)"
    run = p.get("state_running", "").strip('"') if p.get("state_running") and int(p.get("state_age") or 99) <= 3 else ""
    run = run or p.get("games_running", "")
    if run:
        return "a game runs: %s" % run
    procs = [c for c in p.get("procs", []) if GAME_PROCS.match(c)]
    if procs:
        return "a game's processes run: %s" % " ".join(sorted(set(procs)))
    return None


def refusal(p, pkg):
    """why this unit must not be updated now, None: it may be"""
    if not p.get("boot_id"):
        return "no answer to the check"
    if p.get("rel_FIRMWARE") != pkg["ini"]["FIRMWARE"]:
        return "the unit is \"%s\", the package is for \"%s\"" % (p.get("rel_FIRMWARE"), pkg["ini"]["FIRMWARE"])
    if p.get("ab.running") not in ("a", "b"):
        return "it does not run from an A/B slot (ab-state running=%s)" % p.get("ab.running")
    if p.get("ab.ab_try", "none") != "none":
        return "a try of slot %s is pending (an update installed, not started): start it first" % p["ab.ab_try"]
    if p.get("usb_disk"):
        return "the card is given to a computer as a USB disk"
    if p.get("lock_update"):
        return "an update is being installed (system-update)"
    if p.get("lock_install"):
        return "a game is being installed or removed (game-install)"
    why = in_use(p)
    if why:
        return why
    try:
        free = int(p.get("data_free_kb") or 0)
    except ValueError:
        free = 0
    if free * 1024 < pkg["size"] + (64 << 20):
        return "/data has %d MiB free, the package needs %d MiB" % (free >> 10, (pkg["size"] >> 20) + 64)
    return None


def parse_keep(text):
    out = {}
    for line in text.splitlines():
        s, sep, f = line.partition("  ")
        if sep:
            out[f] = s
    return out


def parse_install(text):
    """(steps seen, version done or None, the errors)"""
    steps = re.findall(r"^step (\d+)/\d+ (\w+)", text, re.M)
    done = re.search(r"^done (.+)$", text, re.M)
    errs = [l for l in text.splitlines() if l.startswith("system-update: ")]
    return [s[1] for s in steps], (done.group(1).strip() if done else None), errs


def parse_sums(text):
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-f]{32})  /(.+)$", line)
        if m:
            out[m.group(2)] = m.group(1)
    return out


def clean_plan(record, listing, installed):
    """what to remove of /data/updates: the packages of the record that are
    there, not the one installed; the new record"""
    there = set(listing)
    mine = [n for n in record if n and "/" not in n and n.endswith(".upd")]
    remove = [n for n in mine if n != installed and n in there]
    return remove, [installed]


class Unit:
    SSH = ["ssh", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR", "-o", "BatchMode=yes",
           "-o", "ControlPath=none", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]

    def __init__(self, host, out):
        self.host = ALIASES.get(host, host)
        self.name = host
        self.out = out
        self.times = []

    def say(self, msg):
        self.out("[%s] %s" % (self.name, msg))

    # the shell of the unit: (exit status, output); 255 no connection
    def sh(self, cmd, timeout=60, stdin=None):
        try:
            r = subprocess.run(self.SSH + ["root@" + self.host, cmd], capture_output=True, text=True,
                               timeout=timeout, input=stdin)
        except subprocess.TimeoutExpired:
            return 255, ""
        return r.returncode, r.stdout + r.stderr

    def copy(self, local, remote):
        # through ssh's stdin: the unit's dropbear has no sftp-server for scp
        with open(local, "rb") as f:
            r = subprocess.run(self.SSH + ["root@" + self.host, "cat > %s" % shlex.quote(remote)],
                               stdin=f, capture_output=True, timeout=900)
        return r.returncode == 0, r.stderr.decode(errors="replace").strip()

    def now(self):
        return time.monotonic()

    def sleep(self, s):
        time.sleep(s)

    def step(self, name, t0):
        dt = self.now() - t0
        self.times.append((name, dt))
        self.say("%s: %.0f s" % (name, dt))

    def boot_id(self):
        rc, o = self.sh("cat /proc/sys/kernel/random/boot_id", timeout=10)
        return o.strip() if rc == 0 and re.match(r"^[0-9a-f-]{36}$", o.strip()) else None

    def update(self, pkg):
        """the steps 2..8 of one unit"""
        t = self.now()
        rc, o = self.sh(PROBE)
        if rc == 255:
            raise Fail("not reachable over the network (ssh root@%s)" % self.host)
        p = parse_probe(o)
        why = refusal(p, pkg)
        if why:
            raise Fail("refused: " + why)
        before_id, old_slot = p["boot_id"], p["ab.running"]
        new_slot = "b" if old_slot == "a" else "a"
        now = {k[4:]: v for k, v in p.items() if k.startswith("rel_")}
        older = build_number(pkg["ini"].get("BUILD")) is not None and build_number(now.get("BUILD")) is not None \
            and build_number(pkg["ini"]["BUILD"]) < build_number(now["BUILD"])
        self.say("runs slot %s, %s; installs %s%s" % (old_slot, release_label(now), pkg["label"],
                                                    " (older than the one running: going back)" if older else ""))
        rc, o = self.sh(KEEP_SUMS)
        if rc != 0:
            raise Fail("cannot read the unit's own files (/etc/system-keep): " + o.strip()[-300:])
        keep_before = parse_keep(o)
        self.step("check", t)

        t = self.now()
        dst = "%s/%s" % (UPDATES, pkg["name"])
        rc, o = self.sh("mkdir -p %s && md5sum %s 2>/dev/null" % (UPDATES, shlex.quote(dst)))
        if not o.startswith(pkg["md5"]):
            ok, err = self.copy(pkg["path"], dst + ".part")
            if not ok:
                self.sh("rm -f %s" % shlex.quote(dst + ".part"))
                raise Fail("copy failed: " + err)
            rc, o = self.sh("md5sum %s" % shlex.quote(dst + ".part"), timeout=120)
            if not o.startswith(pkg["md5"]):
                self.sh("rm -f %s" % shlex.quote(dst + ".part"))
                raise Fail("the copy on the unit is damaged (md5 %s, the package %s)" % (o[:32], pkg["md5"]))
            rc, o = self.sh("mv -f %s %s && sync" % (shlex.quote(dst + ".part"), shlex.quote(dst)))
            if rc != 0:
                raise Fail("cannot rename the copy: " + o.strip())
            self.sh("grep -qx %s %s 2>/dev/null || echo %s >> %s" % (
                shlex.quote(pkg["name"]), RECORD, shlex.quote(pkg["name"]), RECORD))
        else:
            self.say("the package is there already")
        self.step("copy", t)

        t = self.now()
        rc, o = self.sh("system-update %s 2>&1" % shlex.quote(dst), timeout=600)
        steps, done, errs = parse_install(o)
        if rc != 0 or not done:
            raise Fail("system-update failed (steps %s): %s" % (",".join(steps) or "none",
                                                               " | ".join(errs) or o.strip()[-300:]))
        if done != pkg["ini"]["VERSION"]:
            raise Fail("system-update installed \"%s\", the package is \"%s\"" % (done, pkg["ini"]["VERSION"]))
        rc, o = self.sh("ab-state")
        ab = kv(o)
        if ab.get("ab_try") != new_slot:
            raise Fail("after the install ab_try=%s, not slot %s" % (ab.get("ab_try"), new_slot))
        self.step("install", t)

        # the copy and the install took most of a minute: a game started on
        # the unit meanwhile must not be cut by the restart
        rc, o = self.sh(PROBE)
        why = in_use(parse_probe(o)) if rc == 0 else None
        if why:
            raise Fail("installed in slot %s, NOT restarted: %s (started during the install). The new system "
                       "starts at the unit's next restart; nothing else was checked" % (new_slot, why))

        t = self.now()
        self.sh("(sleep 1; /sbin/reboot) > /dev/null 2>&1 < /dev/null &", timeout=15)
        down = False
        while self.now() - t < DOWN_S:
            b = self.boot_id()
            if b is None or b != before_id:
                down = True
                break
            self.sleep(POLL_S)
        if not down:
            raise Fail("it did not restart after /sbin/reboot (%d s): the new system is installed in slot %s "
                       "and starts with the next start; nothing else was done" % (DOWN_S, new_slot), EXIT_LOST)
        new_id = None
        while self.now() - t < BACK_S:
            b = self.boot_id()
            if b and b != before_id:
                new_id = b
                break
            self.sleep(POLL_S)
        if not new_id:
            raise Fail("no answer for %d s after the reboot: nothing more was done. Check by hand: is the "
                       "screen lit, the blue LED; ssh root@%s 'ab-state; cat /etc/sdk-release'. If it does not "
                       "start, U-Boot returns to slot %s after 3 starts" % (BACK_S, self.host, old_slot), EXIT_LOST)
        self.step("reboot", t)

        t = self.now()
        ab = {}
        while self.now() - t < COMMIT_S:
            rc, o = self.sh("ab-state", timeout=15)
            ab = kv(o)
            if ab.get("running") and ab.get("running") != new_slot:
                raise Fail("it started slot %s, not the new %s (U-Boot went back: the new system did not start; "
                           "ab_failed=%s)" % (ab.get("running"), new_slot, ab.get("ab_failed")))
            if ab.get("running") == new_slot and ab.get("ab_slot") == new_slot and ab.get("ab_try") == "none":
                break
            self.sleep(POLL_S)
        else:
            raise Fail("slot %s not committed in %d s (ab-state: %s): is bare_app running?" % (
                new_slot, COMMIT_S, " ".join("%s=%s" % i for i in ab.items())))
        self.step("commit", t)

        t = self.now()
        bad = []
        rc, o = self.sh("cat /etc/sdk-release")
        rel = kv(o)
        for k in ("FIRMWARE", "BUILT", "SDK", "BARE_APP", "BUILD"):
            if rel.get(k) != pkg["release"].get(k):
                bad.append("sdk-release %s=%s, the package %s" % (k, rel.get(k), pkg["release"].get(k)))
        names = sorted(pkg["sums"])
        rc, o = self.sh(": sums\nmd5sum " + " ".join("/" + n for n in names))
        got = parse_sums(o)
        for n in names:
            if got.get(n) != pkg["sums"][n]:
                bad.append("/%s differs from the package's" % n)
        rc, o = self.sh(KEEP_SUMS)
        keep_after = parse_keep(o) if rc == 0 else {}
        for f in sorted(set(keep_before) | set(keep_after)):
            if keep_before.get(f) != keep_after.get(f):
                bad.append("own file %s: %s before, %s after" % (f, keep_before.get(f, "none"),
                                                                 keep_after.get(f, "none")))
        if bad:
            raise Fail("verify: " + "; ".join(bad))
        self.step("verify", t)

        t = self.now()
        rc, o = self.sh(": clean\ncat %s 2>/dev/null; echo ----; ls -1 %s" % (RECORD, UPDATES))
        rec, _, ls = o.partition("----\n")
        remove, record = clean_plan(rec.split(), ls.split(), pkg["name"])
        if remove:
            self.sh("cd %s && rm -f %s" % (UPDATES, " ".join(shlex.quote(n) for n in remove)))
            self.say("removed its older packages: " + " ".join(remove))
        self.sh("printf '%%s\\n' %s > %s" % (" ".join(shlex.quote(n) for n in record), RECORD))
        self.step("clean", t)
        return "%s, slot %s" % (release_label(rel), new_slot)


def run_units(units, pkg, out):
    results = {}

    def one(u):
        t = u.now()
        try:
            results[u.name] = (EXIT_OK, "OK %s (%.0f s)" % (u.update(pkg), u.now() - t))
        except Fail as e:
            results[u.name] = (e.code, "FAIL: %s" % e)
        except Exception as e:	# a fault of this tool: the unit's line says it
            results[u.name] = (EXIT_FAIL, "FAIL: %s: %s" % (type(e).__name__, e))
        u.say(results[u.name][1])

    threads = [threading.Thread(target=one, args=(u,)) for u in units]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("fw")
    ap.add_argument("hosts", nargs="+")
    ap.add_argument("--dirty", action="store_true", help="build with changes not committed")
    ap.add_argument("--upd", help="install this package, no build")
    a = ap.parse_args(argv)
    lock = threading.Lock()

    def out(msg):
        with lock:
            print(msg, flush=True)

    t0 = time.monotonic()
    try:
        if a.upd:
            upd = a.upd
        else:
            out("build %s (log ~/.cache/unit-update-build.log)" % a.fw)
            upd = build(a.fw, a.dirty, out)
            out("build: %.0f s" % (time.monotonic() - t0))
        pkg = package_info(upd)
    except Fail as e:
        out("unit-update: %s" % e)
        return e.code
    if pkg["ini"]["FIRMWARE"] != a.fw:
        out("unit-update: %s is for %s, not %s" % (upd, pkg["ini"]["FIRMWARE"], a.fw))
        return EXIT_BUILD
    out("package %s (%d MiB, %s)" % (pkg["name"], pkg["size"] >> 20, pkg["label"]))
    units = [Unit(h, out) for h in a.hosts]
    res = run_units(units, pkg, out)
    out("---- %.0f s" % (time.monotonic() - t0))
    for u in units:
        code, line = res[u.name]
        steps = " ".join("%s %.0f" % s for s in u.times)
        out("%s (%s): %s%s" % (u.name, u.host, line, "  [" + steps + "]" if steps else ""))
    codes = [c for c, _ in res.values()]
    return max(codes) if codes else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
