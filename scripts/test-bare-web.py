#!/usr/bin/env python3
"""
Tests of bare-web (board/common/buildroot/rootfs-overlay/usr/lib/bare-web/
bare_web.py, the device in a browser) on the PC: the server runs in this process on a
free port of 127.0.0.1, every directory of it a fresh one under a temporary
directory (BARE_WEB_GAMES, BARE_WEB_DATA... and GAME_INSTALL_* for the real
scripts/game-install it runs), the device's programs (bare-report,
system-update, ab-state, usb-disk, unit, reboot) small scripts of the test.
No game of lab/ or of the PC, no link to one: the games are made here.

  python3 scripts/test-bare-web.py [-v] [Test.test_name]
"""
import fcntl
import http.client
import importlib.machinery
import importlib.util
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.parse
import zipfile

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(SDK, "board", "common", "buildroot", "rootfs-overlay")
BARE_WEB = os.path.join(OVERLAY, "usr", "lib", "bare-web", "bare_web.py")
STATIC = os.path.join(OVERLAY, "usr", "share", "bare-web")
GAME_INSTALL = os.path.join(SDK, "scripts", "game-install")
# bare_app's sources (errors.ini, ports/wine/wine.ini, src/games/ini_layer.c, its
# build-host-ut): the SDK's submodule, or a copy of them (TEST_BARE_APP_DIR: a
# worktree of the SDK without the submodule checked out)
BARE_APP_SRC = os.environ.get("TEST_BARE_APP_DIR") or os.path.join(SDK, "apps", "bare_app")
BARE_BACKUP = os.path.join(OVERLAY, "usr", "sbin", "bare-backup")

TOP = tempfile.mkdtemp(prefix="bare-web-test-")
GAMES = os.path.join(TOP, "games")
DATA = os.path.join(TOP, "data")
LOGS = os.path.join(DATA, "logs")
BIN = os.path.join(TOP, "bin")
STATE = os.path.join(TOP, "state")	# what the fake programs read and write

FAKES = {
    # bare-report [GAME]: a report on the card, its path
    "bare-report": r"""#!/bin/sh
[ -n "$FAIL_REPORT" ] && { echo "bare-report: cannot" >&2; exit 1; }
mkdir -p "$BARE_WEB_GAMES/reports"
out="$BARE_WEB_GAMES/reports/2026-11-25_12-00-00${1:+-$1}.txt"
echo "a report of ${1:-nothing}" > "$out"
echo "$out"
""",
    "ab-state": r"""#!/bin/sh
S=$STATE/ab
case $1 in
"") echo running=a; cat "$S" 2>/dev/null || printf 'ab_slot=a\nab_try=none\nab_left=0\nab_failed=none\n' ;;
version) [ "$2" = a ] && echo "2026-11-25 aaaaaaa"; [ "$2" = b ] && [ -e "$STATE/has-b" ] && echo "2026-11-24 bbbbbbb"; exit 0 ;;
release) [ "$2" = a ] && printf 'FIRMWARE=ogu\nBUILT=2026-11-25\nSDK=aaaaaaa\nBARE_APP=x\nBUILD=476\n'
	[ "$2" = b ] && [ -e "$STATE/has-b" ] && printf 'FIRMWARE=ogu\nBUILT=2026-11-24\nSDK=bbbbbbb\nBARE_APP=y\n'; exit 0 ;;
try) printf 'ab_slot=a\nab_try=%s\nab_left=3\nab_failed=none\n' "$2" > "$S"; echo "try $2" >> "$STATE/calls" ;;
running) echo a ;;
*) exit 1 ;;
esac
""",
    # system-update [--info] FILE: as the device's says it, nothing written
    "system-update": r"""#!/bin/sh
if [ "$1" = --info ]; then
	tar -xOf "$2" update.ini 2>/dev/null || { echo "system-update: $2: not an update (no update.ini)" >&2; exit 1; }
	exit 0
fi
echo "run $1" >> "$STATE/calls"
echo "step 1/6 check"
while [ -e "$STATE/hold-update" ]; do sleep 0.05; done
[ -e "$STATE/fail-update" ] && { echo "system-update: $1: SYSTEM is damaged" >&2; exit 1; }
for s in verify format unpack; do echo "step $s"; done | sed 's/step \(.*\)/step 2\/6 \1/'
echo "progress 50"
echo "progress 100"
echo "step 6/6 boot"
echo "done 2026-11-25 test123-dirty"
""",
    "usb-disk": "#!/bin/sh\n[ -e \"$STATE/usb-disk\" ] && exit 0\nexit 1\n",
    "unit": "#!/bin/sh\ncase $1 in label) echo ogu-test ;; net) echo 192.168.7 ;; esac\n",
    "reboot": "#!/bin/sh\necho reboot >> \"$STATE/calls\"\n",
    # card-rw begin|end PID: each call written down (who, by its pid); a begin
    # fails with $STATE/no-card-rw
    "card-rw": r"""#!/bin/sh
[ "$1" = begin ] && [ -e "$STATE/no-card-rw" ] && { echo "card-rw: cannot" >&2; exit 1; }
echo "$1 $2 $(cat /proc/$2/comm 2>/dev/null)" >> "$STATE/card-rw.log"
""",
    # ip -o -4 addr show: the device's addresses (usb0, wlan0, lo)
    "ip": r"""#!/bin/sh
echo "1: lo    inet 127.0.0.1/8 scope host lo"
echo "3: usb0    inet 192.168.7.2/24 brd 192.168.7.255 scope global usb0"
echo "4: wlan0    inet 10.1.2.3/24 brd 10.1.2.255 scope global wlan0"
""",
}

ENV = {
    "BARE_WEB_GAMES": GAMES, "BARE_WEB_DATA": DATA, "BARE_WEB_LOGS": LOGS, "BARE_WEB_STATIC": STATIC,
    "BARE_WEB_LOG": os.path.join(TOP, "bare-web.log"), "BARE_WEB_POWER": os.path.join(TOP, "power"),
    "BARE_WEB_RELEASE": os.path.join(TOP, "sdk-release"), "BARE_WEB_GAME_INSTALL": GAME_INSTALL,
    "BARE_WEB_BARE_REPORT": os.path.join(BIN, "bare-report"),
    "BARE_WEB_SYSTEM_UPDATE": os.path.join(BIN, "system-update"),
    "BARE_WEB_AB_STATE": os.path.join(BIN, "ab-state"), "BARE_WEB_USB_DISK": os.path.join(BIN, "usb-disk"),
    "BARE_WEB_UNIT": os.path.join(BIN, "unit"), "BARE_WEB_REBOOT": os.path.join(BIN, "reboot"),
    "BARE_WEB_UPDATE_LOCK": os.path.join(STATE, "system-update.lock"), "BARE_WEB_NET": "192.168.7",
    "BARE_WEB_CARD_RW": os.path.join(BIN, "card-rw"), "BARE_WEB_IP": os.path.join(BIN, "ip"),
    "BARE_WEB_ERRORS": os.path.join(BARE_APP_SRC, "data", "errors.ini"),
    "GAME_INSTALL_GAMES": GAMES, "GAME_INSTALL_DATA": DATA, "GAME_INSTALL_RECIPES": os.path.join(TOP, "recipes"),
    "GAME_INSTALL_REDIST": os.path.join(TOP, "system-redist"), "GAME_INSTALL_LOCK": os.path.join(STATE, "gi.lock"),
    "GAME_INSTALL_CARD_RW": os.path.join(BIN, "card-rw"), "GAME_INSTALL_GUIDE": os.path.join(TOP, "guide.html"),
    "STATE": STATE,
    # bare-backup (the real one) in the same places
    "BARE_WEB_BARE_BACKUP": BARE_BACKUP, "BARE_BACKUP_DATA": DATA, "BARE_BACKUP_GAMES": GAMES,
    "BARE_BACKUP_RUN": os.path.join(TOP, "run"), "BARE_BACKUP_CONF": os.path.join(TOP, "bare_app.conf"),
    "BARE_BACKUP_CTL": os.path.join(TOP, "no-ctl"), "BARE_BACKUP_RELEASE": os.path.join(TOP, "sdk-release"),
    "BARE_BACKUP_UNIT": os.path.join(BIN, "unit"), "BARE_BACKUP_USB_DISK": os.path.join(BIN, "usb-disk"),
    "BARE_BACKUP_CARD_RW": os.path.join(BIN, "card-rw"),
    # bare_app's places for the workshop and the check of a game (stages 4, 5)
    "BARE_WEB_RUN": os.path.join(TOP, "run"), "BARE_WEB_CONF": os.path.join(TOP, "bare_app.conf"),
    "BARE_WEB_CTL": os.path.join(TOP, "ctl"), "BARE_WEB_WINE": os.path.join(BIN, "bare_app_wine"),
    "BARE_WEB_SHOT": os.path.join(TOP, "run", "shot.ppm"), "BARE_WEB_NATIVE_DIRS": GAMES,
    "BARE_WEB_SYS_INPUT": os.path.join(TOP, "sys-input"), "BARE_WEB_DEV_INPUT": os.path.join(TOP, "dev-input"),
    # the locks a game's delete takes (game-install's, the real one's here) and
    # looks at (bare-backup's: RUN/bare-backup.lock in its tests), the mounts
    "BARE_WEB_INSTALL_LOCK": os.path.join(STATE, "gi.lock"),
    "BARE_WEB_BACKUP_LOCK": os.path.join(TOP, "run", "bare-backup.lock"),
    "BARE_WEB_MOUNTS": os.path.join(TOP, "mounts"),
}


def free_port():
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


# bare_app's stream: a stand-in server of this test on that port (StreamTest)
ENV["BARE_WEB_STREAM"] = str(free_port())
# bare_app_wine of the PC's build (a copy) for --actions and --defaults
HOST_WINE = os.path.join(BARE_APP_SRC, "build-host-ut", "bare_app_wine")


def make_world():
    for d in (GAMES, DATA, LOGS, BIN, STATE, os.path.join(GAMES, "install"), os.path.join(GAMES, "redist"),
              os.path.join(GAMES, "updates"), ENV["GAME_INSTALL_REDIST"]):
        os.makedirs(d, exist_ok=True)
    for name, text in FAKES.items():
        p = os.path.join(BIN, name)
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o755)
    with open(ENV["BARE_WEB_RELEASE"], "w") as f:
        f.write("FIRMWARE=ogu\nBUILT=2026-11-25\nSDK=test123\nBARE_APP=test456\n")
    bat = os.path.join(ENV["BARE_WEB_POWER"], "rk818-battery")
    os.makedirs(bat)
    with open(os.path.join(bat, "uevent"), "w") as f:
        f.write("POWER_SUPPLY_TYPE=Battery\nPOWER_SUPPLY_STATUS=Charging\nPOWER_SUPPLY_CAPACITY=77\n"
                "POWER_SUPPLY_VOLTAGE_NOW=4000000\n")
    # the recipes as post-build.sh copies them (a copy: no link into the SDK)
    r = ENV["GAME_INSTALL_RECIPES"]
    shutil.copytree(os.path.join(SDK, "games"), os.path.join(r, "games"),
                    ignore=shutil.ignore_patterns("__pycache__"), symlinks=False)
    os.makedirs(os.path.join(r, "scripts"))
    for f in ("gamerecipe.py", "game_pictures.py"):
        shutil.copy(os.path.join(SDK, "scripts", f), os.path.join(r, "scripts", f))
    os.makedirs(os.path.join(r, "apps", "bare_app", "ports", "wine"))
    shutil.copy(os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini"),
                os.path.join(r, "apps", "bare_app", "ports", "wine", "wine.ini"))
    # installed games and their logs
    os.makedirs(os.path.join(GAMES, "coldfear"))
    with open(os.path.join(GAMES, "coldfear", "wine.ini"), "w") as f:
        f.write("; a test\nname = Cold Fear\nexe = ColdFear_retail.exe\n")
    with open(os.path.join(GAMES, "coldfear", "big.dat"), "wb") as f:
        f.write(b"x" * 300000)
    for n in (1, 2):
        os.makedirs(os.path.join(LOGS, "coldfear"), exist_ok=True)
        with open(os.path.join(LOGS, "coldfear", "%d.log" % n), "w") as f:
            f.write("bare_app: a launch of a game\nlaunch %d\n" % n)
    if os.path.isfile(HOST_WINE):
        shutil.copy(HOST_WINE, ENV["BARE_WEB_WINE"])
    os.makedirs(os.path.join(LOGS, "homm3"))
    with open(os.path.join(LOGS, "homm3", "1.log"), "w") as f:
        f.write("homm3 log\n")
    os.makedirs(os.path.join(TOP, "run"), exist_ok=True)
    with open(ENV["BARE_WEB_MOUNTS"], "w") as f:
        f.write("/dev/root / ext4 ro 0 0\nproc /proc proc rw 0 0\n")


os.environ.update(ENV)
make_world()
sys.dont_write_bytecode = True	# no __pycache__ in the SDK's overlay
loader = importlib.machinery.SourceFileLoader("bare_web", BARE_WEB)
spec = importlib.util.spec_from_loader("bare_web", loader)
bw = importlib.util.module_from_spec(spec)
loader.exec_module(bw)
bw.setup_log()
SERVER = bw.make_server("127.0.0.1", 0)
PORT = SERVER.server_address[1]
threading.Thread(target=SERVER.serve_forever, daemon=True).start()


def req(method, path, body=None, headers=None, timeout=30, page=True):
    """a request as the page sends it (page: with X-Requested-With)"""
    h = dict(headers or {})
    # a change of a recipe's layer names the version it was read with, as the
    # page does (the one of now; a test of the version gives its own)
    m = re.match(r"^/api/recipe/([^/]+)/(layer|text)$", path)
    if m and method in ("PUT", "DELETE") and "X-Layer-Version" not in h:
        cv = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
        cv.request("GET", "/api/recipe/" + m.group(1))
        rv = cv.getresponse()
        try:
            v = json.loads(rv.read()).get("layer_version")
        except ValueError:
            v = None
        cv.close()
        if v:
            h["X-Layer-Version"] = v
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    if page:
        h.setdefault("X-Requested-With", "bare-web")
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, r.getheaders(), data


def jreq(method, path, body=None):
    s, h, d = req(method, path, body)
    return s, json.loads(d)


def events(job, timeout=60):
    """the job's events up to its done or fail"""
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout)
    c.request("GET", "/api/job/%d/events" % job)
    r = c.getresponse()
    assert r.status == 200, r.status
    assert r.getheader("Content-Type").startswith("text/event-stream")
    out = []
    for raw in r:
        line = raw.decode().rstrip("\n")
        if line.startswith("data: "):
            out.append(json.loads(line[6:]))
            if out[-1]["type"] in ("done", "fail"):
                break
    c.close()
    return out


# a raw request's Host and its X-Requested-With, as the page's
HOSTB = b"Host: 127.0.0.1:%d\r\nX-Requested-With: bare-web\r\n" % PORT


def card_rw_calls():
    """[(begin|end, pid, comm)] of card-rw"""
    try:
        with open(os.path.join(STATE, "card-rw.log")) as f:
            return [tuple((line.split() + ["", ""])[:3]) for line in f]
    except OSError:
        return []


def card_rw_balanced(test, since=0):
    """every begin of card-rw since then had its end, by the same process"""
    depth = {}
    for cmd, pid, _ in card_rw_calls()[since:]:
        depth[pid] = depth.get(pid, 0) + (1 if cmd == "begin" else -1)
        test.assertGreaterEqual(depth[pid], 0, card_rw_calls())
    test.assertEqual(set(depth.values()) - {0}, set(), card_rw_calls())


def calls():
    try:
        return open(os.path.join(STATE, "calls")).read().split("\n")
    except OSError:
        return []


def touch(p, data=b""):
    with open(p, "wb") as f:
        f.write(data)


def make_upd(path, firmware="ogu", version="2026-11-25-test", build=None):
    """an update file as mkimage.sh makes it: update.ini first (BUILD= last,
    none: made before build numbers)"""
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as t:
        for name, data in (("update.ini", ("FIRMWARE=%s\nVERSION=%s\nSYSTEM=system.tar.xz\nSHA256=00\n"
                                           "SIZE_MB=1\n%s" % (firmware, version, "BUILD=%s\n" % build if build else "")
                                           ).encode()),
                           ("system.tar.xz", b"not really")):
            i = tarfile.TarInfo(name)
            i.size = len(data)
            t.addfile(i, io.BytesIO(data))


class Test(unittest.TestCase):

    def setUp(self):
        for f in ("usb-disk", "hold-update", "fail-update", "has-b", "calls", "ab"):
            p = os.path.join(STATE, f)
            if os.path.exists(p):
                os.remove(p)
        os.environ.pop("FAIL_REPORT", None)
        # no job left running by a test before
        deadline = time.time() + 10
        while bw.Jobs.running() and time.time() < deadline:
            time.sleep(0.05)

    def test_status(self):
        s, st = jreq("GET", "/api/status")
        self.assertEqual(s, 200)
        self.assertEqual(st["release"]["SDK"], "test123")
        self.assertEqual(st["ab"]["running"], "a")
        self.assertEqual(st["unit"], "ogu-test")
        self.assertTrue(st["card"]["mounted"])
        self.assertFalse(st["card"]["usb_disk"])
        self.assertIn("free_mb", st["card"]["room"])
        self.assertIn("free_mb", st["data"])
        self.assertEqual(st["battery"]["capacity"], 77)
        touch(os.path.join(STATE, "usb-disk"))
        self.assertTrue(jreq("GET", "/api/status")[1]["card"]["usb_disk"])

    def test_status_more(self):
        """the status page's other cards: the game running, the sound (bare_app.conf,
        state.json), the games launched last; nothing made up when not known"""
        run, conf = ENV["BARE_WEB_RUN"], ENV["BARE_WEB_CONF"]
        for p in (os.path.join(run, "state.json"), os.path.join(run, "games.json"), conf):
            if os.path.exists(p):
                os.remove(p)
        st = jreq("GET", "/api/status")[1]
        self.assertEqual((st["running"], st["bare_app"]), (None, False))
        self.assertEqual(st["audio"], {"out": None, "levels": {}, "now": None})
        self.assertEqual([g["id"] for g in st["recent"]][:1], ["homm3"] if os.path.getmtime(
            os.path.join(LOGS, "homm3", "1.log")) > os.path.getmtime(os.path.join(LOGS, "coldfear", "1.log"))
            else ["coldfear"])
        # coldfear launched last: first, its name from its wine.ini
        os.utime(os.path.join(LOGS, "coldfear", "1.log"), (time.time() + 5, time.time() + 5))
        rec = jreq("GET", "/api/status")[1]["recent"]
        self.assertEqual(rec[0], {"id": "coldfear", "name": "Cold Fear", "time": rec[0]["time"], "there": True})
        self.assertEqual(rec[1]["name"], "Heroes of Might and Magic III")
        with open(conf, "w") as f:
            f.write("audio_out=headphones\nvolume=40\nvolume_headphones=25\nvolume_bt=x\n")
        with open(os.path.join(run, "games.json"), "w") as f:
            json.dump({"version": 1, "pid": os.getpid(), "running": {"folder": "coldfear", "pid": 1},
                       "games": [{"folder": "coldfear", "name": "Cold Fear (bare_app)", "kind": "wine"}]}, f)
        with open(os.path.join(run, "state.json"), "w") as f:
            json.dump({"running": "coldfear", "fps": 29.5, "minimized": False,
                       "audio": {"sink": "headphones", "volume": 25}, "time": int(time.time())}, f)
        try:
            st = jreq("GET", "/api/status")[1]
            self.assertEqual(st["running"], {"folder": "coldfear", "name": "Cold Fear (bare_app)", "fps": 29.5,
                                             "minimized": False})
            self.assertEqual(st["audio"], {"out": "headphones", "levels": {"speaker": 40, "headphones": 25},
                                           "now": {"sink": "headphones", "volume": 25}})
            # state.json older than 3 s: no game by it, no sound of now
            old = time.time() - 10
            os.utime(os.path.join(run, "state.json"), (old, old))
            st = jreq("GET", "/api/status")[1]
            self.assertEqual(st["audio"]["now"], None)
            self.assertEqual(st["running"]["fps"], None)	# games.json still says it runs
        finally:
            for p in (os.path.join(run, "state.json"), os.path.join(run, "games.json"), conf):
                os.remove(p)

    def test_status_recent_only_games(self):
        """«Последние игры»: only the site's games (the list of "Игры и журналы");
        a log of a program that is no game (the stress bench's), newer than all,
        is left out before the five are counted, the games' names as listed"""
        made, now = [], time.time()
        try:
            for i in range(6):
                f = "recenttest%d" % i
                d = os.path.join(GAMES, f)
                os.makedirs(d)
                made.append(d)
                with open(os.path.join(d, "wine.ini"), "w") as fh:
                    fh.write("name = Recent Test %d\nexe = game.exe\n" % i)
                os.makedirs(os.path.join(LOGS, f))
                made.append(os.path.join(LOGS, f))
                touch(os.path.join(LOGS, f, "1.log"), b"log\n")
                os.utime(os.path.join(LOGS, f, "1.log"), (now + 100 + i, now + 100 + i))
            for prog in ("benchtest", "bench"):	# programs with logs, no game: the newest of all
                if os.path.exists(os.path.join(LOGS, prog)):
                    continue
                os.makedirs(os.path.join(LOGS, prog))
                made.append(os.path.join(LOGS, prog))
                touch(os.path.join(LOGS, prog, "1.log"), b"bench\n")
                os.utime(os.path.join(LOGS, prog, "1.log"), (now + 200, now + 200))
            rec = jreq("GET", "/api/status")[1]["recent"]
            self.assertEqual([(g["id"], g["name"], g["there"]) for g in rec],
                             [("recenttest%d" % i, "Recent Test %d" % i, True) for i in (5, 4, 3, 2, 1)])
            listed = {g["id"] for g in jreq("GET", "/api/games")[1]["games"]}
            self.assertTrue({g["id"] for g in rec} <= listed)
        finally:
            for d in reversed(made):
                shutil.rmtree(d)

    def test_static(self):
        s, h, d = req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn("Установка игр", d.decode())
        s, h, d = req("GET", "/app.js")
        self.assertEqual(s, 200)
        self.assertIn("text/javascript", dict(h)["Content-Type"])
        self.assertEqual(req("GET", "/../bare-web")[0], 404)
        self.assertEqual(req("GET", "/%2e%2e/x")[0], 404)
        self.assertEqual(dict(h)["Cache-Control"], "no-store")	# the pages: always anew
        self.assertNotIn("ETag", dict(h))

    def test_static_revalidated(self):
        """mpegts.js (273 KB): kept by the browser, asked again by its ETag (the
        file's md5), 304 without a body while it is the same"""
        s, h, d = req("GET", "/mpegts.js")
        h = dict(h)
        self.assertEqual(s, 200)
        self.assertEqual(d, open(os.path.join(STATIC, "mpegts.js"), "rb").read())
        self.assertEqual(h["Cache-Control"], "no-cache")
        self.assertEqual(h["ETag"], '"%s"' % hashlib.md5(d).hexdigest())
        s, h2, d2 = req("GET", "/mpegts.js", headers={"If-None-Match": h["ETag"]})
        self.assertEqual((s, d2), (304, b""))
        self.assertEqual(dict(h2)["ETag"], h["ETag"])
        s, h2, d2 = req("GET", "/mpegts.js", headers={"If-None-Match": '"0123", ' + h["ETag"]})
        self.assertEqual(s, 304)
        # another (an update): the file whole
        s, h2, d2 = req("GET", "/mpegts.js", headers={"If-None-Match": '"0123"'})
        self.assertEqual((s, d2), (200, d))

    def test_upload_whole(self):
        data = os.urandom(3 * 1024 * 1024 + 17)
        s, h, d = req("PUT", "/api/upload/install/setup_tiny.exe", data)
        self.assertEqual(s, 200, d)
        p = os.path.join(GAMES, "install", "setup_tiny.exe")
        self.assertEqual(open(p, "rb").read(), data)
        self.assertFalse(os.path.exists(p + ".part"))
        # again: replaced whole
        s, h, d = req("PUT", "/api/upload/install/setup_tiny.exe", b"second")
        self.assertEqual(s, 200)
        self.assertEqual(open(p, "rb").read(), b"second")
        # a name in Russian, into redist
        s, h, d = req("PUT", "/api/upload/redist/%D0%A8%D1%80%D0%B8%D1%84%D1%82.ttf", b"font")
        self.assertEqual(s, 200, d)
        self.assertTrue(os.path.isfile(os.path.join(GAMES, "redist", "Шрифт.ttf")))
        os.remove(p)
        os.remove(os.path.join(GAMES, "redist", "Шрифт.ttf"))

    def test_upload_bad_names(self):
        before = sorted(os.listdir(TOP)), sorted(os.listdir(GAMES))
        for path in ("/api/upload/install/..", "/api/upload/install/a..b.exe", "/api/upload/install/.hidden",
                     "/api/upload/install/..%2F..%2Fx", "/api/upload/install/a%2Fb", "/api/upload/install/a%5Cb",
                     "/api/upload/etc/passwd", "/api/upload/install/", "/api/upload/install/x%00y"):
            s, h, d = req("PUT", path, b"evil")
            self.assertIn(s, (400, 404), path)
        self.assertEqual(before, (sorted(os.listdir(TOP)), sorted(os.listdir(GAMES))))
        self.assertEqual(sorted(os.listdir(os.path.join(GAMES, "install"))), [])

    def test_upload_short(self):
        """the computer goes away mid-file: no file of that name, no .part"""
        s = socket.create_connection(("127.0.0.1", PORT))
        s.sendall(b"PUT /api/upload/install/setup_cut.exe HTTP/1.1\r\n" + HOSTB + b""
                  b"Content-Length: 5000000\r\n\r\n" + b"y" * 100000)
        s.shutdown(socket.SHUT_WR)
        s.settimeout(10)
        answer = b""
        while True:
            k = s.recv(4096)
            if not k:
                break
            answer += k
        s.close()
        self.assertIn(b" 400 ", answer.split(b"\r\n")[0])
        p = os.path.join(GAMES, "install", "setup_cut.exe")
        self.assertFalse(os.path.exists(p))
        self.assertFalse(os.path.exists(p + ".part"))

    def test_part_not_in_scan(self):
        part = os.path.join(GAMES, "install", "setup_half.exe.part")
        touch(part, b"MZ half")
        touch(os.path.join(GAMES, "install", "setup_half-1.bin.part"), b"half")
        try:
            s, r = jreq("GET", "/api/install/scan")
            self.assertEqual(s, 200)
            self.assertEqual([e for e in r["entries"] if "half" in e["path"]], [])
            files = jreq("GET", "/api/files/install")[1]["files"]
            self.assertTrue(all(f["part"] for f in files if "half" in f["name"]))
            # a part is deleted by the page; an entry is not deleted that way
            self.assertEqual(req("DELETE", "/api/files/install/setup_half.exe.part")[0], 200)
            self.assertFalse(os.path.exists(part))
            touch(os.path.join(GAMES, "install", "keep.exe"))
            self.assertEqual(req("DELETE", "/api/files/install/keep.exe")[0], 400)
            self.assertTrue(os.path.exists(os.path.join(GAMES, "install", "keep.exe")))
        finally:
            for n in ("setup_half-1.bin.part", "keep.exe"):
                p = os.path.join(GAMES, "install", n)
                if os.path.exists(p):
                    os.remove(p)

    def test_upload_same_name(self):
        """one upload of a name at a time: the second would write the same .part"""
        c = socket.create_connection(("127.0.0.1", PORT))
        c.sendall(b"PUT /api/upload/install/setup_two.exe HTTP/1.1\r\n" + HOSTB + b"Content-Length: 10\r\n\r\nab")
        part = os.path.join(GAMES, "install", "setup_two.exe.part")
        deadline = time.time() + 5
        while not os.path.exists(part) and time.time() < deadline:
            time.sleep(0.02)
        s, h, d = req("PUT", "/api/upload/install/setup_two.exe", b"0123456789")
        self.assertEqual(s, 409, d)
        c.sendall(b"cdefghij")
        c.settimeout(10)
        self.assertIn(b" 200 ", c.recv(4096).split(b"\r\n")[0])
        c.close()
        p = os.path.join(GAMES, "install", "setup_two.exe")
        self.assertEqual(open(p, "rb").read(), b"abcdefghij")
        os.remove(p)

    def test_post_body_read(self):
        """a POST's body is read even when its request is refused: the next
        request on the connection is a request"""
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        c.request("POST", "/api/reboot-not", body=b'{"x": 1}', headers={"Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 404)
        c.request("GET", "/api/status")
        r = c.getresponse()
        self.assertEqual(r.status, 200)
        r.read()
        c.close()

    def test_upload_usb_disk(self):
        touch(os.path.join(STATE, "usb-disk"))
        s, h, d = req("PUT", "/api/upload/install/setup_x.exe", b"data")
        self.assertEqual(s, 503)
        self.assertIn("USB-диск", json.loads(d)["error"])
        # refused before the body with Expect: 100-continue
        c = socket.create_connection(("127.0.0.1", PORT))
        c.sendall(b"PUT /api/upload/install/setup_x.exe HTTP/1.1\r\n" + HOSTB + b"Content-Length: 999999999\r\n"
                  b"Expect: 100-continue\r\n\r\n")
        c.settimeout(10)
        first = c.recv(4096).split(b"\r\n")[0]
        c.close()
        self.assertIn(b" 503 ", first)
        self.assertFalse(os.path.exists(os.path.join(GAMES, "install", "setup_x.exe")))
        self.assertFalse(os.path.exists(os.path.join(GAMES, "install", "setup_x.exe.part")))
        s, r = jreq("GET", "/api/install/scan")
        self.assertIn("USB-диск", r["problem"])

    def test_upload_room(self):
        c = socket.create_connection(("127.0.0.1", PORT))
        c.sendall(b"PUT /api/upload/install/huge.exe HTTP/1.1\r\n" + HOSTB + b"Content-Length: %d\r\n"
                  b"Expect: 100-continue\r\n\r\n" % (1 << 60))
        c.settimeout(10)
        first = c.recv(4096).split(b"\r\n")[0]
        c.close()
        self.assertIn(b" 507 ", first)

    def tiny_game(self, name="Tiny Game"):
        d = os.path.join(GAMES, "install", name)
        os.makedirs(d)
        touch(os.path.join(d, "tiny.exe"), b"MZ" + b"\0" * 200)
        touch(os.path.join(d, "setup.exe"), b"MZ" + b"\0" * 20)
        touch(os.path.join(d, "data.pak"), b"p" * 5000)
        return d

    def test_install_unknown(self):
        d = self.tiny_game()
        n = len(card_rw_calls())
        s, r = jreq("GET", "/api/install/scan")
        e = [x for x in r["entries"] if x["path"] == d]
        self.assertEqual(len(e), 1, r)
        self.assertEqual(e[0]["state"], "unknown")
        self.assertEqual(e[0]["exe"][0], "tiny.exe")
        s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Tiny Game"})
        self.assertEqual(s, 200, r)
        ev = events(r["job"])
        self.assertEqual(ev[-1]["type"], "done", ev)
        self.assertEqual(ev[-1]["folder"], "tiny-game")
        self.assertIn("Tiny Game", ev[-1]["text"])
        self.assertTrue(any(x["type"] == "step" and x["name"] == "find" and x["text"] == "поиск игры" for x in ev))
        game = os.path.join(GAMES, "tiny-game")
        self.assertIn("exe = tiny.exe", open(os.path.join(game, "wine.ini")).read())
        self.assertEqual(open(os.path.join(game, "data.pak"), "rb").read(), b"p" * 5000)
        self.assertFalse(os.path.exists(d))	# moved: the same "card"
        # game-install wrote through card-rw: its begin, its end
        gi = [c[0] for c in card_rw_calls()[n:] if c[2] in ("game-install", "python3")]
        self.assertEqual(gi, ["begin", "end"], card_rw_calls()[n:])
        # the job is the last one
        j = jreq("GET", "/api/job")[1]["job"]
        self.assertTrue(j["ended"])
        # it is a game now
        g = [x for x in jreq("GET", "/api/games")[1]["games"] if x["id"] == "tiny-game"]
        self.assertEqual(g[0]["name"], "Tiny Game")
        # once more: a game without a recipe gets a folder of its own
        d = self.tiny_game()
        s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Tiny Game"})
        ev = events(r["job"])
        self.assertEqual((ev[-1]["type"], ev[-1]["folder"]), ("done", "tiny-game-2"))
        shutil.rmtree(game)
        shutil.rmtree(game + "-2")

    def test_install_unknown_gog_registry(self):
        """a game without a recipe: the registry values of its goggame-*.script into its wine.ini"""
        d = self.tiny_game("Reg Game")
        def act(root, sub, name=None, data=None, typ="string", langs=("*",), action="setRegistry", **more):
            a = {"root": root, "subkey": sub, **more}
            if name is not None:
                a.update(valueName=name, valueData=data, valueType=typ)
            return {"install": {"action": action, "arguments": a}, "languages": list(langs), "name": "r"}
        script = {"productId": "77", "actions": [
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", deleteSubkeys=True),	# a key deleted: nothing
            act("HKEY_CURRENT_USER", "SOFTWARE\\Pub\\Game", "Install Path", "{app}\\"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Product_Path", "{app}"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Lang", "25", langs=("ru-RU", "uk-UA")),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Lang", "9", langs=("en-US",)),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Lang", "1", langs=("*",)),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Lang", "7", langs=("de-DE",)),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Release", "Retail EMEA"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game\\1.0", "Only English", "yes", langs=("en-US",)),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", "Count", "1", typ="dword"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", "Docs", "{userdocs}\\Game"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", "a=b", "x"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", "", "default"),
            act("HKEY_LOCAL_MACHINE", "SOFTWARE\\Pub\\Game", "Comment", "a ;b"),
            {"install": {"action": "supportData", "arguments": {"source": "{supportDir}\\x", "target": "{app}"}},
             "languages": ["*"], "name": "copy"},
        ]}
        touch(os.path.join(d, "goggame-77.script"), json.dumps(script).encode("utf-8-sig"))
        try:
            s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Reg Game"})
            self.assertEqual(s, 200, r)
            ev = events(r["job"])
            self.assertEqual((ev[-1]["type"], ev[-1]["folder"]), ("done", "reg-game"), ev)
            ini = open(os.path.join(GAMES, "reg-game", "wine.ini"), encoding="utf-8").read()
            self.assertEqual([l for l in ini.splitlines() if l.startswith("reg")], [
                "reg = HKCU\\SOFTWARE\\Pub\\Game\\Install Path=D:\\reg-game\\",
                "reg = HKLM\\SOFTWARE\\Pub\\Game\\1.0\\Product_Path=D:\\reg-game",
                "reg = HKLM\\SOFTWARE\\Pub\\Game\\1.0\\Lang=25",
                "reg = HKLM\\SOFTWARE\\Pub\\Game\\1.0\\Release=Retail EMEA",
                "reg = HKLM\\SOFTWARE\\Pub\\Game\\1.0\\Only English=yes"])
            # as bare_app reads it (the server's reader: ini.c's rules)
            regs = bw.ini_sections(bw.ini_parse(ini))[""]["reg"]
            self.assertEqual(regs[0], "HKCU\\SOFTWARE\\Pub\\Game\\Install Path=D:\\reg-game\\")
        finally:
            shutil.rmtree(os.path.join(GAMES, "reg-game"), True)
        # more than bare_app_wine takes (16): the first 16
        d = self.tiny_game("Reg Many")
        many = {"actions": [act("HKEY_CURRENT_USER", "SOFTWARE\\M", "v%02d" % i, str(i)) for i in range(20)]}
        touch(os.path.join(d, "goggame-78.script"), json.dumps(many).encode())
        try:
            s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Reg Many"})
            ev = events(r["job"])
            self.assertEqual(ev[-1]["type"], "done", ev)
            ini = open(os.path.join(GAMES, "reg-many", "wine.ini"), encoding="utf-8").read()
            regs = [l for l in ini.splitlines() if l.startswith("reg")]
            self.assertEqual(len(regs), 16)
            self.assertEqual(regs[-1], "reg = HKCU\\SOFTWARE\\M\\v15=15")
        finally:
            shutil.rmtree(os.path.join(GAMES, "reg-many"), True)

    def test_fail_words(self):
        """game-install's fail codes in the words of the device's screen"""
        job = bw.Job("install", "x")
        bw.install_line(job, "fail exists /games/coldfear".split(" ", 2))
        self.assertEqual(job.events[-1]["text"], "Не удалось установить игру: на карте уже есть папка "
                         "/games/coldfear (другая игра или старая копия этой).")
        for line, words in (("fail room 1700", "игре нужно 1700 МБ"), ("fail card ", "не удаётся записать"),
                            ("fail busy ", "уже идёт установка"), ("fail strange it broke", "it broke")):
            job = bw.Job("install", "x")
            bw.install_line(job, line.split(" ", 2))
            self.assertIn(words, job.events[-1]["text"], line)

    def test_install_gone_and_outside(self):
        s, r = jreq("POST", "/api/install/run", {"path": os.path.join(GAMES, "install", "nothing")})
        self.assertEqual(s, 404)
        s, r = jreq("POST", "/api/install/run", {"path": os.path.join(GAMES, "coldfear")})
        self.assertEqual(s, 404)
        s, r = jreq("POST", "/api/install/remove", {"path": os.path.join(GAMES, "install", "..", "coldfear")})
        self.assertEqual(s, 404)
        self.assertTrue(r["error"].startswith("Не удалось удалить: "), r)
        self.assertTrue(os.path.isdir(os.path.join(GAMES, "coldfear")))
        d = self.tiny_game("Bad Exe")
        s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "../../x.exe"})
        self.assertEqual(s, 400)
        shutil.rmtree(d)

    def test_busy(self):
        """game-install's lock held (the device's install screen): busy"""
        d = self.tiny_game("Locked")
        with open(ENV["GAME_INSTALL_LOCK"], "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            s, r = jreq("POST", "/api/install/remove", {"path": d})
            self.assertEqual(s, 409, r)
            self.assertEqual(r["code"], "busy")
            self.assertEqual(r["error"], bw.REMOVE_FAILED % bw.INSTALL_FAIL["busy"])
            self.assertTrue(os.path.isdir(d))
            s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Locked"})
            ev = events(r["job"])
            self.assertEqual((ev[-1]["type"], ev[-1]["code"]), ("fail", "busy"))
            self.assertEqual(ev[-1]["text"], bw.INSTALL_FAILED % bw.INSTALL_FAIL["busy"])
            self.assertFalse(os.path.exists(os.path.join(GAMES, "locked")))
        # free again: removed
        s, r = jreq("POST", "/api/install/remove", {"path": d})
        self.assertEqual(s, 200, r)
        self.assertFalse(os.path.exists(d))

    def test_one_job(self):
        upd = os.path.join(GAMES, "updates", "ogu-hold.upd")
        make_upd(upd)
        touch(os.path.join(STATE, "hold-update"))
        try:
            s, r = jreq("POST", "/api/update/run", {"file": upd})
            self.assertEqual(s, 200)
            job = r["job"]
            d = self.tiny_game("Second")
            s, r = jreq("POST", "/api/install/run", {"path": d, "exe": "tiny.exe", "title": "Second"})
            self.assertEqual((s, r["code"]), (409, "busy"))
            s, r = jreq("POST", "/api/update/run", {"file": upd})
            self.assertEqual(s, 409)
            self.assertEqual(jreq("POST", "/api/reboot")[0], 409)
            # the other slot is not mounted by ab-state while it runs
            st = jreq("GET", "/api/update/state")[1]
            self.assertIsNone(st["versions"]["b"])
            self.assertTrue(st["busy"])
        finally:
            os.remove(os.path.join(STATE, "hold-update"))
        self.assertEqual(events(job)[-1]["type"], "done")
        shutil.rmtree(d)
        os.remove(upd)

    def test_games_and_logs(self):
        deadline = time.time() + 10
        while True:
            g = {x["id"]: x for x in jreq("GET", "/api/games")[1]["games"]}
            if g["coldfear"]["size"] is not None or time.time() > deadline:
                break
            time.sleep(0.1)
        self.assertEqual(g["coldfear"]["name"], "Cold Fear")
        self.assertEqual(g["coldfear"]["size"], 300000 + len("; a test\nname = Cold Fear\nexe = ColdFear_retail.exe\n"))
        self.assertEqual([x["n"] for x in g["coldfear"]["logs"]], [1, 2])
        self.assertIsNotNone(g["coldfear"]["last"])
        self.assertEqual(g["homm3"]["kind"], "built-in")
        self.assertNotIn("halflife", g)
        s, h, d = req("GET", "/api/logs/coldfear/1")
        self.assertEqual(s, 200)
        self.assertEqual(d, b"bare_app: a launch of a game\nlaunch 1\n")
        s, h, d = req("GET", "/api/logs/coldfear/2?download=1")
        self.assertIn("attachment", dict(h)["Content-Disposition"])
        for bad in ("/api/logs/coldfear/4", "/api/logs/coldfear/3", "/api/logs/..%2Fcoldfear/1",
                    "/api/logs/.hidden/1", "/api/logs/coldfear/0"):
            self.assertEqual(req("GET", bad)[0], 404, bad)

    def test_reports(self):
        # made by POST (no GET makes one), then downloaded
        self.assertIn(req("GET", "/api/report?game=coldfear")[0], (404, 405))
        self.assertEqual(jreq("GET", "/api/reports")[1]["reports"], [])
        s, r = jreq("POST", "/api/report", {"game": "coldfear"})
        self.assertEqual(s, 200, r)
        name = "2026-11-25_12-00-00-coldfear.txt"
        self.assertEqual((r["where"], r["name"]), ("card", name))
        s, h, d = req("GET", "/api/reports/card/%s?download=1" % name)
        self.assertEqual(d, b"a report of coldfear\n")
        self.assertIn(name, dict(h)["Content-Disposition"])
        r = jreq("GET", "/api/reports")[1]["reports"]
        self.assertEqual([(x["where"], x["name"]) for x in r], [("card", name)])
        self.assertEqual(req("GET", "/api/reports/card/" + name)[2], b"a report of coldfear\n")
        self.assertEqual(jreq("POST", "/api/report", {"game": "../x"})[0], 400)
        self.assertEqual(req("DELETE", "/api/reports/card/..%2Fcoldfear%2Fwine.ini")[0], 404)
        self.assertEqual(req("DELETE", "/api/reports/card/" + name)[0], 200)
        self.assertEqual(jreq("GET", "/api/reports")[1]["reports"], [])
        os.environ["FAIL_REPORT"] = "1"
        s, r = jreq("POST", "/api/report", {})
        self.assertEqual(s, 500)
        self.assertIn("cannot", r["error"])
        # one in /data
        os.makedirs(os.path.join(DATA, "reports"), exist_ok=True)
        touch(os.path.join(DATA, "reports", "x.txt"), b"in data")
        self.assertEqual(jreq("GET", "/api/reports")[1]["reports"][0]["where"], "data")
        self.assertEqual(req("DELETE", "/api/reports/data/x.txt")[0], 200)

    def test_update_builds(self):
        """the files by build number, newest first (1000 above 478: numbers,
        not text), older than the running build (476) said, those without
        one (or with no number in BUILD=) last by version; the job's done
        says the file's build"""
        d = os.path.join(GAMES, "updates")
        files = {"n478.upd": ("2026-11-30 ffeeddc", "478"), "n1000.upd": ("2026-12-30 1111111", "1000"),
                 "n475d.upd": ("2026-11-29 0a0b0c0-dirty", "475-dirty"), "n470.upd": ("2026-11-28 0000001", "470"),
                 "old1.upd": ("2026-11-29 ec7dc7d", None), "old2.upd": ("2026-11-23 c4946f8-dirty", None),
                 "bad.upd": ("2026-11-31 zzzzzzz", "12x"), "n476.upd": ("2026-11-25 aaaaaaa", "476")}
        for n, (v, b) in files.items():
            make_upd(os.path.join(d, n), version=v, build=b)
        with open(ENV["BARE_WEB_RELEASE"]) as f:
            rel0 = f.read()
        try:
            with open(ENV["BARE_WEB_RELEASE"], "w") as f:
                f.write(rel0 + "BUILD=476\n")
            got = jreq("GET", "/api/update/files")[1]["files"]
            self.assertEqual([f["name"] for f in got],
                             ["n1000.upd", "n478.upd", "n476.upd", "n475d.upd", "n470.upd", "bad.upd", "old1.upd",
                              "old2.upd"])
            by = {f["name"]: f for f in got}
            self.assertEqual([n for n in by if by[n]["older"]], ["n475d.upd", "n470.upd"])
            self.assertEqual((by["n475d.upd"]["build"], by["n475d.upd"]["number"]), ("475-dirty", 475))
            self.assertEqual((by["bad.upd"]["build"], by["bad.upd"]["number"]), (None, None))
            self.assertEqual((by["old1.upd"]["build"], by["old1.upd"]["older"]), (None, False))
            # the running system without a build number: nothing is older
            with open(ENV["BARE_WEB_RELEASE"], "w") as f:
                f.write(rel0)
            self.assertFalse(any(f["older"] for f in jreq("GET", "/api/update/files")[1]["files"]))
            ev = events(jreq("POST", "/api/update/run", {"file": os.path.join(d, "n1000.upd")})[1]["job"])
            self.assertEqual((ev[-1]["type"], ev[-1]["build"]), ("done", "1000"))
            self.assertIn("Обновление (сборка 1000, 2026-11-25 test123-dirty) установлено", ev[-1]["text"])
            ev = events(jreq("POST", "/api/update/run", {"file": os.path.join(d, "old1.upd")})[1]["job"])
            self.assertEqual(ev[-1]["build"], None)
            self.assertIn("Обновление (2026-11-25 test123-dirty) установлено", ev[-1]["text"])
        finally:
            with open(ENV["BARE_WEB_RELEASE"], "w") as f:
                f.write(rel0)
            for n in files:
                os.remove(os.path.join(d, n))

    def test_update(self):
        upd = os.path.join(GAMES, "updates", "ogu-2026-11-25-test.upd")
        other = os.path.join(GAMES, "updates", "oga-2026-11-25.upd")
        make_upd(upd)
        make_upd(other, firmware="oga")
        touch(os.path.join(GAMES, "updates", "junk.upd"), b"not a tar")
        f = {x["name"]: x for x in jreq("GET", "/api/update/files")[1]["files"]}
        self.assertTrue(f["ogu-2026-11-25-test.upd"]["fits"])
        self.assertEqual(f["ogu-2026-11-25-test.upd"]["version"], "2026-11-25-test")
        self.assertFalse(f["oga-2026-11-25.upd"]["fits"])
        self.assertFalse(f["junk.upd"]["fits"])
        s, r = jreq("GET", "/api/update/info?file=" + upd)
        self.assertEqual(s, 200)
        self.assertEqual(r["info"]["VERSION"], "2026-11-25-test")
        s, r = jreq("GET", "/api/update/info?file=" + os.path.join(GAMES, "updates", "junk.upd"))
        self.assertEqual(s, 400)
        self.assertEqual(jreq("GET", "/api/update/info?file=" + os.path.join(TOP, "x.upd"))[0], 404)
        s, r = jreq("POST", "/api/update/run", {"file": upd})
        self.assertEqual(s, 200)
        ev = events(r["job"])
        self.assertEqual([e["n"] for e in ev if e["type"] == "step"], [1, 2, 2, 2, 6])
        self.assertEqual(ev[-1]["type"], "done")
        self.assertEqual(ev[-1]["version"], "2026-11-25 test123-dirty")
        self.assertIn("(2026-11-25 test123-dirty) установлено", ev[-1]["text"])
        self.assertIn("run " + upd, calls())
        # a failure: system-update's own words
        touch(os.path.join(STATE, "fail-update"))
        ev = events(jreq("POST", "/api/update/run", {"file": upd})[1]["job"])
        self.assertEqual(ev[-1]["type"], "fail")
        self.assertIn("SYSTEM is damaged", ev[-1]["text"])
        # the state; the switch to the spare one needs one
        st = jreq("GET", "/api/update/state")[1]
        self.assertEqual(st["versions"]["a"], "2026-11-25 aaaaaaa")
        self.assertEqual(st["builds"], {"a": "476", "b": None})
        self.assertEqual(st["versions"]["b"], None)
        self.assertEqual(jreq("POST", "/api/update/switch")[0], 400)
        self.assertNotIn("reboot", calls())
        touch(os.path.join(STATE, "has-b"))
        self.assertEqual(jreq("GET", "/api/update/state")[1]["versions"]["b"], "2026-11-24 bbbbbbb")
        self.assertEqual(jreq("GET", "/api/update/state")[1]["builds"]["b"], None)	# older than build numbers
        s, r = jreq("POST", "/api/update/switch")
        self.assertEqual(s, 200)
        self.assertIn("(2026-11-24 bbbbbbb)", r["text"])
        deadline = time.time() + 5
        while "reboot" not in calls() and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual([c for c in calls() if c], ["run " + upd, "run " + upd, "try b", "reboot"])
        # files deleted: an update, not an entry of install
        self.assertEqual(req("DELETE", "/api/files/updates/junk.upd")[0], 200)
        for p in (upd, other):
            os.remove(p)

    def test_reboot(self):
        self.assertEqual(jreq("POST", "/api/reboot")[0], 200)
        deadline = time.time() + 5
        while "reboot" not in calls() and time.time() < deadline:
            time.sleep(0.1)
        self.assertIn("reboot", calls())

    def test_card_writing(self):
        """each writer of this server a begin of card-rw (this pid) and its end,
        nested ones too, an exception inside too; a begin that fails no end"""
        n = len(card_rw_calls())
        me = str(os.getpid())
        with bw.CardWriting():
            with bw.CardWriting():
                pass
            self.assertEqual([c[:2] for c in card_rw_calls()[n:]], [("begin", me), ("begin", me), ("end", me)])
        with self.assertRaises(ZeroDivisionError):
            with bw.CardWriting():
                1 / 0
        self.assertEqual([c[0] for c in card_rw_calls()[n:]], ["begin", "begin", "end", "end", "begin", "end"])
        touch(os.path.join(STATE, "no-card-rw"))
        try:
            with self.assertRaises(bw.CardError):
                with bw.CardWriting():
                    self.fail("written without the card writable")
            # an upload: refused, nothing written
            s, h, d = req("PUT", "/api/upload/install/setup_rw.exe", b"data")
            self.assertEqual(s, 503, d)
            self.assertFalse(os.path.exists(os.path.join(GAMES, "install", "setup_rw.exe")))
        finally:
            os.remove(os.path.join(STATE, "no-card-rw"))
        self.assertEqual(len(card_rw_calls()), n + 6)
        # uploads (a whole one, one cut short) and deletions through the server: pairs
        k = len(card_rw_calls())
        self.assertEqual(req("PUT", "/api/upload/updates/x.upd", b"data")[0], 200)
        self.assertEqual(req("DELETE", "/api/files/updates/x.upd")[0], 200)
        c = socket.create_connection(("127.0.0.1", PORT))
        c.sendall(b"PUT /api/upload/install/setup_cut2.exe HTTP/1.1\r\n" + HOSTB +
                  b"Content-Length: 5000\r\n\r\nabc")
        c.shutdown(socket.SHUT_WR)
        c.settimeout(10)
        c.recv(4096)
        c.close()
        deadline = time.time() + 5
        while len(card_rw_calls()) < k + 6 and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual([c[0] for c in card_rw_calls()[k:]], ["begin", "end"] * 3)
        card_rw_balanced(self)

    def test_allowed(self):
        class H:
            allowed = bw.Handler.allowed
        for ip, ok in (("192.168.7.1", True), ("127.0.0.1", True), ("::ffff:192.168.7.1", True),
                       ("192.168.70.1", False), ("10.0.0.2", False), ("192.168.8.1", False)):
            h = H()
            h.client_address = (ip, 1)
            self.assertEqual(h.allowed(), ok, ip)

    def test_safe_name(self):
        for n in ("setup_cold_fear_1.0_gog_v3_(86830)-1.bin", "Шрифт.ttf", "a b.exe"):
            self.assertTrue(bw.safe_name(n), n)
        for n in ("", ".", "..", ".x", "a/b", "a\\b", "a..b", "x\ny", "x" * 300):
            self.assertFalse(bw.safe_name(n), n)


class GateTest(unittest.TestCase):
    """who is answered: Host of the device, Origin of the page, no simple
    request of another site's form or image; bodies; names; the hooks"""

    def raw(self, text, body=b""):
        """a request as bytes; its status line and the connection's state"""
        c = socket.create_connection(("127.0.0.1", PORT))
        c.settimeout(10)
        c.sendall(text.encode() + body)
        data = b""
        while b"\r\n\r\n" not in data:
            b = c.recv(65536)
            if not b:
                break
            data += b
        return c, data

    def test_host(self):
        for host, ok in (("127.0.0.1:%d" % PORT, True), ("192.168.7.2:%d" % PORT, True),
                         ("10.1.2.3:%d" % PORT, True),		# wlan0's
                         ("127.0.0.1", False),			# another port (80)
                         ("evil.example:%d" % PORT, False), ("localhost:%d" % PORT, False),
                         ("192.168.7.1:%d" % PORT, False), ("", False)):
            for path in ("/", "/app.js", "/api/status"):
                s, h, d = req("GET", path, headers={"Host": host})
                self.assertEqual(s == 200, ok, (host, path, s))
                if not ok:
                    self.assertEqual(s, 421, (host, path))
        # none at all, two of them
        c, d = self.raw("GET /api/status HTTP/1.1\r\n\r\n")
        c.close()
        self.assertIn(b" 421 ", d.split(b"\r\n")[0])
        c, d = self.raw("GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nHost: evil\r\n\r\n" % PORT)
        c.close()
        self.assertIn(b" 421 ", d.split(b"\r\n")[0])
        # a POST with another Host: nothing done
        k = len(calls())
        s, h, d = req("POST", "/api/reboot", headers={"Host": "evil.example"})
        self.assertEqual(s, 421)
        time.sleep(1.3)
        self.assertNotIn("reboot", calls()[k:])

    def test_origin(self):
        me = "http://127.0.0.1:%d" % PORT
        for origin, ok in ((me, True), ("http://evil.example", False), ("null", False),
                           ("http://127.0.0.1:1", False), ("https://127.0.0.1:%d" % PORT, False),
                           ("http://192.168.7.2:%d" % PORT, False)):	# a device address, not this Host
            s, h, d = req("GET", "/api/status", headers={"Origin": origin}, page=False)
            self.assertEqual(s == 200, ok, (origin, s))
            s, h, d = req("POST", "/api/report", b"", page=False,
                          headers={"Origin": origin, "Content-Type": "text/plain"})
            self.assertEqual(s == 200, ok, (origin, s, d))
            if not ok:
                self.assertEqual(s, 403)

    def test_simple_requests_refused(self):
        """what a form or an image of another site can send: no Origin (an old
        browser, curl), no X-Requested-With, not JSON"""
        k = len(calls())
        for method, path, body, ctype in (
                ("POST", "/api/reboot", b"", "text/plain"),
                ("POST", "/api/update/switch", b"x", "text/plain"),
                ("POST", "/api/install/remove", b'{"path": "x"}', "text/plain"),
                ("POST", "/api/saves/restore", b'{"where": "data", "name": "x"}',
                 "application/x-www-form-urlencoded"),
                ("POST", "/api/report", b"", "multipart/form-data; boundary=x"),
                ("PUT", "/api/upload/updates/evil.upd", b"data", "text/plain"),
                ("DELETE", "/api/files/updates/x.upd", b"", "")):
            h = {"Content-Type": ctype} if ctype else {}
            s, _, d = req(method, path, body, headers=h, page=False)
            self.assertEqual(s, 403, (method, path, d))
        time.sleep(1.3)
        self.assertNotIn("reboot", calls()[k:])
        self.assertFalse(os.path.exists(os.path.join(GAMES, "updates", "evil.upd")))
        # the same with the page's header: answered
        s, h, d = req("POST", "/api/report", b"", headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 200, d)
        # JSON without the header: answered (no other site's form sends JSON)
        s, h, d = req("POST", "/api/report", b"{}", headers={"Content-Type": "application/json"}, page=False)
        self.assertEqual(s, 200, d)
        for r in jreq("GET", "/api/reports")[1]["reports"]:
            req("DELETE", "/api/reports/%s/%s" % (r["where"], r["name"]))
        # GETs change nothing: the old ones that did are gone
        for path in ("/api/report", "/api/report?game=coldfear", "/api/saves/all",
                     "/api/saves/coldfear/backup"):
            self.assertIn(req("GET", path)[0], (404, 405), path)

    def test_json_only_as_json(self):
        # a JSON body that is not sent as application/json is not read
        s, h, d = req("POST", "/api/saves/info", b'{"where": "data", "name": "saves-x.zip"}',
                      headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 400, d)
        s, h, d = req("POST", "/api/pad", b'{"button": "a", "down": true}', headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 400, d)
        # as JSON it is read (no copy of that name: 404)
        s, r = jreq("POST", "/api/saves/info", {"where": "data", "name": "saves-x.zip"})
        self.assertEqual(s, 404, r)

    def test_unread_body_closes(self):
        """a PUT that no handler reads: the answer closes the connection; a
        POST's body is read and dropped: what is in it is no next request"""
        for method, path in (("PUT", "/api/nothing"), ("PUT", "/nothing.html"), ("POST", "/api/nothing"),
                             ("PUT", "/api/upload/elsewhere/x")):
            body = b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n" * 3
            c, d = self.raw("%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Requested-With: bare-web\r\n"
                            "Content-Length: %d\r\n\r\n" % (method, path, PORT, len(body)), body)
            head = d.split(b"\r\n\r\n")[0]
            self.assertRegex(head.split(b"\r\n")[0], rb" (404|405) ", (method, path))
            rest, closed = b"", False
            c.settimeout(1.5)
            try:
                while True:
                    b = c.recv(65536)
                    if not b:
                        closed = True
                        break
                    rest += b
            except socket.timeout:
                pass
            c.close()
            if method == "PUT":
                self.assertTrue(closed, "the connection stays open: %s %s" % (method, path))
            self.assertNotIn(b"HTTP/1.1 ", rest.split(b"\r\n\r\n", 1)[-1], (method, path))
            self.assertNotIn(b"421", rest, (method, path))
        # a body over 64 KB for a POST: refused, closed
        c, d = self.raw("POST /api/report HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Requested-With: bare-web\r\n"
                        "Content-Length: 70000\r\n\r\n" % PORT)
        c.close()
        self.assertIn(b" 413 ", d.split(b"\r\n")[0])

    def test_chunked_refused(self):
        """a body of chunks: 411 (with Content-Length too: 400), Connection:
        close, the connection closed, nothing of the body answered"""
        inner = b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % PORT
        chunk = b"%x\r\n%s\r\n0\r\n\r\n" % (len(inner), inner)
        for method, path, extra, code in (("POST", "/api/report", "", b"411"),
                                          ("PUT", "/api/upload/install/x.bin", "", b"411"),
                                          ("GET", "/api/status", "", b"411"),
                                          ("POST", "/api/report", "Content-Length: %d\r\n" % len(chunk), b"400")):
            with self.subTest(method=method, extra=extra):
                c, d = self.raw("%s %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nX-Requested-With: bare-web\r\n"
                                "Transfer-Encoding: chunked\r\n%s\r\n" % (method, path, PORT, extra), chunk)
                head = d.split(b"\r\n\r\n")[0]
                self.assertIn(b" %s " % code, head.split(b"\r\n")[0])
                self.assertIn(b"\r\nConnection: close", head)
                rest, closed = d.split(b"\r\n\r\n", 1)[1], False
                c.settimeout(1.5)
                try:
                    while True:
                        b = c.recv(65536)
                        if not b:
                            closed = True
                            break
                        rest += b
                except socket.timeout:
                    pass
                c.close()
                self.assertTrue(closed)
                self.assertNotIn(b"HTTP/1.1 ", rest)
        self.assertFalse(os.path.exists(os.path.join(GAMES, "install", "x.bin.part")))

    def test_logs_numbers(self):
        for n in ("0", "4", "01", "1.0", "1 ", "+1", "-1", "1x", "١", "", "12"):
            self.assertEqual(req("GET", "/api/logs/coldfear/" + urllib.parse.quote(n))[0], 404, n)
        self.assertEqual(req("GET", "/api/logs/coldfear/1")[0], 200)

    def test_card_names(self):
        for bad in ('a:b.exe', 'a?.exe', 'a<b', 'a>b', 'a"b', 'a|b', 'a*b', 'a\\b', 'a\x01b', 'a\x7fb',
                    'trail.', 'trail '):
            s, h, d = req("PUT", "/api/upload/install/" + urllib.parse.quote(bad), b"data")
            self.assertEqual(s, 400, bad)
            self.assertIn("не подходит", json.loads(d)["error"], bad)
        self.assertEqual(os.listdir(os.path.join(GAMES, "install")) and
                         [n for n in os.listdir(os.path.join(GAMES, "install")) if n.startswith(("a", "trail"))], [])
        s, h, d = req("PUT", "/api/saves/upload/" + urllib.parse.quote("saves-a:b.zip"), b"x")
        self.assertEqual(s, 400)
        self.assertTrue(bw.card_name_ok("setup_cold_fear_(86830)-1.bin") and bw.card_name_ok("Шрифт #1.ttf"))

    def test_copy_path_no_links(self):
        d = os.path.join(DATA, "backups")
        os.makedirs(d, exist_ok=True)
        outside = os.path.join(TOP, "outside.zip")
        touch(outside, b"secret")
        link = os.path.join(d, "saves-link-2026-01-01_00-00-00.zip")
        os.symlink(outside, link)
        try:
            self.assertEqual(req("GET", "/api/saves/copy/data/" + os.path.basename(link))[0], 404)
            self.assertEqual(req("DELETE", "/api/saves/copy/data/" + os.path.basename(link))[0], 404)
            self.assertTrue(os.path.exists(outside))
        finally:
            os.remove(link)
        # the directory itself a link
        real_dir = os.path.join(TOP, "elsewhere")
        os.makedirs(real_dir)
        touch(os.path.join(real_dir, "saves-x-2026-01-01_00-00-00.zip"), b"x")
        card = os.path.join(GAMES, "backups")
        had = os.path.lexists(card)
        if not had:
            os.symlink(real_dir, card)
            try:
                self.assertEqual(req("GET", "/api/saves/copy/card/saves-x-2026-01-01_00-00-00.zip")[0], 404)
            finally:
                os.remove(card)

    def test_saves_info_not_json(self):
        d = os.path.join(DATA, "backups")
        os.makedirs(d, exist_ok=True)
        name = "saves-odd-2026-01-01_00-00-00.zip"
        touch(os.path.join(d, name), b"x")
        real = bw.run
        bw.run = lambda argv, timeout=60: (0, "not json", "")
        try:
            s, r = jreq("POST", "/api/saves/info", {"where": "data", "name": name})
        finally:
            bw.run = real
            os.remove(os.path.join(d, name))
        self.assertEqual(s, 500)
        self.assertIn("не JSON", r["error"])

    def test_hooks_all_or_none(self):
        """bare-web, game-install: one test place set and not all of them refused
        at the start (never the device's own place for the rest)"""
        code = ("import importlib.machinery, importlib.util, sys\n"
                "l = importlib.machinery.SourceFileLoader('bw', %r)\n"
                "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('bw', l))\n"
                "l.exec_module(m)\nprint('started')\n" % BARE_WEB)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("BARE_WEB_", "GAME_INSTALL_"))}
        for drop in ("BARE_WEB_CARD_RW", "BARE_WEB_GAMES", "BARE_WEB_RUN", "BARE_WEB_IP"):
            env = dict(base, **{k: v for k, v in ENV.items() if k.startswith("BARE_WEB_") and k != drop})
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0, drop)
            self.assertIn("refused", r.stderr, drop)
            self.assertIn(drop, r.stderr)
        env = dict(base, BARE_WEB_LOG=os.path.join(TOP, "x.log"))
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        env = dict(base, **{k: v for k, v in ENV.items() if k.startswith("BARE_WEB_")}, BARE_WEB_TYPO="x")
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertIn("unknown BARE_WEB_TYPO", r.stderr)
        env = dict(base, **{k: v for k, v in ENV.items() if k.startswith("BARE_WEB_")})
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "started", r.stderr)
        # what /usr/sbin/bare-web sets on the device is no test hook
        env = dict(base, BARE_WEB_THP="off", BARE_WEB_LIB="/usr/lib/bare-web")
        r = subprocess.run([sys.executable, "-c", code + "print(m.TEST)\n"], env=env, capture_output=True, text=True)
        self.assertEqual(r.stdout.split(), ["started", "False"], r.stderr)
        # game-install: the lock and card-rw too, never /run's
        gi = {k: v for k, v in ENV.items() if k.startswith("GAME_INSTALL_")}
        for drop in ("GAME_INSTALL_LOCK", "GAME_INSTALL_CARD_RW", "GAME_INSTALL_GAMES"):
            env = dict(base, **{k: v for k, v in gi.items() if k != drop})
            r = subprocess.run([sys.executable, GAME_INSTALL, "scan"], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, drop)
            self.assertIn("refused", r.stderr)
            self.assertIn("fail error", r.stdout)
        env = dict(base, **gi)
        r = subprocess.run([sys.executable, GAME_INSTALL, "scan"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)



FOREIGN = "127.0.0.9"	# a client of another address than the USB computer's (Wi-Fi)
FOREIGN2 = "127.0.0.10"	# another one of the same network


def freq(method, path, body=None, headers=None, cookie=None, page=True, source=FOREIGN):
    """a request from FOREIGN (its own source address: the server sees it as is)"""
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30, source_address=(source, 0))
    h = dict(headers or {})
    if page:
        h.setdefault("X-Requested-With", "bare-web")
    if cookie:
        h["Cookie"] = cookie
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data


class PinTest(unittest.TestCase):
    """an address other than the USB computer's: nothing but the PIN's page and
    POST /api/pin without a session; the session a cookie of the right PIN"""
    PIN = os.path.join(DATA, "bare-web.pin")

    def setUp(self):
        with bw.PIN_LOCK:
            bw.PIN_STATE.clear()
            bw.SESSIONS.clear()
        self.set_pin("123456")

    def tearDown(self):
        if os.path.lexists(self.PIN):
            os.unlink(self.PIN)
        with bw.PIN_LOCK:
            bw.PIN_STATE.clear()

    def set_pin(self, pin):
        if os.path.lexists(self.PIN):
            os.unlink(self.PIN)
        if pin is not None:
            with open(self.PIN, "w") as f:
                f.write(pin + "\n")

    def login(self, pin="123456"):
        s, h, d = freq("POST", "/api/pin", {"pin": pin})
        self.assertEqual(s, 200, d)
        c = h["set-cookie"]
        self.assertIn("HttpOnly", c)
        self.assertIn("SameSite=Strict", c)
        self.assertIn("Max-Age=86400", c)
        self.assertIn("Path=/", c)
        return c.split(";")[0]

    def assert_closed(self, cookie=None):
        """nothing but the PIN's page: no static file, no API"""
        app = open(os.path.join(STATIC, "app.js"), "rb").read()
        for path in ("/", "/index.html", "/app.js", "/app.css", "/x", "/API/status"):
            for m in ("GET", "HEAD"):
                s, h, d = freq(m, path, cookie=cookie)
                self.assertEqual(s, 401, (m, path))
                if m == "GET":
                    self.assertIn("PIN".encode(), d, path)
                    self.assertNotIn(app[:200], d)
                    self.assertTrue(h["content-type"].startswith("text/html"), (path, h, d[:200]))
        for m, path in (("GET", "/api/status"), ("GET", "/api/games"), ("GET", "/api"), ("GET", "/api/job"),
                        ("GET", "/api/job/1/events"), ("GET", "/api/shot.png"), ("GET", "/api/saves"),
                        ("POST", "/api/report"), ("POST", "/api/reboot"), ("DELETE", "/api/files/updates/x.upd"),
                        ("GET", "/api/pin"), ("GET", "//api/status")):
            k = len(calls())
            s, h, d = freq(m, path, b"" if m != "GET" else None, cookie=cookie)
            self.assertEqual(s, 401, (m, path, d))
            self.assertIn("PIN", json.loads(d)["error"])
            self.assertEqual(calls()[k:], [], path)
        # an upload: refused before its body (Expect: 100-continue)
        c = socket.create_connection(("127.0.0.1", PORT), source_address=(FOREIGN, 0))
        c.settimeout(10)
        c.sendall(b"PUT /api/upload/updates/p.upd HTTP/1.1\r\n" + HOSTB + b"Content-Length: 4\r\n" +
                  (b"Cookie: %s\r\n" % cookie.encode() if cookie else b"") + b"Expect: 100-continue\r\n\r\n")
        self.assertIn(b" 401 ", c.recv(4096).split(b"\r\n")[0])
        c.close()
        self.assertFalse(os.path.exists(os.path.join(GAMES, "updates", "p.upd")))

    def test_rules(self):
        self.assertEqual((bw.PIN_TRIES, bw.PIN_PAUSE, bw.SESSION_AGE), (5, 60.0, 86400))
        self.assertEqual(bw.PIN_FILE, os.path.join(DATA, "bare-web.pin"))

    def test_closed_without_session(self):
        self.assert_closed()
        self.assert_closed(cookie="bare_web_session=" + "0" * 48)
        self.assert_closed(cookie="other=1")

    def test_usb_and_device_as_before(self):
        """the USB computer and the device itself: no PIN, no cookie"""
        self.set_pin(None)
        for path in ("/", "/app.js", "/api/status"):
            self.assertEqual(req("GET", path)[0], 200, path)
        class H:
            allowed = bw.Handler.allowed
        for ip, ok in (("192.168.7.1", True), ("192.168.7.200", True), ("127.0.0.1", True),
                       ("10.1.2.50", False), ("127.0.0.9", False), ("192.168.70.1", False)):
            h = H()
            h.client_address = (ip, 1)
            self.assertEqual(h.allowed(), ok, ip)

    def test_pin_opens(self):
        cookie = self.login()
        app = open(os.path.join(STATIC, "app.js"), "rb").read()
        s, h, d = freq("GET", "/app.js", cookie=cookie)
        self.assertEqual((s, d), (200, app))
        s, h, d = freq("GET", "/", cookie=cookie)
        self.assertEqual(s, 200)
        self.assertNotIn(b"/api/pin", d)
        s, h, d = freq("GET", "/api/status", cookie=cookie)
        self.assertEqual(s, 200)
        self.assertIn("release", json.loads(d))
        s, h, d = freq("PUT", "/api/upload/updates/p.upd", b"data", cookie=cookie)
        self.assertEqual(s, 200, d)
        self.assertEqual(freq("DELETE", "/api/files/updates/p.upd", cookie=cookie)[0], 200)
        # the cookie among others
        self.assertEqual(freq("GET", "/api/status", cookie="a=1; " + cookie + "; b=2")[0], 200)
        # the Host and Origin rules still hold
        self.assertEqual(freq("GET", "/api/status", cookie=cookie, headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(freq("POST", "/api/report", b"", cookie=cookie, page=False,
                              headers={"Origin": "http://evil.example"})[0], 403)

    def test_session_ends(self):
        cookie = self.login()
        self.assertEqual(freq("GET", "/api/status", cookie=cookie)[0], 200)
        # a new PIN: every session of the old one over
        self.set_pin("654321")
        self.assert_closed(cookie)
        self.set_pin("123456")
        self.assertEqual(freq("GET", "/api/status", cookie=cookie)[0], 401)	# dropped, not back
        # no PIN at all
        cookie = self.login()
        self.set_pin(None)
        self.assertEqual(freq("GET", "/api/status", cookie=cookie)[0], 401)
        # 24 h over
        self.set_pin("123456")
        cookie = self.login()
        token = cookie.split("=", 1)[1]
        with bw.PIN_LOCK:
            until, pin = bw.SESSIONS[token]
            bw.SESSIONS[token] = (time.monotonic() - 0.01, pin)
        self.assertEqual(freq("GET", "/api/status", cookie=cookie)[0], 401)
        # two sessions side by side, each its own
        a, b = self.login(), self.login()
        self.assertNotEqual(a, b)
        self.assertEqual(freq("GET", "/api/status", cookie=a)[0], 200)
        self.assertEqual(freq("GET", "/api/status", cookie=b)[0], 200)

    def stream(self, path, cookie):
        """an event stream opened from FOREIGN with the cookie: the socket, its headers read"""
        c = socket.create_connection(("127.0.0.1", PORT), source_address=(FOREIGN, 0))
        c.settimeout(10)
        c.sendall(b"GET %s HTTP/1.1\r\n" % path.encode() + HOSTB + b"Cookie: %s\r\n\r\n" % cookie.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            d = c.recv(4096)
            self.assertTrue(d, head)
            head += d
        self.assertIn(b" 200 ", head.split(b"\r\n")[0])
        return c

    def ends_within(self, c, seconds):
        """the stream closed by the server within seconds (its data read away)"""
        end = time.monotonic() + seconds
        c.settimeout(0.2)
        while time.monotonic() < end:
            try:
                if not c.recv(65536):
                    return True
            except socket.timeout:
                continue
            except OSError:
                return True
        return False

    def test_streams_end_with_pin(self):
        """a new PIN ends the event streams of the old one's sessions (asked
        again every SSE_RECHECK); with the PIN the same they go on"""
        saved = bw.SSE_RECHECK
        bw.SSE_RECHECK = 0.3
        job = None
        try:
            os.makedirs(os.path.join(LOGS, "streamtest"), exist_ok=True)
            with bw.Jobs.lock:
                job = bw.Jobs.current = bw.Job("install", "stream test")
            cookie = self.login()
            log_s = self.stream("/api/logs/streamtest/live", cookie)
            job_s = self.stream("/api/job/%d/events" % job.id, cookie)
            self.assertFalse(self.ends_within(log_s, 1.5))	# the PIN the same: open
            self.assertFalse(self.ends_within(job_s, 0.5))
            self.set_pin("654321")
            self.assertTrue(self.ends_within(log_s, 3))
            self.assertTrue(self.ends_within(job_s, 3))
            log_s.close()
            job_s.close()
        finally:
            bw.SSE_RECHECK = saved
            if job:
                with job.cond:
                    job.ended = True
                    job.cond.notify_all()
            shutil.rmtree(os.path.join(LOGS, "streamtest"), ignore_errors=True)

    def test_no_pin_yet(self):
        for text in (None, "12345", "1234567", "abcdef", "12 456", ""):
            self.set_pin(text)
            s, h, d = freq("POST", "/api/pin", {"pin": text or "123456"})
            self.assertEqual(s, 503, text)
            self.assertIn("Приставка в браузере", json.loads(d)["error"])
            self.assertNotIn("set-cookie", h)
        # a link is no PIN file
        other = os.path.join(TOP, "pin-elsewhere")
        with open(other, "w") as f:
            f.write("123456\n")
        self.set_pin(None)
        os.symlink(other, self.PIN)
        self.assertEqual(freq("POST", "/api/pin", {"pin": "123456"})[0], 503)
        os.unlink(other)

    def test_wrong_pins_pause(self):
        for i, pin in enumerate(("000000", "12345", "1234567", 123456)):
            s, h, d = freq("POST", "/api/pin", {"pin": pin})
            self.assertEqual(s, 403, pin)
            self.assertEqual(json.loads(d)["left"], 4 - i)
            self.assertNotIn("set-cookie", h)
        s, h, d = freq("POST", "/api/pin", {"pin": "999999"})	# the 5th
        self.assertEqual(s, 429)
        self.assertEqual(json.loads(d)["wait"], 60)
        # paused: the right one too, from this address
        s, h, d = freq("POST", "/api/pin", {"pin": "123456"})
        self.assertEqual(s, 429)
        self.assertNotIn("set-cookie", h)
        self.assertGreater(json.loads(d)["wait"], 50)
        # another address of the same network is not held by it: its own count
        s, h, d = freq("POST", "/api/pin", {"pin": "000000"}, source=FOREIGN2)
        self.assertEqual((s, json.loads(d)["left"]), (403, 4))
        s, h, d = freq("POST", "/api/pin", {"pin": "123456"}, source=FOREIGN2)
        self.assertEqual(s, 200, d)
        self.assertIn("set-cookie", h)
        self.assertEqual(freq("POST", "/api/pin", {"pin": "123456"})[0], 429)	# the first still paused
        # the pause over (made short): five more
        with bw.PIN_LOCK:
            bw.PIN_STATE[FOREIGN]["until"] = time.monotonic() + 0.3
        time.sleep(0.4)
        for i in range(4):
            self.assertEqual(freq("POST", "/api/pin", {"pin": "000001"})[0], 403)
        self.login()	# a right one: the count starts again
        for i in range(4):
            self.assertEqual(freq("POST", "/api/pin", {"pin": "000001"})[0], 403)
        self.assertEqual(freq("POST", "/api/pin", {"pin": "000001"})[0], 429)

    def test_forwarded_for_not_counted(self):
        """the address counted is the connection's: X-Forwarded-For (or any
        header) does not give another one"""
        for i in range(5):
            s, h, d = freq("POST", "/api/pin", {"pin": "000000"},
                           headers={"X-Forwarded-For": "10.9.9.%d" % i, "X-Real-IP": "10.9.8.%d" % i})
            self.assertEqual(s, 403 if i < 4 else 429, (i, d))
        self.assertEqual(list(bw.PIN_STATE), [FOREIGN])
        s, h, d = freq("POST", "/api/pin", {"pin": "123456"}, headers={"X-Forwarded-For": "10.9.9.99"})
        self.assertEqual(s, 429)	# paused for FOREIGN whatever the header says

    def test_wrong_pins_addresses_kept(self):
        """at most PIN_ADDRS addresses: the one longest untouched dropped, the others
        keep their counts"""
        for i in range(bw.PIN_ADDRS):
            self.assertEqual(bw.pin_try("000000", "10.0.0.%d" % i)[0], 403)
        self.assertEqual(len(bw.PIN_STATE), bw.PIN_ADDRS)
        self.assertEqual(bw.pin_try("000000", "10.0.0.1")[1]["left"], 3)	# touched again
        self.assertEqual(bw.pin_try("000000", "10.0.1.0")[0], 403)	# one more address
        self.assertEqual(len(bw.PIN_STATE), bw.PIN_ADDRS)
        self.assertNotIn("10.0.0.0", bw.PIN_STATE)	# the one longest untouched
        self.assertEqual(bw.PIN_STATE["10.0.0.1"]["wrong"], 2)
        self.assertEqual(bw.pin_try("000000", "10.0.0.2")[1]["left"], 3)
        self.assertEqual(bw.pin_try("000000", "10.0.0.0")[1]["left"], 4)	# counted anew
        # dropped by when last tried, not by when first: 10.0.0.1 (tried again) stays
        self.assertIn("10.0.0.1", bw.PIN_STATE)
        self.assertNotIn("10.0.0.3", bw.PIN_STATE)

    def test_wifi_address_changes(self):
        """DHCP gives Wi-Fi another address: the new one is the device's (its Host
        answered) once the addresses are read again (HOSTS_AGE), the old one not"""
        ip = os.path.join(BIN, "ip")
        old = open(ip).read()
        cookie = self.login()
        try:
            with open(ip, "w") as f:
                f.write(old.replace("10.1.2.3/24", "10.1.2.77/24"))
            self.assertEqual(bw.HOSTS_AGE, 5.0)
            with bw.HOSTS_LOCK:
                bw.HOSTS["at"] = time.monotonic() - bw.HOSTS_AGE - 0.1	# as 5 s later
            port = ":%d" % PORT
            self.assertEqual(freq("GET", "/api/status", cookie=cookie, headers={"Host": "10.1.2.77" + port})[0], 200)
            self.assertEqual(freq("GET", "/api/status", cookie=cookie, headers={"Host": "10.1.2.3" + port})[0], 421)
            self.assertEqual(freq("GET", "/", headers={"Host": "10.1.2.77" + port})[0], 401)	# the PIN's page
        finally:
            with open(ip, "w") as f:
                f.write(old)
            with bw.HOSTS_LOCK:
                bw.HOSTS["at"] = 0.0

    def test_pin_request_rules(self):
        # a form of another site: refused as every other change
        s, h, d = freq("POST", "/api/pin", b"pin=123456", page=False,
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(s, 403)
        s, h, d = freq("POST", "/api/pin", {"pin": "123456"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(s, 403)
        s, h, d = freq("POST", "/api/pin", b"123456", headers={"Content-Type": "text/plain"})
        self.assertEqual(s, 400)
        self.assertEqual(bw.PIN_STATE.get(FOREIGN, {"wrong": 0})["wrong"], 0)

def tearDownModule():
    SERVER.shutdown()
    # nothing is mounted in it: a directory tree of this test's own
    with open("/proc/mounts") as f:
        assert not any(TOP in line for line in f), "a mount in " + TOP
    shutil.rmtree(TOP)


def tree_md5(top):
    out = {}
    for d, dirs, files in os.walk(top):
        for f in files:
            with open(os.path.join(d, f), "rb") as fh:
                out[os.path.relpath(os.path.join(d, f), top)] = hashlib.md5(fh.read()).hexdigest()
    return out


class SavesTest(unittest.TestCase):
    """the page "Сохранения": bare-backup (the real one) behind /api/saves"""

    def setUp(self):
        for f in ("usb-disk",):
            p = os.path.join(STATE, f)
            if os.path.exists(p):
                os.remove(p)
        self.saves = os.path.join(DATA, "wine", "prefix", "drive_c", "users", "root", "Documents",
                                  "My Games", "pirates")
        if os.path.isdir(self.saves):
            shutil.rmtree(self.saves)
        os.makedirs(self.saves)
        with open(os.path.join(self.saves, "Начало.pirates_savegame"), "wb") as f:
            f.write(os.urandom(50000))
        with open(os.path.join(self.saves, "Config.ini"), "w") as f:
            f.write("a=1\n")
        with open(ENV["BARE_BACKUP_CONF"], "w") as f:
            f.write("lang=ru\ncontrols.0000abcd=a=b\n")
        self.state()
        for d in (os.path.join(GAMES, "backups"), os.path.join(DATA, "backups")):
            if os.path.isdir(d):
                shutil.rmtree(d)

    def state(self, running=None):
        os.makedirs(ENV["BARE_BACKUP_RUN"], exist_ok=True)
        with open(os.path.join(ENV["BARE_BACKUP_RUN"], "games.json"), "w") as f:
            json.dump({"version": 1, "pid": os.getpid(), "running": running, "games": [
                {"folder": "pirates", "name": "Pirates", "kind": "wine", "key": "0000abcd",
                 "dir": os.path.join(GAMES, "pirates"), "available": True,
                 "storage": [os.path.join(DATA, "wine", "games", "pirates"), self.saves]}]}, f)

    def test_saves(self):
        s, r = jreq("GET", "/api/saves")
        self.assertEqual(s, 200, r)
        g = r["games"][0]
        self.assertEqual((g["folder"], g["files"]), ("pirates", 2))
        self.assertEqual(r["copies"], [])
        before = tree_md5(self.saves)
        # a copy made by POST (no GET makes one), then downloaded
        for old in ("/api/saves/pirates/backup", "/api/saves/all"):
            self.assertIn(req("GET", old)[0], (404, 405), old)
        self.assertFalse(os.path.isdir(os.path.join(GAMES, "backups")))
        n = len(card_rw_calls())
        s, r = jreq("POST", "/api/saves/backup", {"game": "pirates"})
        self.assertEqual(s, 200, r)
        self.assertEqual(r["where"], "card")
        name = r["name"]
        self.assertIn("saves-pirates-", name)
        self.assertEqual([c[0] for c in card_rw_calls()[n:]], ["begin", "end"])	# bare-backup's
        s, h, d = req("GET", "/api/saves/copy/card/" + urllib.parse.quote(name))
        self.assertEqual(s, 200, d)
        h = dict(h)
        self.assertEqual(h["Content-Type"], "application/zip")
        self.assertIn("saves-pirates-", h["Content-Disposition"])
        self.assertEqual(r["size"], len(d))
        with zipfile.ZipFile(io.BytesIO(d)) as z:
            self.assertIn("manifest.json", z.namelist())
            self.assertIn("controls.0000abcd=a=b", z.read("settings.ini").decode())
        s, r = jreq("GET", "/api/saves")
        self.assertEqual([c["where"] for c in r["copies"]], ["card"])
        self.assertEqual(jreq("POST", "/api/saves/backup", {"game": "../x"})[0], 400)
        # its manifest, then back after a change
        s, m = jreq("POST", "/api/saves/info", {"where": "card", "name": name})
        self.assertEqual(m["games"][0]["folder"], "pirates")
        with open(os.path.join(self.saves, "Config.ini"), "w") as f:
            f.write("changed")
        s, r = jreq("POST", "/api/saves/restore", {"where": "card", "name": name})
        self.assertEqual(s, 200, r)
        self.assertEqual(r["restored"], ["pirates"])
        self.assertEqual(tree_md5(self.saves), before)
        # not while the game runs
        self.state(running={"folder": "pirates", "key": "0000abcd", "pid": os.getpid()})
        s, r = jreq("POST", "/api/saves/restore", {"where": "card", "name": name})
        self.assertEqual(s, 409)
        self.assertIn("запущена", r["error"])
        self.state()
        # uploaded from the computer into /data/backups, then restored from there
        up = "saves-pirates-2026-01-01_00-00-00.zip"
        s, h, b = req("PUT", "/api/saves/upload/" + up, d)
        self.assertEqual(s, 200, b)
        self.assertTrue(os.path.isfile(os.path.join(DATA, "backups", up)))
        self.assertEqual(req("PUT", "/api/saves/upload/evil.zip", b"x")[0], 400)
        self.assertEqual(req("PUT", "/api/saves/upload/..%2fsaves-x.zip", b"x")[0], 400)
        with open(os.path.join(self.saves, "Config.ini"), "w") as f:
            f.write("changed again")
        s, r = jreq("POST", "/api/saves/restore", {"where": "data", "name": up})
        self.assertEqual(s, 200, r)
        self.assertEqual(tree_md5(self.saves), before)
        # a damaged copy: refused, the data as it was
        bad = "saves-pirates-2026-01-02_00-00-00.zip"
        self.assertEqual(req("PUT", "/api/saves/upload/" + bad, d[:len(d) // 2])[0], 200)
        with open(os.path.join(self.saves, "Config.ini"), "w") as f:
            f.write("mine")
        mine = tree_md5(self.saves)
        s, r = jreq("POST", "/api/saves/restore", {"where": "data", "name": bad})
        self.assertEqual(s, 500)
        self.assertEqual(tree_md5(self.saves), mine)
        # a copy of all
        s, r = jreq("POST", "/api/saves/backup", {"game": "all"})
        self.assertEqual(s, 200, r)
        s, h, d = req("GET", "/api/saves/copy/%s/%s" % (r["where"], r["name"]), timeout=60)
        with zipfile.ZipFile(io.BytesIO(d)) as z:
            self.assertIn("bare_app.conf", z.namelist())
        # copies deleted; nothing else is
        s, r = jreq("GET", "/api/saves")
        self.assertEqual(len(r["copies"]), 4)
        for c in r["copies"]:
            self.assertEqual(req("DELETE", "/api/saves/copy/%s/%s" % (c["where"], urllib.parse.quote(c["name"])))[0], 200)
        self.assertEqual(jreq("GET", "/api/saves")[1]["copies"], [])
        self.assertEqual(req("DELETE", "/api/saves/copy/data/..%2fbare_app.conf")[0], 404)
        self.assertEqual(req("GET", "/api/saves/copy/data/x.zip")[0], 404)


    def copies_made(self):
        """two copies on the card, one in /data (made by the real bare-backup)"""
        names = []
        for where in ("card", "card"):
            s, r = jreq("POST", "/api/saves/backup", {"game": "pirates"})
            self.assertEqual(s, 200, r)
            names.append((r["where"], r["name"]))
            time.sleep(1.1)	# a copy's name has its second
        d = os.path.join(DATA, "backups")
        os.makedirs(d, exist_ok=True)
        shutil.copy(os.path.join(GAMES, "backups", names[0][1]), os.path.join(d, "saves-pirates-2026-01-01_00-00-00.zip"))
        names.append(("data", "saves-pirates-2026-01-01_00-00-00.zip"))
        return names

    def test_delete_copy(self):
        """«Удалить копию»: only that copy, the card through card-rw"""
        names = self.copies_made()
        (w1, n1), (w2, n2), (w3, n3) = names
        n = len(card_rw_calls())
        s, r = jreq("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n1))
        self.assertEqual(s, 200, r)
        self.assertFalse(os.path.exists(os.path.join(GAMES, "backups", n1)))
        self.assertTrue(os.path.exists(os.path.join(GAMES, "backups", n2)))
        self.assertTrue(os.path.exists(os.path.join(DATA, "backups", n3)))
        self.assertEqual([c[0] for c in card_rw_calls()[n:]], ["begin", "end"])
        card_rw_balanced(self, n)
        n = len(card_rw_calls())
        s, r = jreq("DELETE", "/api/saves/copy/data/" + urllib.parse.quote(n3))
        self.assertEqual(s, 200, r)
        self.assertEqual(card_rw_calls()[n:], [])	# /data: no card-rw
        self.assertEqual([(c["where"], c["name"]) for c in jreq("GET", "/api/saves")[1]["copies"]], [("card", n2)])
        self.assertEqual(jreq("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n1))[0], 404)	# again
        # the card given to the computer: not deleted
        touch(os.path.join(STATE, "usb-disk"))
        try:
            s, r = jreq("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n2))
            self.assertEqual(s, 503, r)
        finally:
            os.remove(os.path.join(STATE, "usb-disk"))
        self.assertTrue(os.path.exists(os.path.join(GAMES, "backups", n2)))
        # a GET deletes nothing; a form of another site cannot
        self.assertEqual(req("GET", "/api/saves/copy/card/" + urllib.parse.quote(n2))[0], 200)
        self.assertEqual(req("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n2), page=False)[0], 403)
        self.assertTrue(os.path.exists(os.path.join(GAMES, "backups", n2)))

    def test_delete_copy_refused_while_copying(self):
        """bare-backup making or restoring a copy (its lock held): 409, the copy
        is there; once it is done, deleted"""
        (_, n1), _, _ = self.copies_made()
        fd = os.open(ENV["BARE_WEB_BACKUP_LOCK"], os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            n = len(card_rw_calls())
            s, r = jreq("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n1))
            self.assertEqual((s, r.get("code")), (409, "busy"), r)
            self.assertIn("копия", r["error"])
            self.assertTrue(os.path.exists(os.path.join(GAMES, "backups", n1)))
            self.assertEqual(card_rw_calls()[n:], [])
        finally:
            os.close(fd)
        s, r = jreq("DELETE", "/api/saves/copy/card/" + urllib.parse.quote(n1))
        self.assertEqual(s, 200, r)
        # the delete holds the lock while it runs: bare-backup's wait for it
        # (Lock(30)) takes the lock after it, not meanwhile; it is free again
        fd = os.open(ENV["BARE_WEB_BACKUP_LOCK"], os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    def test_delete_copy_only_inside(self):
        """names that leave the copies' directory, links: 404, nothing deleted"""
        (_, n1), _, (_, n3) = self.copies_made()
        outside = os.path.join(TOP, "saves-outside-2026-01-01_00-00-00.zip")
        touch(outside, b"keep me")
        conf_md5 = hashlib.md5(open(ENV["BARE_BACKUP_CONF"], "rb").read()).hexdigest()
        bad = ["..%2Fbare_app.conf", "..%2F..%2Fsaves-outside-2026-01-01_00-00-00.zip",
               "%2E%2E%2F%2E%2E%2Fsaves-outside-2026-01-01_00-00-00.zip",
               urllib.parse.quote(outside, safe=""), "saves-x%5C..%5Cy.zip", ".saves-hidden.zip",
               "notsaves.zip", "saves-pirates.txt", ""]
        for name in bad:
            for where in ("card", "data", "other"):
                with self.subTest(where=where, name=name):
                    s, _, _ = req("DELETE", "/api/saves/copy/%s/%s" % (where, name))
                    self.assertIn(s, (400, 404), name)
        self.assertEqual(req("DELETE", "/api/saves/copy/card/a/" + urllib.parse.quote(n1))[0], 404)
        # a link in the copies' directory, to a file outside
        link = os.path.join(DATA, "backups", "saves-link-2026-01-02_00-00-00.zip")
        os.symlink(outside, link)
        try:
            self.assertEqual(req("DELETE", "/api/saves/copy/data/" + os.path.basename(link))[0], 404)
            self.assertTrue(os.path.lexists(link))
        finally:
            os.remove(link)
        with open(outside, "rb") as f:
            self.assertEqual(f.read(), b"keep me")
        with open(ENV["BARE_BACKUP_CONF"], "rb") as f:
            self.assertEqual(hashlib.md5(f.read()).hexdigest(), conf_md5)
        self.assertTrue(os.path.exists(os.path.join(GAMES, "backups", n1)))
        self.assertTrue(os.path.exists(os.path.join(DATA, "backups", n3)))
        os.remove(outside)

    def test_saves_without_bare_app(self):
        os.remove(os.path.join(ENV["BARE_BACKUP_RUN"], "games.json"))
        s, r = jreq("GET", "/api/saves")
        self.assertEqual(s, 200)
        self.assertIn("bare_app не запущен", r["error"])
        s, r = jreq("POST", "/api/saves/backup", {"game": "pirates"})
        self.assertEqual(s, 500)
        self.assertIn("bare_app не запущен", r["error"])


class FakeBareApp:
    """bare_app's FIFO (BARE_WEB_CTL): its lines kept; "reload FOLDER" writes
    the effective ini as bare_app would (the server's merge stands in for
    ini_layer.c here), "import-settings FILE" replaces those games' entries
    of bare_app.conf as ctl_settings.c does"""

    def __init__(self):
        self.lines = []
        self.fd = None
        self.games = {}	# folder: (base path, layer path, effective path)
        self.importing = "now"
        self.taken_back = []	# import files gone when it came to take them

    def start(self):
        if not os.path.exists(ENV["BARE_WEB_CTL"]):
            os.mkfifo(ENV["BARE_WEB_CTL"])
        self.fd = os.open(ENV["BARE_WEB_CTL"], os.O_RDWR)
        threading.Thread(target=self.loop, args=(self.fd,), daemon=True).start()

    def stop(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            os.write(fd, b"\x00stop\n")
            time.sleep(0.1)

    def loop(self, fd):
        buf = b""
        while True:
            b = os.read(fd, 4096)
            buf += b
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                line = line.decode()
                if line == "\x00stop":
                    os.close(fd)
                    return
                self.lines.append(line)
                self.react(line)

    def react(self, line):
        cmd, _, arg = line.partition(" ")
        if cmd == "reload":	# games.json written anew, as bare_app does
            time.sleep(0.01)
            gj = os.path.join(ENV["BARE_WEB_RUN"], "games.json")
            if os.path.exists(gj):
                os.utime(gj)
        if cmd == "reload" and arg in self.games:
            base, layer, eff = self.games[arg]
            # ini_layer.c base_fits(): a line of the base over 1000 bytes, the layer broken
            fits = all(len(l.rstrip(b"\n")) <= 1000 for l in open(base, "rb"))
            if os.path.exists(layer) and fits:
                os.makedirs(os.path.dirname(eff), exist_ok=True)
                m = bw.ini_merge(bw.ini_parse(open(base).read()), bw.ini_parse(open(layer).read()))
                with open(eff, "w") as f:
                    f.write("; merged by bare_app from %s + %s\n" % (base, layer))
                    sec = None
                    for e in [e for e in m if not e[0]] + [e for e in m if e[0]]:
                        if e[0] != sec and e[0]:
                            f.write("\n[%s]\n" % e[0])
                        sec = e[0]
                        f.write("%s = %s\n" % (e[1], e[2]))
            elif os.path.exists(eff):
                os.remove(eff)
        elif cmd == "import-settings":
            # as ctl_settings.c: taken (FILE.taken), then removed when in,
            # FILE.bad when not; self.importing: "now", "late" (after the
            # server's wait, in a thread), "never", "bad", "stuck"
            mode = self.importing
            if mode == "never":
                return
            if mode == "stuck":	# taken, never done
                os.rename(arg, arg + ".taken")
                return
            if mode == "late":
                threading.Thread(target=self.take_late, args=(arg,), daemon=True).start()
                return
            self.take(arg, mode == "bad")

    def take_late(self, path):
        time.sleep(bw.IMPORT_WAIT + 0.5)
        self.take(path, False)

    def take(self, path, bad):
        try:
            os.rename(path, path + ".taken")
        except FileNotFoundError:
            self.taken_back.append(path)
            return
        arg = path + ".taken"
        if bad:
            os.rename(arg, path + ".bad")
            return
        text = open(arg).read()
        names = set()
        for l in text.splitlines():
            k, eq, v = l.partition("=")
            if not eq or l.startswith(";"):
                continue
            names.add(v if k == "game" else k.split(".", 1)[1])
        conf = open(ENV["BARE_WEB_CONF"]).read().splitlines()
        keep = [l for l in conf if not any(l.startswith(("controls.%s=" % n, "options.%s=" % n)) for n in names)]
        new = [l for l in text.splitlines() if l.startswith(("controls.", "options.")) and l.split("=", 1)[1]]
        with open(ENV["BARE_WEB_CONF"], "w") as f:
            f.write("\n".join(keep + new) + "\n")
        os.remove(arg)


BARE_APP = FakeBareApp()
BARE_APP.start()
PIRATES_KEY = "0ecf99f4"


def file_lines(p):
    return [l for l in open(p).read().splitlines() if l and not l.startswith(";")]


class RecipeTest(unittest.TestCase):
    """the workshop: /api/recipe over a copy of the reference wine.ini"""

    def setUp(self):
        for d in (os.path.join(GAMES, "recipes"), os.path.join(ENV["BARE_WEB_RUN"], "ini")):
            if os.path.isdir(d):
                shutil.rmtree(d)
        self.pirates = os.path.join(GAMES, "pirates")
        os.makedirs(self.pirates, exist_ok=True)
        shutil.copy(os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini"),
                    os.path.join(self.pirates, "wine.ini"))
        os.makedirs(os.path.join(GAMES, "fake"), exist_ok=True)
        with open(os.path.join(GAMES, "fake", "game.ini"), "w") as f:
            f.write("name = Fake game\nexe = fake\nneeds = data.pak\nfps_limit = 60\n[labels]\na = jump\n")
        with open(ENV["BARE_WEB_CONF"], "w") as f:
            f.write("lang=ru\ncontrols.%s=a=b,b=a,x=-,ly=invert\noptions.%s=fps=25\ncontrols.0badc0de=a=b\n"
                    % (PIRATES_KEY, PIRATES_KEY))
        self.state()
        run = ENV["BARE_WEB_RUN"]
        BARE_APP.games = {
            "pirates": (os.path.join(self.pirates, "wine.ini"), os.path.join(GAMES, "recipes", "pirates", "wine.ini"),
                        os.path.join(run, "ini", "pirates.ini")),
            "fake": (os.path.join(GAMES, "fake", "game.ini"), os.path.join(GAMES, "recipes", "fake", "game.ini"),
                     os.path.join(run, "ini", "fake.game.ini"))}
        del BARE_APP.lines[:]
        for f in ("state.json",):
            p = os.path.join(run, f)
            if os.path.exists(p):
                os.remove(p)

    def state(self, running=None, pid=None):
        os.makedirs(ENV["BARE_WEB_RUN"], exist_ok=True)
        with open(os.path.join(ENV["BARE_WEB_RUN"], "games.json"), "w") as f:
            json.dump({"version": 1, "pid": pid or os.getpid(), "running": running, "games": [
                {"folder": "pirates", "name": "Sid Meier's Pirates!", "kind": "wine", "key": PIRATES_KEY,
                 "dir": self.pirates, "available": True, "storage": [], "has_layer": False, "layer": "none"},
                {"folder": "fake", "name": "Fake game", "kind": "native", "key": "00000fa4",
                 "dir": os.path.join(GAMES, "fake"), "available": True, "storage": []},
                {"folder": "homm3", "name": "Heroes", "kind": "homm3", "key": "fef6251f",
                 "dir": os.path.join(GAMES, "heroes3"), "available": True, "storage": []}]}, f)

    def layer(self, folder="pirates", ini="wine.ini"):
        return os.path.join(GAMES, "recipes", folder, ini)

    def test_get_without_layer(self):
        s, r = jreq("GET", "/api/recipe/pirates")
        self.assertEqual(s, 200, r)
        self.assertTrue(r["editable"])
        self.assertEqual((r["kind"], r["layer"], r["effective_source"]), ("wine", None, "base"))
        self.assertEqual(r["effective"], r["base"])
        self.assertEqual(r["base"][""]["mode"], "800x600")
        self.assertEqual(r["base"][""]["saves"], ["Documents/My Games/pirates"])
        self.assertEqual(r["base"]["keys"]["b"], "esc")
        self.assertEqual(r["player_controls"]["value"], "a=b,b=a,x=-,ly=invert")
        self.assertEqual(r["player_options"]["value"], "fps=25")
        self.assertIn({"from": "x", "to": "-"}, r["player_controls"]["pairs"])
        self.assertEqual(r["defaults"][""]["fps_limit"], "none")	# the schema's
        if os.path.isfile(HOST_WINE):	# bare_app_wine --defaults
            self.assertEqual(r["defaults"]["keys"]["l1"], "pgup")
            self.assertEqual(r["defaults"][""]["modes"], ["640x480", "800x600", "1024x768"])
        # a game of bare_app's own: no recipe to edit; one that is not there
        s, r = jreq("GET", "/api/recipe/homm3")
        self.assertEqual((s, r["kind"], r["editable"]), (200, "built-in", False))
        self.assertNotIn("base", r)
        self.assertEqual(jreq("GET", "/api/recipe/nothere")[0], 404)
        self.assertEqual(jreq("GET", "/api/recipe/..")[0], 400)
        self.assertEqual(jreq("GET", "/api/recipe/.hidden")[0], 400)

    def test_layer_put_gone(self):
        """the PUT of the layer as sections (the forms' of before) is no more: the page edits the text only:
        404, nothing written"""
        for body, h in (({"sections": {"": {"mode": "1024x768"}}}, None),
                        (b"mode = 640x480\n", {"Content-Type": "text/plain"})):
            if h:
                s, _, d = req("PUT", "/api/recipe/pirates/layer", body, h)
            else:
                s, d = jreq("PUT", "/api/recipe/pirates/layer", body)
            self.assertEqual(s, 404, d)
        self.assertFalse(os.path.exists(os.path.join(GAMES, "recipes")))
        self.assertEqual(BARE_APP.lines, [])
        # its body not read: the answer closes the connection (what is left of it is no next request)
        body = b"mode = 640x480\nGET /api/status HTTP/1.1\r\n\r\n"
        with socket.create_connection(("127.0.0.1", PORT), timeout=10) as so:
            so.sendall(b"PUT /api/recipe/pirates/layer HTTP/1.1\r\n" + HOSTB +
                       b"Content-Type: text/plain\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            answer = b""
            while True:
                b = so.recv(4096)
                if not b:
                    break
                answer += b
        self.assertTrue(answer.startswith(b"HTTP/1.1 404"), answer[:80])
        self.assertEqual(answer.count(b"HTTP/1.1 "), 1, answer)	# one answer, then closed

    def test_effective_source(self):
        """the effective ini: bare_app's file once it merged the layer, else the
        server's merge by the same rules"""
        r = set_layer(self, "pirates", {"": {"mode": "1024x768", "fps_limit": "30"}, "keys": {"select": "esc"},
                                        "labels.ru": {"f4": "карта мира"}})
        self.assertEqual(file_lines(self.layer()), ["mode = 1024x768", "[keys]", "select = esc", "[labels.ru]",
                                                    "f4 = карта мира"])
        self.assertIn("reload pirates", BARE_APP.lines)
        self.assertEqual(r["layer"], {"": {"mode": "1024x768"}, "keys": {"select": "esc"},
                                      "labels.ru": {"f4": "карта мира"}})
        self.assertEqual(r["effective_source"], "bare_app")
        self.assertEqual((r["effective"][""]["mode"], r["base"][""]["mode"]), ("1024x768", "800x600"))
        os.remove(os.path.join(ENV["BARE_WEB_RUN"], "ini", "pirates.ini"))
        s, r = jreq("GET", "/api/recipe/pirates")
        self.assertEqual((r["effective_source"], r["effective"][""]["mode"]), ("server", "1024x768"))

    def test_games_list_of_the_workshop(self):
        """GET /api/games: the keys of each layer, the game running"""
        def pirates():
            return {g["id"]: g for g in jreq("GET", "/api/games")[1]["games"]}["pirates"]
        self.assertEqual((pirates()["layer_keys"], pirates()["running"]), (0, False))
        set_layer(self, "pirates", {"": {"mode": "1024x768", "modes": ["1280x960", "640x480"]}, "keys": {"select": "esc"}})
        self.assertEqual(pirates()["layer_keys"], 3)	# mode, modes (two lines: one key), select
        with open(os.path.join(ENV["BARE_WEB_RUN"], "state.json"), "w") as f:
            json.dump({"running": "pirates", "pid": 1, "time": int(time.time())}, f)
        self.assertTrue(pirates()["running"])
        os.remove(os.path.join(ENV["BARE_WEB_RUN"], "state.json"))
        with open(self.layer(), "a") as f:
            f.write("not a line of an ini\n")
        self.assertIsNone(pirates()["layer_keys"])
        with open(self.layer(), "w") as f:	# an empty file: no changes
            f.write("")
        self.assertEqual(pirates()["layer_keys"], 0)
        with open(self.layer(), "w") as f:	# comments only: none either
            f.write("; nothing\n\n")
        self.assertEqual(pirates()["layer_keys"], 0)
        self.assertEqual({g["id"]: g for g in jreq("GET", "/api/games")[1]["games"]}["fake"]["layer_keys"], 0)

    def test_delete(self):
        set_layer(self, "pirates", {"": {"mode": "1024x768"}})
        self.assertTrue(os.path.exists(os.path.join(ENV["BARE_WEB_RUN"], "ini", "pirates.ini")))
        del BARE_APP.lines[:]
        # a file of someone else's in the game's folder of the recipes stays
        touch(os.path.join(GAMES, "recipes", "pirates", "notes.txt"), b"mine")
        s, r = jreq("DELETE", "/api/recipe/pirates/layer")
        self.assertEqual(s, 200, r)
        self.assertEqual((r["layer"], r["effective_source"], r["effective"][""]["mode"]), (None, "base", "800x600"))
        self.assertEqual(BARE_APP.lines, ["reload pirates"])
        self.assertFalse(os.path.exists(self.layer()))
        self.assertEqual(os.listdir(os.path.join(GAMES, "recipes", "pirates")), ["notes.txt"])
        self.assertFalse(os.path.exists(os.path.join(ENV["BARE_WEB_RUN"], "ini", "pirates.ini")))
        os.remove(os.path.join(GAMES, "recipes", "pirates", "notes.txt"))
        s, r = jreq("DELETE", "/api/recipe/pirates/layer")
        self.assertEqual(s, 200)
        self.assertFalse(os.path.exists(os.path.join(GAMES, "recipes")))

    def test_without_fifo(self):
        BARE_APP.stop()
        try:
            s, r = text_put("pirates", lines_set(jreq("GET", "/api/recipe/pirates")[1]["text"], "", "mode", "1024x768"))
            self.assertEqual((s, r["reloaded"], r["effective_source"]), (200, False, "server"))
            self.assertEqual(r["effective"][""]["mode"], "1024x768")
            s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
            self.assertEqual(s, 503, r)
            self.assertEqual(jreq("POST", "/api/game/pirates/launch")[0], 503)
        finally:
            BARE_APP.start()

    def test_base_line_too_long(self):
        """a line of the game's ini over 1000 bytes (the game's ini changed after
        the player's edits were saved): bare_app does not use the layer
        (ini_layer.c), the server says the game's ini is in effect"""
        base = os.path.join(self.pirates, "wine.ini")
        text = open(base).read()
        for n, used in ((1001, False), (1000, True)):
            with self.subTest(n=n):
                self.setUp()
                set_layer(self, "pirates", {"": {"mode": "1024x768"}})
                with open(base, "w") as f:
                    f.write(text + ";" + "x" * (n - 1) + "\n")
                os.utime(base)
                eff = os.path.join(ENV["BARE_WEB_RUN"], "ini", "pirates.ini")
                if os.path.exists(eff):
                    os.remove(eff)
                s, r = jreq("GET", "/api/recipe/pirates")
                if used:
                    self.assertEqual((r["effective"][""]["mode"], r["layer_problem"]), ("1024x768", None))
                else:
                    self.assertEqual(r["effective_source"], "base")
                    self.assertEqual(r["effective"][""]["mode"], r["base"][""]["mode"])
                    self.assertIn("длиннее 1000 байт", r["layer_problem"])

    def test_adopt_controls(self):
        conf_before = open(ENV["BARE_WEB_CONF"]).read()
        set_layer(self, "pirates", {"": {"mode": "1024x768"}, "keys": {"y": "esc"}})
        del BARE_APP.lines[:]
        s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
        self.assertEqual(s, 200, r)
        # A is B for the player: A does what B did (esc, "back (Esc)"), B what A
        # did, X nothing; the axis stays the player's
        self.assertEqual(file_lines(self.layer()), [
            "mode = 1024x768", "[keys]", "y = esc", "a = esc", "b = lbutton", "x = none",
            "[labels]", "a = back (Esc)", "b = click", "x =",
            "[labels.ru]", "a = назад (Esc)", "b = клик", "x ="])
        self.assertEqual(BARE_APP.lines[0], "reload pirates")
        self.assertTrue(BARE_APP.lines[1].startswith("import-settings "), BARE_APP.lines)
        imp = BARE_APP.lines[1].split(" ", 1)[1]
        self.assertEqual([p for p in (imp, imp + ".taken", imp + ".bad") if os.path.exists(p)], [])
        self.assertTrue(r["settings_done"])
        self.assertEqual(r["kept"], [{"from": "ly", "to": "invert"}])
        conf = open(ENV["BARE_WEB_CONF"]).read()
        self.assertIn("controls.%s=ly=invert\n" % PIRATES_KEY, conf)
        self.assertIn("options.%s=fps=25\n" % PIRATES_KEY, conf)	# the options stay
        self.assertIn("controls.0badc0de=a=b\n", conf)	# another game's too
        self.assertIn("lang=ru\n", conf)
        self.assertEqual(r["player_controls"]["value"], "ly=invert")
        self.assertEqual(r["effective"]["keys"]["a"], "esc")
        # nothing left to move: refused, nothing changed
        layer = open(self.layer()).read()
        s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
        self.assertEqual(s, 409, r)
        self.assertEqual(open(self.layer()).read(), layer)
        self.assertNotEqual(conf, conf_before)

    def test_adopt_not_applied(self):
        """bare_app takes the import after the server's wait, never, or
        cannot: the layer as it was, bare_app.conf untouched, an error; the
        late one finds the file taken back and changes nothing"""
        old_wait, bw.IMPORT_WAIT = bw.IMPORT_WAIT, 1.0
        try:
            for mode in ("late", "never", "bad", "stuck"):
                with self.subTest(mode=mode):
                    self.setUp()
                    set_layer(self, "pirates", {"keys": {"y": "esc"}})
                    with open(self.layer()) as f:	# a layer of another day: put back as it was, byte for byte
                        old = re.sub(r"bare-web \d{4}-\d\d-\d\d \d\d:\d\d", "bare-web 2000-01-01 00:00", f.read())
                    with open(self.layer(), "w") as f:
                        f.write(old)
                    v0 = jreq("GET", "/api/recipe/pirates")[1]["layer_version"]
                    layer, conf = open(self.layer()).read(), open(ENV["BARE_WEB_CONF"]).read()
                    del BARE_APP.lines[:], BARE_APP.taken_back[:]
                    BARE_APP.importing = mode
                    s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
                    self.assertEqual(s, 503, r)
                    self.assertIn("не применила настройки, ничего не изменено", r["error"])
                    self.assertEqual(open(self.layer()).read(), layer)
                    self.assertEqual(jreq("GET", "/api/recipe/pirates")[1]["layer_version"], v0)	# a page's version still good
                    imp = [l for l in BARE_APP.lines if l.startswith("import-settings ")][0].split(" ", 1)[1]
                    if mode == "late":
                        time.sleep(1.0)
                        self.assertEqual(BARE_APP.taken_back, [imp])
                    self.assertEqual(open(ENV["BARE_WEB_CONF"]).read(), conf)
                    if mode == "stuck":
                        os.remove(imp + ".taken")
                    self.assertEqual([p for p in (imp, imp + ".taken", imp + ".bad") if os.path.exists(p)], [])
                    self.assertEqual(BARE_APP.lines[-1], "reload pirates")	# the layer read again
                    BARE_APP.importing = "now"
            # and the same with no layer before: none after
            self.setUp()
            BARE_APP.importing = "never"
            s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
            self.assertEqual(s, 503, r)
            self.assertFalse(os.path.exists(self.layer()))
        finally:
            bw.IMPORT_WAIT = old_wait
            BARE_APP.importing = "now"

    def test_adopt_refused(self):
        self.state(running={"folder": "pirates", "key": PIRATES_KEY, "pid": os.getpid()})
        s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
        self.assertEqual(s, 409, r)
        self.state()
        # the D-pad as the mouse: its directions are no [keys] buttons then
        with open(ENV["BARE_WEB_CONF"], "w") as f:
            f.write("controls.%s=up=a\n" % PIRATES_KEY)
        set_layer(self, "pirates", {"keys": {"dpad": "mouse"}})
        s, r = jreq("POST", "/api/recipe/pirates/adopt-controls")
        self.assertEqual(s, 409, r)
        self.assertEqual(file_lines(self.layer()), ["[keys]", "dpad = mouse"])
        self.assertEqual(jreq("POST", "/api/recipe/fake/adopt-controls")[0], 400)

    def test_native(self):
        s, r = jreq("GET", "/api/recipe/fake")
        self.assertEqual((s, r["kind"], r["ini"]), (200, "native", "game.ini"))
        self.assertEqual(r["base"][""]["needs"], ["data.pak"])
        r = set_layer(self, "fake", {"": {"fps_limit": "30", "filter": "nearest"}, "labels": {"a": "jump"}})
        self.assertEqual(file_lines(self.layer("fake", "game.ini")), ["fps_limit = 30", "filter = nearest"])
        self.assertEqual(r["effective"][""]["filter"], "nearest")
        s, r = text_put("fake", lines_add(r["text"], "", "scale = x"))
        self.assertEqual(s, 400, r)

    def test_schema(self):
        s, r = jreq("GET", "/api/schema")
        self.assertEqual(s, 200)
        keys = {(e["section"], e["key"]): e for e in r["wine"]}
        for k in (("", "mode"), ("", "env"), ("", "reg"), ("keys", "stick"), ("keys", "f6"), ("labels.ru", "a")):
            self.assertIn(k, keys)
        self.assertTrue(keys[("", "reg")]["repeat"])
        self.assertFalse(r["start_select"])	# FIRMWARE=ogu has none
        self.assertTrue(r["env_presets"])
        if os.path.isfile(HOST_WINE):
            names = {(a["group"], a["name"]) for a in r["actions"]}
            self.assertLessEqual({("key", "esc"), ("mouse", "lbutton"), ("pad", "pad_a"), ("stick", "numpad")}, names)
    def export(self, folder):
        s, h, d = req("POST", "/api/recipe/%s/export" % folder)
        return s, dict(h), d

    def test_export(self):
        """POST export: the zip of a recipe for the SDK (stage 6)"""
        set_layer(self, "pirates", {"": {"mode": "1024x768", "modes": ["1280x960", "1600x1200"], "dlls": ""},
                                    "keys": {"select": "esc"}, "labels.ru": {"f4": "карта мира"}, "newsec": {"k": "v"}})
        info = {"gameId": "1234567", "name": "Pirates GOG", "playTasks": [
            {"isPrimary": True, "path": "Pirates!.exe", "type": "FileTask"}]}
        for n, data in (("goggame-1234567.info", json.dumps(info).encode()), ("cover.png", b"\x89PNG-cover"),
                        ("__redist/x.cab", b"c"), ("tmp/t", b"t")):
            os.makedirs(os.path.dirname(os.path.join(self.pirates, n)), exist_ok=True)
            touch(os.path.join(self.pirates, n), data)
        os.makedirs(os.path.join(LOGS, "pirates"), exist_ok=True)
        log = "bare_app: a launch\n\xff not utf-8\n".encode("latin-1")
        touch(os.path.join(LOGS, "pirates", "1.log"), log)
        before = card_rw_calls()
        pop = os.path.join(GAMES, "pop")
        try:
            s, h, d = self.export("pirates")
            self.assertEqual(s, 200, d[:300])
            self.assertEqual(h["Content-Type"], "application/zip")
            self.assertIn("recipe-pirates-ogu-test-", h["Content-Disposition"])
            z = zipfile.ZipFile(io.BytesIO(d))
            self.assertEqual(sorted(z.namelist()), sorted([
                "games/pirates/overlay/wine.ini", "games/pirates/cover.png", "games/pirates/README.md",
                "manifest.section", "needs.txt", "logs/1.log"]))
            ini = z.read("games/pirates/overlay/wine.ini").decode()
            self.assertRegex(ini.splitlines()[0], r"^; made on the device ogu-test \d{4}-\d\d-\d\d, from "
                             r"GOG 1234567 \(Pirates GOG\), with the player's changes$")
            # the effective values (as the page shows them), the recipe's comments kept
            s, r = jreq("GET", "/api/recipe/pirates")
            self.assertEqual(bw.ini_sections(bw.ini_parse(ini)), r["effective"])
            self.assertEqual(r["effective"][""]["modes"], ["1280x960", "1600x1200"])
            self.assertNotIn("dlls", r["effective"][""])
            self.assertEqual(r["effective"]["newsec"], {"k": "v"})
            base = open(os.path.join(self.pirates, "wine.ini")).read()
            comments = [l for l in base.splitlines() if l.startswith(";")]
            self.assertEqual([l for l in ini.splitlines()[1:] if l.startswith(";")], comments)
            self.assertEqual(z.read("games/pirates/cover.png"), b"\x89PNG-cover")
            self.assertEqual(z.read("logs/1.log"), log)
            self.assertEqual(z.read("needs.txt"), b"")
            sec = z.read("manifest.section").decode().splitlines()
            self.assertEqual(sec[0], "[pirates]")
            for line in ("detect = Pirates!.exe", "gog = 1234567", "source = lab/games/Sid Meier's Pirates!",
                         "exclude = goggame-*", "exclude = __redist", "exclude = tmp",
                         "overlay = games/pirates/overlay", "cover = games/pirates/cover.png"):
                self.assertIn(line, sec)
            self.assertNotIn("exclude = commonappdata", sec)
            readme = z.read("games/pirates/README.md").decode()
            self.assertTrue(readme.startswith("# Sid Meier's Pirates!\n"), readme)
            self.assertIn("GOG id 1234567", readme)
            # nothing written on the card for it
            self.assertEqual(card_rw_calls()[len(before):], [])
            # a game of a firmware recipe (pop: detect, gog of the manifest), no layer, no cover or log
            os.makedirs(pop, exist_ok=True)
            touch(os.path.join(pop, "POP.EXE"))
            touch(os.path.join(pop, "prince.bf"))
            touch(os.path.join(pop, "wine.ini"), b"; pop\nname = Prince\nexe = poplaunch.exe\n")
            with open(os.path.join(ENV["BARE_WEB_RUN"], "games.json")) as f:
                gj = json.load(f)
            gj["games"].append({"folder": "pop", "name": "Prince", "kind": "wine", "key": "0000f0f0", "dir": pop})
            with open(os.path.join(ENV["BARE_WEB_RUN"], "games.json"), "w") as f:
                json.dump(gj, f)
            s, h, d = self.export("pop")
            self.assertEqual(s, 200, d[:300])
            z = zipfile.ZipFile(io.BytesIO(d))
            self.assertEqual(sorted(z.namelist()), ["games/pop/README.md", "games/pop/overlay/wine.ini",
                                                    "manifest.section", "needs.txt"])
            ini = z.read("games/pop/overlay/wine.ini").decode()
            self.assertEqual(ini.splitlines()[1:], ["; pop", "name = Prince", "exe = poplaunch.exe"])
            self.assertIn("the firmware's recipe [pop]", ini.splitlines()[0])
            self.assertNotIn("player's changes", ini.splitlines()[0])
            sec = z.read("manifest.section").decode().splitlines()
            self.assertIn("detect = POP.EXE | prince.bf", sec)
            self.assertFalse([l for l in sec if l.startswith(("gog", "exclude", "cover"))], sec)
            # a game.ini game: its game.ini; bare_app's own games and none: refused
            s, h, d = self.export("fake")
            self.assertEqual(s, 200, d[:300])
            self.assertIn("games/fake/overlay/game.ini", zipfile.ZipFile(io.BytesIO(d)).namelist())
            self.assertEqual(self.export("homm3")[0], 400)
            self.assertEqual(self.export("nothere")[0], 404)
            self.assertEqual(self.export("..")[0], 400)
            self.assertEqual(req("GET", "/api/recipe/pirates/export")[0], 404)	# no GET
            self.assertEqual(req("POST", "/api/recipe/pirates/export", page=False)[0], 403)
        finally:
            for n in ("goggame-1234567.info", "cover.png"):
                os.remove(os.path.join(self.pirates, n))
            for n in ("__redist", "tmp"):
                shutil.rmtree(os.path.join(self.pirates, n))
            shutil.rmtree(pop, True)
            os.remove(os.path.join(LOGS, "pirates", "1.log"))

    def test_merge_text(self):
        """the effective ini as text: the same values as ini_merge(), the game's lines kept"""
        base = ("; top\nname = G\nreg = A=1\n; between\nreg = B=2\nmode = 800x600 ; inline\nMode = 640x480\n"
                "dlls = d3d9\n\n[keys]\n; k\na = esc\nb = enter\n[Labels]\na = x\n")
        layers = [
            [],
            [("", "mode", "1024x768")],
            [("", "MODE", "1024x768"), ("", "reg", "C=3"), ("", "reg", "D=4")],
            [("", "reg", ""), ("", "dlls", "")],
            [("", "gamma", "1.2"), ("keys", "A", "lbutton"), ("keys", "x", "f1"), ("labels", "b", "y")],
            [("new", "k", "v"), ("", "saves", "S"), ("keys", "b", "")],
            [("", "mode", "1"), ("", "mode", "2"), ("", "modes", "1280x960")],
            [("", "nothere", "")],
        ]
        for layer in layers:
            with self.subTest(layer=layer):
                text = bw.merge_text(base, layer)
                want = bw.ini_sections(bw.ini_merge(bw.ini_parse(base), layer))
                self.assertEqual(bw.ini_sections(bw.ini_parse(text)), want, text)
                # a key the layer sets: one line of it (the base's others dropped)
                keys = [(e[0].lower(), e[1].lower()) for e in bw.ini_parse(text)]
                for sec, k, v in layer:
                    if v and not bw.is_list(sec, k):
                        self.assertEqual(keys.count((sec.lower(), k.lower())), 1, text)
                self.assertEqual([l for l in text.splitlines() if l.startswith(";")], ["; top", "; between", "; k"])
        # a base without top lines
        text = bw.merge_text("[keys]\na = b\n", [("", "mode", "1024x768")])
        self.assertEqual(bw.ini_sections(bw.ini_parse(text)), {"": {"mode": "1024x768"}, "keys": {"a": "b"}})

# ---- the recipe as a text: the File tab (docs/ui-polish-plan.md C5) --------------

INI_TOOL_C = r"""
#include <stdio.h>
#include <string.h>
#include "ini.h"
#include "ini_layer.h"
static bool pr(const char *s, const char *k, const char *v, void *ud)
{
	(void)ud;
	printf("%s\t%s\t%s\n", s, k, v);
	return true;
}
int main(int argc, char **argv)
{
	enum ini_layer_state st;
	char err[256];
	int rc;

	if (argc == 3 && !strcmp(argv[1], "read"))
		return ini_read(argv[2], pr, NULL) < 0;
	if (argc != 5 || strcmp(argv[1], "merge"))
		return 1;
	rc = ini_layer_read(argv[2], argv[3], argv[4], pr, NULL, &st, err, sizeof(err));
	if (st == INI_LAYER_BROKEN)
		fprintf(stderr, "broken: %s\n", err);
	return rc < 0 ? 2 : st == INI_LAYER_BROKEN ? 3 : 0;
}
"""
_INI_TOOL = []


def ini_tool():
    """bare_app's own ini.c and ini_layer.c built for the PC (a program of this
    test: "read FILE", "merge BASE LAYER OUT"); None without them or a compiler"""
    if _INI_TOOL:
        return _INI_TOOL[0]
    src = os.path.join(BARE_APP_SRC, "src", "games")
    d = os.path.join(TOP, "ini-tool")
    out = os.path.join(d, "ini-tool")
    tool = None
    if os.path.isfile(os.path.join(src, "ini_layer.c")) and shutil.which("cc"):
        os.makedirs(os.path.join(d, "core"), exist_ok=True)
        with open(os.path.join(d, "core", "log.h"), "w") as f:
            f.write("#include <stdio.h>\n#define LOGW(tag, ...) (fprintf(stderr, __VA_ARGS__), fputc('\\n', stderr))\n")
        with open(os.path.join(d, "main.c"), "w") as f:
            f.write(INI_TOOL_C)
        r = subprocess.run(["cc", "-std=gnu11", "-O1", "-I", d, "-I", src, "-o", out, os.path.join(d, "main.c"),
                            os.path.join(src, "ini.c"), os.path.join(src, "ini_layer.c")],
                           capture_output=True, text=True)
        tool = out if r.returncode == 0 else None
        if r.returncode:
            sys.stderr.write("ini tool not built: %s\n" % r.stderr)
    _INI_TOOL.append(tool)
    return tool


def tool_entries(out):
    return [tuple((l.split("\t", 2) + ["", ""])[:3]) for l in out.split("\n") if l]	# C's lines, not splitlines()


def meaning(entries):
    """what the game gets of ini entries (not the server's code): a key's
    last value, a list's (reg, modes, saves, needs at the top) values that are
    not empty in order; sections and keys in any case, but the keys of [env]
    as spelled (native.c makes the variable's name of them)"""
    out = {}
    for s, k, v in entries:
        key = (s.lower(), k if s.lower() == "env" else k.lower())
        if not s and k.lower() in ("reg", "modes", "saves", "needs"):
            if v:
                out[key] = out.get(key, ()) + (v,)
        else:
            out[key] = v
    return out


def read_meaning(text):
    """the text read by bare_app's ini_read() (the tool), else by the server's parser"""
    tool = ini_tool()
    if not tool:
        return meaning(bw.ini_parse(text))
    p = os.path.join(TOP, "ini-tool", "text.ini")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    r = subprocess.run([tool, "read", p], capture_output=True, text=True)
    return meaning(tool_entries(r.stdout))


def effective_meaning(base, layer):
    """what bare_app makes of the game's ini and the layer (ini_layer.c through
    the tool; else the server's merge): the effective file read back"""
    tool = ini_tool()
    if not tool:
        with open(base, encoding="utf-8") as f:
            b = bw.ini_parse(f.read())
        if not os.path.exists(layer):
            return meaning(b)
        with open(layer, encoding="utf-8") as f:
            return meaning(bw.ini_merge(b, bw.ini_parse(f.read(), strict=True)))
    out = os.path.join(TOP, "ini-tool", "effective.ini")
    r = subprocess.run([tool, "merge", base, layer if os.path.exists(layer) else os.path.join(TOP, "nothere"), out],
                       capture_output=True, text=True)
    assert r.returncode == 0, (r.returncode, r.stderr)
    return meaning(tool_entries(r.stdout))


def text_put(folder, text, ctype="text/plain; charset=utf-8"):
    body = text if isinstance(text, bytes) else text.encode()
    s, h, d = req("PUT", "/api/recipe/%s/text" % folder, body, {"Content-Type": ctype})
    return s, json.loads(d)


def set_layer(test, folder, sections):
    """a layer made as the page makes it, through the recipe's text: each key of
    sections ({section: {key: value}}) given that value (a list: its lines; ""
    or []: its lines gone), saved by PUT text; the answer"""
    text = jreq("GET", "/api/recipe/" + folder)[1]["text"]
    for sec, keys in sections.items():
        for key, v in keys.items():
            if isinstance(v, list) or v == "":
                text = lines_drop(text, sec, key)
                for x in v if isinstance(v, list) else []:
                    text = lines_add(text, sec, "%s = %s" % (key, x))
            elif any(_is_key(l.strip(), key) for l in _section_lines(text, sec)):
                text = lines_set(text, sec, key, v)
            else:
                text = lines_add(text, sec, "%s = %s" % (key, v))
    s, r = text_put(folder, text)
    test.assertEqual((s, r.get("unchanged")), (200, False), r)
    return r


def _section_lines(text, sec):
    out, cur = [], ""
    for l in text.split("\n"):
        if l.strip().startswith("["):
            cur = _sec_of(l.strip())
        elif cur == sec:
            out.append(l)
    return out


def _sec_of(t):
    return t[1:t.find("]")].strip().lower() if "]" in t else t[1:].strip().lower()


def _is_key(t, key):
    return "=" in t and not t.startswith((";", "#")) and t.partition("=")[0].strip().lower() == key


def lines_set(text, sec, key, value):
    """the first line of key in sec given value (key = value)"""
    out, cur, done = [], "", False
    for l in text.split("\n"):
        t = l.strip()
        if t.startswith("["):
            cur = _sec_of(t)
        elif not done and cur == sec and _is_key(t, key):
            l, done = "%s = %s" % (key, value), True
        out.append(l)
    assert done, (sec, key)
    return "\n".join(out)


def lines_drop(text, sec, key, nth=None):
    """the lines of key in sec dropped (nth: only that one of them, from 0)"""
    out, cur, i = [], "", 0
    for l in text.split("\n"):
        t = l.strip()
        if t.startswith("["):
            cur = _sec_of(t)
        elif cur == sec and _is_key(t, key):
            i += 1
            if nth is None or nth == i - 1:
                continue
        out.append(l)
    return "\n".join(out)


def lines_add(text, sec, line):
    """line at the end of section sec ("" the top: before the first section)"""
    ls = text.split("\n")
    starts = [i for i, l in enumerate(ls) if l.strip().startswith("[")]
    if not sec:
        at = starts[0] if starts else len(ls)
    else:
        mine = [i for i in starts if _sec_of(ls[i].strip()) == sec]
        if not mine:
            return text.rstrip("\n") + "\n[%s]\n%s\n" % (sec, line)
        nxt = [i for i in starts if i > mine[0]]
        at = nxt[0] if nxt else len(ls)
    while at > 0 and not ls[at - 1].strip():
        at -= 1
    return "\n".join(ls[:at] + [line] + ls[at:])


def list_lines(text, key):
    """the lines of a list key at the top (before the first section)"""
    out = []
    for l in text.split("\n"):
        if l.strip().startswith("["):
            break
        if _is_key(l.strip(), key):
            out.append(l)
    return out


def lines_swap(text, key, i, j):
    ls = text.split("\n")
    mine = list_lines(text, key)
    idx = [n for n, l in enumerate(ls) if l in mine]
    ls[idx[i]], ls[idx[j]] = ls[idx[j]], ls[idx[i]]
    return "\n".join(ls)


# the Windows game of the File tab's tests: bare_app's own wine.ini with lists
# of more than one line (reg, modes, saves) and a writable
TEXT_EXTRA = ("reg = HKLM\\Software\\Test\\One=1\nreg = HKLM\\Software\\Test\\Two=2\n"
              "reg = HKLM\\Software\\Test\\Three=3\nmodes = 1600x1200\nsaves = Saved Games/pirates\n"
              "writable = save\n")


class TextTest(unittest.TestCase):
    """the File tab: the recipe saved as its whole text (PUT /api/recipe/F/text):
    the layer is its difference from the game's ini; what bare_app makes of it
    (ini_layer.c built here, else the server's merge) is what the text says"""

    def setUp(self):
        for d in (os.path.join(GAMES, "recipes"), os.path.join(ENV["BARE_WEB_RUN"], "ini")):
            if os.path.isdir(d):
                shutil.rmtree(d)
        self.dir = os.path.join(GAMES, "txt")
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini"), encoding="utf-8") as f:
            base = f.read()
        at = base.index("\n[keys]")
        self.base_text = base[:at] + "\n" + TEXT_EXTRA + base[at:]
        with open(os.path.join(self.dir, "wine.ini"), "w", encoding="utf-8") as f:
            f.write(self.base_text)
        self.ndir = os.path.join(GAMES, "txtn")
        os.makedirs(self.ndir, exist_ok=True)
        self.nbase_text = ("; a game of its own engine\nname = Native\nexe = native\nneeds = a.pak\nneeds = b.pak\n"
                           "fps_limit = 60\n[labels]\na = jump\nb = fire\n")
        with open(os.path.join(self.ndir, "game.ini"), "w", encoding="utf-8") as f:
            f.write(self.nbase_text)
        self.state()
        run = ENV["BARE_WEB_RUN"]
        BARE_APP.games = {
            "txt": (os.path.join(self.dir, "wine.ini"), self.layer(), os.path.join(run, "ini", "txt.ini")),
            "txtn": (os.path.join(self.ndir, "game.ini"), self.layer("txtn", "game.ini"),
                     os.path.join(run, "ini", "txtn.game.ini"))}
        del BARE_APP.lines[:]
        p = os.path.join(run, "state.json")
        if os.path.exists(p):
            os.remove(p)

    def state(self, running=None, extra=()):
        with open(os.path.join(ENV["BARE_WEB_RUN"], "games.json"), "w") as f:
            json.dump({"version": 1, "pid": os.getpid(), "running": running, "games": [
                {"folder": "txt", "name": "Text game", "kind": "wine", "key": "00007e47", "dir": self.dir,
                 "available": True, "storage": []},
                {"folder": "txtn", "name": "Native", "kind": "native", "key": "0000ea71", "dir": self.ndir,
                 "available": True, "storage": []},
                {"folder": "homm3", "name": "Heroes", "kind": "homm3", "key": "fef6251f",
                 "dir": os.path.join(GAMES, "heroes3"), "available": True, "storage": []}] + list(extra)}, f)

    def layer(self, folder="txt", ini="wine.ini"):
        return os.path.join(GAMES, "recipes", folder, ini)

    def base(self, folder="txt"):
        return os.path.join(self.dir, "wine.ini") if folder == "txt" else os.path.join(self.ndir, "game.ini")

    def text(self, folder="txt"):
        s, r = jreq("GET", "/api/recipe/" + folder)
        self.assertEqual(s, 200, r)
        return r["text"]

    def layer_state(self):
        try:
            with open(self.layer(), "rb") as f:
                return f.read(), os.stat(self.layer()).st_mtime_ns
        except FileNotFoundError:
            return None

    def saved_as_text(self, folder, text):
        """after a save: what bare_app makes of it (ini_layer.c), the page anew,
        its sections ("Мои правки"), the export: all of them what the text says"""
        ini = "wine.ini" if folder == "txt" else "game.ini"
        want = read_meaning(text)
        self.assertEqual(effective_meaning(self.base(folder), self.layer(folder, ini)), want)
        s, r = jreq("GET", "/api/recipe/" + folder)
        self.assertEqual(read_meaning(r["text"]), want)	# read again: the same
        # "Мои правки": the layer the page shows is the file's; the effective ini the server shows
        lay = self.layer(folder, ini)
        if os.path.exists(lay):
            with open(lay, encoding="utf-8") as f:
                self.assertEqual(r["layer"], bw.ini_sections(bw.ini_parse(f.read())))
        else:
            self.assertIsNone(r["layer"])
        eff = {}
        for (s_, k), v in want.items():	# the server's sections: keys in lower case, [env]'s as spelled
            eff.setdefault(s_, {})[k] = list(v) if isinstance(v, tuple) else v
        shown = {}
        for s_, keys in r["effective"].items():
            for k, v in keys.items():
                if v != []:
                    shown.setdefault(s_, {})[k] = v
        self.assertEqual(shown, eff)
        # the export: its ini is what the text says
        s, h, d = req("POST", "/api/recipe/%s/export" % folder)
        self.assertEqual(s, 200, d)
        with zipfile.ZipFile(io.BytesIO(d)) as z:
            self.assertEqual(read_meaning(z.read("games/%s/overlay/%s" % (folder, ini)).decode()), want)
        return r

    # the edits of the matrix: (name, change of the text, what comes: "ok",
    # "unchanged", or (status, the line of the error or None, a piece of its words))
    EDITS = [
        ("as it is", lambda t: t, "unchanged"),
        ("scalar", lambda t: lines_set(t, "", "mode", "1024x768"), "ok"),
        ("scalar, other case", lambda t: lines_set(t, "", "mode", "1024x768").replace(
            "mode = 1024x768", "MODE = 1024x768"), "ok"),
        ("new key", lambda t: lines_add(t, "", "cursor = hidden"), "ok"),
        ("recipe's key dropped", lambda t: lines_drop(t, "", "locale"), "ok"),
        ("recipe's empty key dropped", lambda t: lines_drop(t, "", "args"), "ok"),
        ("reg added", lambda t: lines_add(t, "", "reg = HKLM\\Software\\Test\\Four=4"), "ok"),
        ("reg one dropped", lambda t: lines_drop(t, "", "reg", 1), "ok"),
        ("reg all dropped", lambda t: lines_drop(t, "", "reg"), "ok"),
        ("reg reordered", lambda t: lines_swap(t, "reg", 0, 1), "ok"),
        ("modes added", lambda t: lines_add(t, "", "modes = 1920x1080"), "ok"),
        ("modes reordered", lambda t: lines_swap(t, "modes", 0, 1), "ok"),
        ("saves one dropped", lambda t: lines_drop(t, "", "saves", 0), "ok"),
        ("env item dropped", lambda t: lines_set(t, "", "env", "BOX64_DYNAREC_BIGBLOCK=3 WINE_FAST_MUTEX=1"), "ok"),
        ("dlls changed", lambda t: lines_set(t, "", "dlls", "msvcp71=n,b"), "ok"),
        ("writable item added", lambda t: lines_set(t, "", "writable", "save, options.ini"), "ok"),
        ("[keys] changed", lambda t: lines_set(t, "keys", "a", "ctrl+s"), "ok"),
        ("[keys] dropped", lambda t: lines_drop(t, "keys", "b"), "ok"),
        ("[keys] added", lambda t: lines_add(t, "keys", "up = w"), "ok"),
        ("[labels] changed", lambda t: lines_set(t, "labels", "a", "fire"), "ok"),
        ("[labels.ru] dropped", lambda t: lines_drop(t, "labels.ru", "f4"), "ok"),
        ("[labels.ru] added", lambda t: lines_add(t, "labels.ru", "start = пуск"), "ok"),
        ("new section", lambda t: lines_add(t, "newsec", "k = v"), "ok"),
        ("comment added", lambda t: lines_add(t, "", "; my own note"), "unchanged"),
        ("unknown key", lambda t: lines_add(t, "", "newthing = 1"), "ok"),
        ("not a line", lambda t: lines_add(t, "keys", "this is not ini"), (400, "this is not ini", "нет «=»")),
        ("section without ]", lambda t: lines_add(t, "", "[keys"), (400, "[keys", "раздел")),
        ("key twice", lambda t: lines_add(t, "", "mode = 640x480"), (400, "mode = 640x480", "уже есть")),
        ("[keys] key twice", lambda t: lines_add(t, "keys", "a = esc"), (400, "a = esc", "уже есть")),
        ("bad value", lambda t: lines_set(t, "", "mode", "big"), (400, "mode = big", "mode")),
        ("bad key name", lambda t: lines_add(t, "", "bad key = 1"), (400, "bad key = 1", "имя ключа")),
        ("empty value", lambda t: lines_set(t, "", "locale", ""), (400, "locale = ", "нет значения")),
        ("comment in value", lambda t: lines_set(t, "keys", "a", ";esc"), (400, "a = ;esc", "комментарий")),
        ("exe dropped", lambda t: lines_drop(t, "", "exe"), (400, None, "exe")),
        ("empty text", lambda t: "", (400, None, "пуст")),
        ("comments only", lambda t: "; nothing\n\n", (400, None, "пуст")),
    ]
    # the values' checks (value_problem(): what the forms checked before the text did)
    EDITS += [
        ("fps_limit too big", lambda t: lines_set(t, "", "fps_limit", "500"), (400, "fps_limit = 500", "fps_limit")),
        ("scale not one of its values", lambda t: lines_set(t, "", "scale", "zoom"), (400, "scale = zoom", "scale")),
        ("reg without KEY\\NAME", lambda t: lines_add(t, "", "reg = noslash=1"), (400, "reg = noslash=1", "reg")),
        ("fps_limit none", lambda t: lines_set(t, "", "fps_limit", "none"), "ok"),
        ("[keys] kp+ and ctrl+s", lambda t: lines_set(lines_set(t, "keys", "l1", "kp+"), "keys", "f2", "ctrl+s"), "ok"),
    ]
    if os.path.isfile(HOST_WINE):	# the actions of [keys] are bare_app_wine's (--actions)
        EDITS += [
            ("not a key", lambda t: lines_set(t, "keys", "a", "nokey"), (400, "a = nokey", "клавиша")),
            ("dpad not a mode of it", lambda t: lines_set(t, "keys", "dpad", "numpad"), (400, "dpad = numpad", "dpad")),
            ("five keys together", lambda t: lines_set(t, "keys", "a", "a+b+c+d+e"), (400, "a = a+b+c+d+e", "клавиша")),
        ]

    # the layer before: none, changes (one key only the layer has), drops
    LAYERS = {
        "none": None,
        "changes": {"": {"mode": "640x480", "gamma": "1.1", "reg": ["HKLM\\Software\\Test\\Only=9"]},
                    "keys": {"a": "esc"}, "labels.ru": {"select": "меню"}},
        "drops": {"": {"locale": "", "saves": []}, "keys": {"f4": ""}, "labels": {"f4": ""}},
    }

    def test_matrix(self):
        for lname, lay in self.LAYERS.items():
            for name, change, want in self.EDITS:
                with self.subTest(layer=lname, edit=name):
                    self.setUp()
                    if lay:
                        set_layer(self, "txt", lay)
                    before = self.layer_state()
                    try:
                        text = change(self.text())
                    except (AssertionError, IndexError):
                        continue	# that key is not in this layer's text (dropped by it)
                    if text == self.text() and want == "ok":
                        want = "unchanged"	# this layer made that change already
                    del BARE_APP.lines[:]
                    time.sleep(0.01)
                    s, r = text_put("txt", text)
                    if want == "unchanged":
                        self.assertEqual((s, r.get("unchanged")), (200, True), r)
                        self.assertEqual(self.layer_state(), before)	# not even written again
                        self.assertEqual(BARE_APP.lines, [])
                        self.assertEqual(r["comments_dropped"], "; my own note" in text)
                        continue
                    if want == "ok":
                        self.assertEqual((s, r.get("unchanged")), (200, False), r)
                        self.assertIn("reload txt", BARE_APP.lines)
                        self.saved_as_text("txt", text)
                        # the layer: only what differs from the game's ini
                        base = meaning(bw.ini_parse(self.base_text))
                        if os.path.exists(self.layer()):
                            with open(self.layer(), encoding="utf-8") as f:
                                lay_ents = bw.ini_parse(f.read())
                            for sec, k, v in lay_ents:
                                if not bw.is_list(sec, k):
                                    self.assertNotEqual(base.get((sec.lower(), k.lower())), v or None, (sec, k, v))
                        if name == "unknown key":
                            self.assertTrue(any("newthing" in w["text"] and w["line"] for w in r["warnings"]), r)
                        # the reset: the game's ini as it is, the text too
                        s, r = jreq("DELETE", "/api/recipe/txt/layer")
                        self.assertEqual(s, 200, r)
                        self.assertEqual(self.text(), self.base_text)
                        continue
                    status, line, words = want
                    self.assertEqual(s, status, r)
                    self.assertIn(words, r["error"])
                    if line is not None:
                        ls = text.split("\n")
                        n = len(ls) - ls[::-1].index(line)	# the last line of it: the new one
                        self.assertIn(n, [e["line"] for e in r["errors"]], r["errors"])
                        self.assertIn("строка %d" % n, r["error"])
                    self.assertEqual(self.layer_state(), before)	# nothing written
                    self.assertEqual(BARE_APP.lines, [])

    def test_layer_only_key_dropped(self):
        """a key only the layer had, gone from the text: gone from the layer"""
        set_layer(self, "txt", self.LAYERS["changes"])
        text = lines_drop(lines_drop(self.text(), "", "gamma"), "labels.ru", "select")
        self.assertNotIn(("", "gamma"), read_meaning(text))
        s, r = text_put("txt", text)
        self.assertEqual(s, 200, r)
        with open(self.layer(), encoding="utf-8") as f:
            lay = f.read()
        self.assertNotIn("gamma", lay)
        self.assertNotIn("select", lay)
        self.saved_as_text("txt", text)

    def test_line_ends_and_bom(self):
        """Windows' Notepad: CRLF and a BOM; a lone CR too"""
        text = lines_set(self.text(), "", "mode", "1024x768")
        for body in (b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode(), text.replace("\n", "\r").encode()):
            with self.subTest(body=body[:5]):
                self.setUp()
                s, r = text_put("txt", body)
                self.assertEqual((s, r.get("unchanged")), (200, False), r)
                with open(self.layer(), "rb") as f:
                    self.assertNotIn(b"\r", f.read())
                self.saved_as_text("txt", text)
        # the text as it is in CRLF with a BOM: unchanged
        self.setUp()
        s, r = text_put("txt", b"\xef\xbb\xbf" + self.base_text.replace("\n", "\r\n").encode())
        self.assertEqual((s, r.get("unchanged")), (200, True), r)
        self.assertIsNone(self.layer_state())

    def test_not_utf8_and_too_big(self):
        text = lines_set(self.text(), "labels.ru", "a", "клик мышью")
        n = text.split("\n").index("a = клик мышью") + 1
        body = b"\n".join(l.encode("cp1251") if l == "a = клик мышью" else l.encode()
                           for l in text.split("\n"))
        s, r = text_put("txt", body)
        self.assertEqual(s, 400, r)
        self.assertIn("строка %d" % n, r["error"])
        self.assertIn("UTF-8", r["error"])
        # a text over 256 KB: refused by its Content-Length, before its body
        with socket.create_connection(("127.0.0.1", PORT), timeout=10) as so:
            so.sendall(b"PUT /api/recipe/txt/text HTTP/1.1\r\n" + HOSTB +
                       b"Content-Type: text/plain\r\nContent-Length: %d\r\n\r\n" % ((256 << 10) + 1))
            answer = b""
            while True:	# the answer whole: the server closes after it
                b = so.recv(4096)
                if not b:
                    break
                answer += b
            answer = answer.decode()
        self.assertTrue(answer.startswith("HTTP/1.1 413"), answer)
        self.assertIn("256", answer)
        # just within: read, refused by its lines
        s, r = text_put("txt", (";" + "x" * 900 + "\n") * 280)
        self.assertEqual(s, 400, r)
        self.assertIsNone(self.layer_state())

    def test_while_the_game_runs(self):
        """saved, in effect from the next start"""
        self.state(running={"folder": "txt", "key": "00007e47", "pid": os.getpid()})
        text = lines_set(self.text(), "", "mode", "1024x768")
        s, r = text_put("txt", text)
        self.assertEqual((s, r["running"]), (200, True), r)
        self.saved_as_text("txt", text)

    def test_native_and_built_in(self):
        t = self.text("txtn")
        self.assertEqual(t, self.nbase_text)
        self.assertEqual(text_put("txtn", t)[1].get("unchanged"), True)
        for change in (lambda x: lines_set(x, "", "fps_limit", "30"), lambda x: lines_add(x, "", "needs = c.pak"),
                       lambda x: lines_drop(x, "", "needs", 0), lambda x: lines_drop(x, "labels", "a"),
                       lambda x: lines_add(x, "labels.ru", "a = прыжок")):
            with self.subTest(text=change(t)):
                self.setUp()
                s, r = text_put("txtn", change(t))
                self.assertEqual((s, r.get("unchanged")), (200, False), r)
                self.saved_as_text("txtn", change(t))
        # bare_app's own game: no file of a recipe, no text
        s, r = jreq("GET", "/api/recipe/homm3")
        self.assertNotIn("text", r)
        self.assertEqual(text_put("homm3", "name = x\n")[0], 400)
        self.assertEqual(text_put("nothere", "name = x\n")[0], 404)
        self.assertEqual(text_put("..", "name = x\n")[0], 400)
        self.assertEqual(req("PUT", "/api/recipe/txt/text", b"name = x\n", {"Content-Type": "text/plain"},
                             page=False)[0], 403)

    def test_broken_layer_kept_when_unchanged(self):
        """a layer bare_app does not take: the text is the game's ini, and saving
        it unchanged writes nothing (the reset or a change replaces it)"""
        os.makedirs(os.path.dirname(self.layer()))
        with open(self.layer(), "w") as f:
            f.write("not a layer\n")
        s, r = jreq("GET", "/api/recipe/txt")
        self.assertEqual(r["text"], self.base_text)
        self.assertTrue(r["layer_problem"])
        s, r = text_put("txt", r["text"])
        self.assertEqual((s, r.get("unchanged")), (200, True), r)
        with open(self.layer()) as f:
            self.assertEqual(f.read(), "not a layer\n")
        s, r = text_put("txt", lines_set(self.base_text, "", "mode", "1024x768"))
        self.assertEqual(s, 200, r)
        self.assertEqual(file_lines(self.layer()), ["mode = 1024x768"])

    def test_every_recipe_of_the_sdk(self):
        """round trip over every recipe of the repository: its text as the page
        shows it saved unchanged writes nothing; changed (a key of it dropped, a
        key added, a list reordered), what bare_app makes of the layer is the
        text; the reset gives the recipe back"""
        files = sorted(set(
            [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(SDK, "games")) for f in fs
             if f in ("wine.ini", "game.ini")] + [os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini")]))
        self.assertGreater(len(files), 30)
        extra = []
        for i, p in enumerate(files):
            d = os.path.join(GAMES, "rt%02d" % i)
            os.makedirs(d, exist_ok=True)
            shutil.copy(p, os.path.join(d, os.path.basename(p)))	# a copy: the SDK's never written
            extra.append({"folder": "rt%02d" % i, "name": p, "kind": "native" if p.endswith("game.ini") else "wine",
                          "key": "%08x" % i, "dir": d, "available": True, "storage": []})
        self.state(extra=extra)
        try:
            for i, p in enumerate(files):
                folder, ini = "rt%02d" % i, os.path.basename(p)
                base = os.path.join(GAMES, folder, ini)
                layer = self.layer(folder, ini)
                with self.subTest(recipe=os.path.relpath(p, SDK)):
                    with open(p, encoding="utf-8") as f:
                        src = f.read()
                    t = self.text(folder)
                    self.assertEqual(t.rstrip("\n"), src.rstrip("\n"))
                    s, r = text_put(folder, t)
                    self.assertEqual((s, r.get("unchanged")), (200, True), r)
                    self.assertFalse(os.path.exists(layer))
                    ents = bw.ini_parse(src)
                    scalars = [(s_, k) for s_, k, v in ents if v and not bw.is_list(s_, k)
                               and k.lower() not in ("name", "exe")]
                    changed = t
                    if scalars:	# a key of the recipe dropped
                        changed = lines_drop(changed, scalars[-1][0].lower(), scalars[-1][1].lower())
                    changed = lines_add(changed, "", "x_test = 1")
                    if ini == "game.ini":	# a variable of [env]: its name as spelled
                        changed = lines_add(changed, "env", "X_Test_Var = 1")
                    for key in ("reg", "modes", "saves", "needs"):
                        if len(list_lines(changed, key)) >= 2:
                            changed = lines_swap(changed, key, 0, 1)
                    s, r = text_put(folder, changed)
                    self.assertEqual((s, r.get("unchanged")), (200, False), r)
                    self.assertEqual(effective_meaning(base, layer), read_meaning(changed))
                    self.assertEqual(read_meaning(self.text(folder)), read_meaning(changed))
                    jreq("DELETE", "/api/recipe/%s/layer" % folder)
                    self.assertEqual(self.text(folder).rstrip("\n"), src.rstrip("\n"))
                    # a key of [env] spelled otherwise: the game gets that name, the
                    # text read back saved as it is changes nothing
                    envs = [k for s_, k, _ in ents if s_.lower() == "env"]
                    if envs:
                        k0 = envs[0]
                        k1 = k0.lower() if k0 != k0.lower() else k0.upper()
                        line = next(l for l in t.split("\n") if bw.cstrip(l).partition("=")[0].strip() == k0)
                        renamed = t.replace(line, line.replace(k0, k1, 1), 1)
                        s, r = text_put(folder, renamed)
                        self.assertEqual((s, r.get("unchanged")), (200, False), r)
                        self.assertEqual(effective_meaning(base, layer), read_meaning(renamed))
                        self.assertIn(("env", k1), effective_meaning(base, layer))
                        s, r = text_put(folder, self.text(folder))
                        self.assertEqual((s, r.get("unchanged")), (200, True), r)
                        self.assertEqual(effective_meaning(base, layer), read_meaning(renamed))
                        jreq("DELETE", "/api/recipe/%s/layer" % folder)
        finally:
            for i in range(len(files)):
                shutil.rmtree(os.path.join(GAMES, "rt%02d" % i), ignore_errors=True)
            self.state()


    # ---- review 1: the version of the layer, [env]'s spelling, the C readers' blanks

    def version(self, folder="txt"):
        return jreq("GET", "/api/recipe/" + folder)[1]["layer_version"]

    def put_v(self, what, folder, body, v):
        """a change of the layer from a page that read version v: "text" (the
        whole text), "reset" (DELETE)"""
        h = {"X-Layer-Version": v}
        if what == "text":
            h["Content-Type"] = "text/plain; charset=utf-8"
            s, _, d = req("PUT", "/api/recipe/%s/text" % folder, body.encode(), h)
        else:
            s, _, d = req("DELETE", "/api/recipe/%s/layer" % folder, None, h)
        return s, json.loads(d)

    def test_version_conflicts(self):
        """no save drops a change saved after the page read the recipe: the
        layer's version read is named; another one now is 409, nothing written;
        the same request again with the version of now goes through"""
        cases = [
            # (the page's save, what another page saved meanwhile)
            ("text", "text"), ("reset", "text"), ("text", "reset"), ("reset", "reset"),
        ]
        for mine, theirs in cases:
            with self.subTest(mine=mine, theirs=theirs):
                self.setUp()
                if theirs == "reset":	# a layer there to reset
                    set_layer(self, "txt", {"": {"gamma": "1.2"}})
                v0 = self.version()
                text0 = self.text()
                # the other page: its change saved
                if theirs == "text":
                    s, r = self.put_v("text", "txt", lines_set(text0, "", "locale", "en_US"), v0)
                else:
                    s, r = self.put_v("reset", "txt", None, v0)
                self.assertEqual(s, 200, r)
                v1 = r["layer_version"]
                self.assertNotEqual(v1, v0)
                with open(self.layer(), "rb") if os.path.exists(self.layer()) else io.BytesIO(b"") as f:
                    theirs_layer = f.read()
                # this page, from what it read before: refused, nothing written
                body = {"text": lines_set(text0, "", "mode", "1024x768"), "reset": None}[mine]
                del BARE_APP.lines[:]
                s, r = self.put_v(mine, "txt", body, v0)
                self.assertEqual((s, r.get("code")), (409, "changed"), r)
                self.assertEqual(r["layer_version"], v1)
                self.assertIn("изменился", r["error"])
                with open(self.layer(), "rb") if os.path.exists(self.layer()) else io.BytesIO(b"") as f:
                    self.assertEqual(f.read(), theirs_layer)
                self.assertEqual(BARE_APP.lines, [])
                # again with the version of now ("save over it"): through
                s, r = self.put_v(mine, "txt", body, v1)
                self.assertEqual(s, 200, r)
        # the reviewer's steps: the text read, another page's text scale = fill, the
        # old text with modes saved: 409, scale = fill kept
        self.setUp()
        v0, text0 = self.version(), self.text()
        self.assertEqual(self.put_v("text", "txt", lines_set(text0, "", "scale", "fill"), v0)[0], 200)
        s, r = self.put_v("text", "txt", lines_add(text0, "", "modes = 1920x1080"), v0)
        self.assertEqual(s, 409, r)
        self.assertEqual(effective_meaning(self.base(), self.layer())[("", "scale")], "fill")
        # no version at all: 428
        for what, body in (("text", text0), ("reset", None)):
            self.assertEqual(self.put_v(what, "txt", body, "")[0], 428, what)

    def test_env_spelling(self):
        """[env] of a game.ini: the variable is the key as spelled (native.c);
        the game gets exactly what the text says"""
        with open(os.path.join(self.ndir, "game.ini"), "a", encoding="utf-8") as f:
            f.write("[env]\nSE1_DATA_DIR = {dir}\nPAN_MESA_DEBUG = linear\n")
        lay = self.layer("txtn", "game.ini")
        t = self.text("txtn")
        cases = [
            ("a new variable", lines_add(t, "env", "SDL_RENDER_DRIVER = software")),
            ("one of the game's, another case", lines_set(t, "env", "se1_data_dir", "{dir}").replace(
                "se1_data_dir = {dir}", "Se1_Data_Dir = {dir}")),
            ("one of the game's, another case and value", lines_set(t, "env", "pan_mesa_debug", "trace").replace(
                "pan_mesa_debug = trace", "pan_mesa_DEBUG = trace")),
            ("the same, its value", lines_set(t, "env", "pan_mesa_debug", "trace").replace(
                "pan_mesa_debug = trace", "PAN_MESA_DEBUG = trace")),
        ]
        for name, text in cases:
            with self.subTest(name):
                self.setUp()
                with open(os.path.join(self.ndir, "game.ini"), "a", encoding="utf-8") as f:
                    f.write("[env]\nSE1_DATA_DIR = {dir}\nPAN_MESA_DEBUG = linear\n")
                s, r = text_put("txtn", text)
                self.assertEqual((s, r.get("unchanged")), (200, False), r)
                got = effective_meaning(self.base("txtn"), lay)
                self.assertEqual(got, read_meaning(text))
                envs = sorted(k for s_, k in got if s_ == "env")
                self.assertEqual(envs, sorted(k for s_, k in read_meaning(text) if s_ == "env"))
        # unchanged spelling and value: nothing written
        self.setUp()
        with open(os.path.join(self.ndir, "game.ini"), "a", encoding="utf-8") as f:
            f.write("[env]\nSE1_DATA_DIR = {dir}\n")
        self.assertEqual(text_put("txtn", self.text("txtn"))[1].get("unchanged"), True)
        # a variable only the layer has (added by the text), changed by the text again: its spelling kept
        s, r = text_put("txtn", lines_add(self.text("txtn"), "env", "SDL_RENDER_DRIVER = software"))
        self.assertEqual(s, 200, r)
        s, r = text_put("txtn", lines_set(self.text("txtn"), "env", "sdl_render_driver", "opengles2").replace(
            "sdl_render_driver = opengles2", "SDL_RENDER_DRIVER = opengles2"))
        self.assertEqual(s, 200, r)
        got = effective_meaning(self.base("txtn"), lay)
        self.assertEqual(got[("env", "SDL_RENDER_DRIVER")], "opengles2")
        self.assertNotIn(("env", "sdl_render_driver"), got)

    def test_c_blanks(self):
        """the readers' blanks are " \\t\\r\\n\\v\\f" (ini.c: fgets, isspace of the C
        locale): NBSP, U+2028, U+0085 are characters of a key or a value"""
        t = self.text()
        # inside a value: kept, and what the game gets is what the page shows after
        for name, ch in (("U+2028", " "), ("U+0085", "\u0085"), ("NBSP", " "),
                         ("U+2028 then ;", " ;")):	# no comment: U+2028 is no blank
            with self.subTest(name):
                self.setUp()
                text = lines_set(t, "labels.ru", "a", "клик" + ch + "мышью")
                s, r = text_put("txt", text)
                self.assertEqual((s, r.get("unchanged")), (200, False), r)
                got = effective_meaning(self.base(), self.layer())
                self.assertEqual(got[("labels.ru", "a")], "клик" + ch + "мышью")
                self.assertEqual(got, read_meaning(r["text"]))	# the page after the save
                self.assertEqual(got, read_meaning(text))
        # before a key: part of its name (no key the game knows): the line's error
        for name, line in (("NBSP before", " gamma = 1.2"), ("NBSP after the value", "mode = 1024x768 ")):
            with self.subTest(name):
                self.setUp()
                text = lines_drop(t, "", "mode") if "mode" in line else t
                text = lines_add(text, "", line)
                s, r = text_put("txt", text)
                self.assertEqual(s, 400, r)
                n = text.split("\n").index(line) + 1
                self.assertIn(n, [e["line"] for e in r["errors"]], r)
                self.assertIsNone(self.layer_state())
        # a value with a blank of Unicode at its end the readers keep: unchanged is
        # not taken for the game's value
        self.setUp()
        s, r = text_put("txt", lines_set(t, "labels", "a", "click "))
        self.assertEqual((s, r.get("unchanged")), (200, False), r)
        self.assertEqual(effective_meaning(self.base(), self.layer())[("labels", "a")], "click ")


    # ---- review 2: a key of [env] the text spelled otherwise than the game's ini

    def test_env_respelled(self):
        """the game's SDL_BAREAPP_GL_ASYNC written Sdl_bareapp_gl_async in the text,
        saved: the game gets Sdl_…; then whatever comes next keeps that name
        until the text or the reset says otherwise"""
        env = "[env]\nSDL_BAREAPP_GL_ASYNC = 1\nPAN_MESA_DEBUG = linear\n"
        lay = self.layer("txtn", "game.ini")

        def start():
            self.setUp()
            with open(os.path.join(self.ndir, "game.ini"), "a", encoding="utf-8") as f:
                f.write(env)
            text = lines_set(self.text("txtn"), "env", "sdl_bareapp_gl_async", "1").replace(
                "sdl_bareapp_gl_async = 1", "Sdl_bareapp_gl_async = 1")
            s, r = text_put("txtn", text)
            self.assertEqual((s, r.get("unchanged")), (200, False), r)
            self.assertEqual(effective_meaning(self.base("txtn"), lay), read_meaning(text))
            return text

        def game_gets():
            return {k: v for (s_, k), v in effective_meaning(self.base("txtn"), lay).items() if s_ == "env"}

        renamed = {"Sdl_bareapp_gl_async": "1", "PAN_MESA_DEBUG": "linear"}
        # read again: the text, the sections, "Мои правки" (the layer) say Sdl_…
        start()
        s, r = jreq("GET", "/api/recipe/txtn")
        self.assertIn("\nSdl_bareapp_gl_async = 1\n", r["text"])
        self.assertNotIn("SDL_BAREAPP_GL_ASYNC", r["text"])
        self.assertEqual(r["effective"]["env"], renamed)
        self.assertEqual(r["layer"], {"env": {"Sdl_bareapp_gl_async": "1"}})
        self.assertIn("Sdl_bareapp_gl_async", r["base"]["env"])	# "Мои правки" compares it under one name
        self.assertEqual(read_meaning(r["text"]), effective_meaning(self.base("txtn"), lay))
        # that text saved as it is: nothing changes, nothing written
        before = open(lay, "rb").read()
        s, r2 = text_put("txtn", r["text"])
        self.assertEqual((s, r2.get("unchanged")), (200, True), r2)
        self.assertEqual(open(lay, "rb").read(), before)
        self.assertEqual(game_gets(), renamed)
        # another change by the text: the name stays
        start()
        s, r = text_put("txtn", lines_set(self.text("txtn"), "", "fps_limit", "30"))
        self.assertEqual(s, 200, r)
        self.assertEqual(game_gets(), renamed)
        # the export: its game.ini says Sdl_…
        start()
        s, h, d = req("POST", "/api/recipe/txtn/export")
        with zipfile.ZipFile(io.BytesIO(d)) as z:
            ex = z.read("games/txtn/overlay/game.ini").decode()
        self.assertEqual({k: v for (s_, k), v in read_meaning(ex).items() if s_ == "env"}, renamed)
        # the reset: the game's name and text
        start()
        s, r = jreq("DELETE", "/api/recipe/txtn/layer")
        self.assertEqual(s, 200, r)
        self.assertIn("\nSDL_BAREAPP_GL_ASYNC = 1\n", r["text"])
        self.assertEqual(game_gets(), {"SDL_BAREAPP_GL_ASYNC": "1", "PAN_MESA_DEBUG": "linear"})
        # the text gives the old name back: the game's ini as it is, no layer
        text = start()
        s, r = text_put("txtn", text.replace("Sdl_bareapp_gl_async = 1", "SDL_BAREAPP_GL_ASYNC = 1"))
        self.assertEqual((s, r.get("unchanged")), (200, False), r)
        self.assertFalse(os.path.exists(lay))
        self.assertEqual(game_gets(), {"SDL_BAREAPP_GL_ASYNC": "1", "PAN_MESA_DEBUG": "linear"})

    def test_last_applied(self):
        """a change's id (X-Request-Id) kept with the version it left: a page whose
        request got no answer finds out it went through (GET's last_applied)"""
        v = self.version()
        s, _, d = req("PUT", "/api/recipe/txt/text", lines_set(self.text(), "", "mode", "1024x768").encode(),
                      {"Content-Type": "text/plain", "X-Layer-Version": v, "X-Request-Id": "t1-abc"})
        self.assertEqual(s, 200, d)
        r = jreq("GET", "/api/recipe/txt")[1]
        self.assertEqual(r["last_applied"], {"id": "t1-abc", "layer_version": r["layer_version"]})
        # a change without an id (or a refused one) leaves it as it was; the next one's and the reset's are kept too
        self.assertEqual(text_put("txt", "not ini")[0], 400)
        self.assertEqual(jreq("GET", "/api/recipe/txt")[1]["last_applied"]["id"], "t1-abc")
        s, _, d = req("PUT", "/api/recipe/txt/text", lines_add(self.text(), "", "gamma = 1.2").encode(),
                      {"Content-Type": "text/plain", "X-Layer-Version": r["layer_version"], "X-Request-Id": "t2"})
        self.assertEqual(s, 200, d)
        r = jreq("GET", "/api/recipe/txt")[1]
        self.assertEqual(r["last_applied"], {"id": "t2", "layer_version": r["layer_version"]})
        s, _, d = req("DELETE", "/api/recipe/txt/layer", None, {"X-Layer-Version": r["layer_version"], "X-Request-Id": "t3"})
        self.assertEqual(s, 200, d)
        r = jreq("GET", "/api/recipe/txt")[1]
        self.assertEqual(r["last_applied"], {"id": "t3", "layer_version": "none"})
        s, _, d = req("PUT", "/api/recipe/txt/text", self.text().encode(),
                      {"Content-Type": "text/plain", "X-Layer-Version": "none", "X-Request-Id": "bad id!"})
        self.assertEqual(s, 200, d)	# unchanged; an id not of the form taken for none
        self.assertEqual(jreq("GET", "/api/recipe/txt")[1]["last_applied"]["id"], "t3")

    def test_hint_no_more(self):
        """hint and hint.ru (the start's hint, gone from bare_app): a recipe that still
        has them is taken as it is, silently; one that adds or changes them is saved
        with one soft warning each («больше не используется»), no error"""
        with open(self.base(), "w", encoding="utf-8") as f:	# a recipe of before (the card's may have them)
            f.write(lines_add(lines_add(self.base_text, "", "hint = A  click"), "", "hint.ru = A  клик"))
        base = self.text()
        s, r = text_put("txt", base)
        self.assertEqual((s, r.get("unchanged"), r["warnings"]), (200, True, []), r)
        t = lines_set(lines_set(base, "", "hint", "A  jump"), "", "hint.ru", "A  прыжок")
        s, r = text_put("txt", t)
        self.assertEqual((s, r.get("unchanged")), (200, False), r)
        self.assertEqual(sorted(w["text"].split(":")[0] for w in r["warnings"]), ["hint", "hint.ru"], r["warnings"])
        self.assertTrue(all("больше не используется" in w["text"] and w["line"] for w in r["warnings"]), r["warnings"])
        self.assertFalse(any("нет в схеме" in w["text"] for w in r["warnings"]), r["warnings"])
        # added to a game.ini that has none; dropped from one that has them
        s, r = text_put("txtn", lines_add(self.text("txtn"), "", "hint = A  jump"))
        self.assertEqual(s, 200, r)
        self.assertTrue(any("больше не используется" in w["text"] for w in r["warnings"]), r["warnings"])
        s, r = text_put("txt", lines_drop(lines_drop(base, "", "hint"), "", "hint.ru"))
        self.assertEqual((s, r["warnings"]), (200, []), r)
        self.assertEqual(file_lines(self.layer()), ["hint =", "hint.ru ="])

    def test_unknown_key_named_as_written(self):
        """the warning of a key the schema does not know names it as the text does;
        [env] of a game.ini has no names to know (any variable): no warning"""
        s, r = text_put("txtn", lines_add(self.text("txtn"), "labels", "Foo_Bar = x"))
        self.assertEqual(s, 200, r)
        self.assertTrue(any("[labels] Foo_Bar" in w["text"] for w in r["warnings"]), r["warnings"])
        self.assertFalse(any("foo_bar" in w["text"] for w in r["warnings"]), r["warnings"])
        self.setUp()
        s, r = text_put("txtn", lines_add(self.text("txtn"), "env", "SDL_RENDER_DRIVER = software"))
        self.assertEqual((s, r["warnings"]), (200, []), r)

    def test_odd_characters_named(self):
        """an invisible character in a key's name: named with its code"""
        for ch, words in ((" ", "неразрывный пробел (U+00A0)"), ("​", "пробел нулевой ширины (U+200B)"),
                          ("ж", "«ж» (U+0436)")):
            with self.subTest(words):
                text = lines_add(self.text(), "", "gam%sma = 1.2" % ch)
                s, r = text_put("txt", text)
                self.assertEqual(s, 400, r)
                self.assertIn(words, r["error"])

    def test_ini_tool_built(self):
        """the check is against bare_app's own merge (not only the server's)"""
        if not os.path.isfile(os.path.join(BARE_APP_SRC, "src", "games", "ini_layer.c")):
            self.skipTest("no bare_app sources: the server's merge stands in")
        self.assertIsNotNone(ini_tool())


class PageTest(unittest.TestCase):
    """the page's own rules (app.js) run in node: the install page's one field
    (C2: where a file goes, docs/ui-polish-plan.md)"""

    def kinds(self, cases):
        js = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
        part = js[js.index("// UPLOAD-KIND-BEGIN"):js.index("// UPLOAD-KIND-END")]
        prog = part + "\nconst cases = %s;\nconsole.log(JSON.stringify(cases.map(c => uploadKind(c[0], c[1], c[2], c[3] || []))));\n" \
            % json.dumps(cases)
        r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_upload_kind(self):
        need = ["d3dx9_43.dll", "arial*.ttf", "vcmi-hota.zip"]
        cases = [
            # (name, the names dropped with it, the needs of the install folder[, the
            # names in it]) -> what (the table of uploadKind() in app.js)
            (("setup_pirates_1.0.exe", [], []), {"place": "install"}),
            (("setup_pirates_1.0-1.bin", ["setup_pirates_1.0.exe", "setup_pirates_1.0-1.bin"], []), {"place": "install"}),
            (("setup_pirates_1.0-2.bin", [], [], ["setup_pirates_1.0.exe"]), {"place": "install"}),
            (("setup_pirates_1.0-1.bin", [], []), ["install", "redist"]),	# alone: asked
            (("data.bin", ["setup_x.exe"], []), ["install", "redist"]),
            (("game.exe", [], [], ["game-1.bin"]), {"place": "install"}),
            (("Game Installer.exe", ["Game Installer.exe", "game installer-1.bin"], []), {"place": "install"}),
            (("directx_Jun2010_redist.exe", [], []), {"place": "redist"}),
            (("D3DX9_43.dll", [], need), {"place": "redist"}),
            (("Arial Bold.ttf", [], []), {"place": "redist"}),
            (("arialbd.ttf", [], need), {"place": "redist"}),
            (("vcmi-hota.zip", [], need), {"place": "redist"}),
            (("x.cab", [], []), {"place": "redist"}),
            (("update-2026-11-27.upd", [], []), "refuse"),
            (("saves-pirates-2026-11-27_10-00-00.zip", [], []), "refuse"),
            (("recipe-pirates-ogu-2026-11-27.zip", [], []), "refuse"),
            (("vcredist_x86.exe", [], []), ["install", "redist"]),
            (("game.exe", [], []), ["install", "redist"]),
            (("Game.zip", [], []), ["redist"]),
            (("readme.txt", [], []), ["redist"]),
        ]
        got = self.kinds([c[0] for c in cases])
        for (args, want), k in zip(cases, got):
            with self.subTest(name=args[0]):
                if want == "refuse":
                    self.assertIn("refuse", k)
                elif isinstance(want, list):
                    self.assertEqual(k.get("choices"), want, k)	# the page asks: never a guess
                    self.assertTrue(k.get("ask"))
                else:
                    self.assertEqual(k, want)

    def recipe_js(self, prog, data):
        """the recipe's text rules of app.js (RECIPE-TEXT-BEGIN..END) run in node on data (D)"""
        js = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
        part = js[js.index("// RECIPE-TEXT-BEGIN"):js.index("// RECIPE-TEXT-END")]
        js_file = os.path.join(TOP, "recipe-test.js")	# (a file: the data too long for an argument)
        with open(js_file, "w", encoding="utf-8") as f:
            f.write(part + "\nconst D = %s;\nconsole.log(JSON.stringify(%s));\n" % (json.dumps(data), prog))
        r = subprocess.run(["node", js_file], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def wine_text(self):
        with open(os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini"), encoding="utf-8") as f:
            return f.read()

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_key_put(self):
        """«Вставить строку» (keyPut): the key given its value where the text has
        it, else a new line in its section (the section made where there is none),
        a list's one more line; what the readers make of the new text (the
        server's parser, as ini.c) is the old meaning with that one change"""
        pir = self.wine_text()
        at = pir.index("\n[keys]")
        txt = pir[:at] + "\n" + TEXT_EXTRA + pir[at:]
        with open(os.path.join(SDK, "games", "doom3", "overlay", "game.ini"), encoding="utf-8") as f:
            doom3 = f.read()
        native = "; a game\nname = N\nexe = n\n[labels]\na = jump\n"
        cases = [	# (name, text, section, key, value, add, where: the section the line must be in)
            ("[keys] absent key", pir, "keys", "up", "w", False),
            ("[labels.ru] absent key", pir, "labels.ru", "x", "меню", False),
            ("[keys] key there: its value", pir, "keys", "a", "esc", False),
            ("top absent key", pir, "", "cursor", "hidden", False),
            ("absent section", pir, "newsec", "k", "v", False),
            ("list absent", pir, "", "reg", "HKLM\\Software\\X\\Y=1", True),
            ("list there: one more line", txt, "", "reg", "HKLM\\Software\\Test\\Four=4", True),
            ("list there, not add: its first line", txt, "", "modes", "1920x1080", False),
            ("[env] absent section (game.ini)", native, "env", "SDL_BAREAPP_GL_ASYNC", "1", False),
            ("[env] there (game.ini)", doom3, "env", "PAN_MESA_DEBUG", "linear", False),
            ("[env] key there in another case", doom3, "env", "sdl_bareapp_gl_async", "0", False),
            ("empty text", "", "", "name", "x", False),
            ("top: no key, a section first", "[keys]\na = esc\n", "", "mode", "800x600", False),
            ("top: comments only", "; c\n\n[keys]\na = b\n", "", "mode", "800x600", False),
            ("no last newline, new section", "name = a\nexe = b", "keys", "a", "esc", False),
            ("section twice: the last one", "name = a\n[keys]\na = b\n[labels]\na = x\n[keys]\nb = c\n", "keys", "x", "y", False),
            ("key in another case", "MODE = 640x480\n", "", "mode", "800x600", False),
            ("section in another case", "name = a\n[Labels.RU]\na = б\n", "labels.ru", "b", "в", False),
            ("an empty value", pir, "labels", "x", "", False),
        ]
        got = self.recipe_js("D.map(c => keyPut(c[1], c[2], c[3], c[4], c[5]))", cases)
        for (name, text, sec, key, value, add), r in zip(cases, got):
            with self.subTest(name):
                new = r["text"]
                self.assertEqual(new[r["from"]:r["to"]], value)
                self.assertEqual(new.split("\n")[r["n"] - 1], key + " = " + value)
                old_m, new_m = meaning(bw.ini_parse(text)), meaning(bw.ini_parse(new))
                k = (sec.lower(), key if sec.lower() == "env" else key.lower())
                want = dict(old_m)
                if add:
                    want[k] = want.get(k, ()) + (value,)
                elif sec == "" and key in ("reg", "modes", "saves", "needs"):
                    vals = list(old_m.get(k, ()))
                    want[k] = tuple([value] + vals[1:]) if vals else (value,)
                elif sec.lower() == "env":	# ini.c's keys in any case: the new spelling, the old line's gone
                    for o in [x for x in want if x[0] == "env" and x[1].lower() == key.lower()]:
                        del want[o]
                    want[k] = value
                else:
                    want[k] = value
                if value == "" and not add:	# (an empty value: a line the readers take as an empty key)
                    want[k] = ""
                self.assertEqual(new_m, want, new)
                # a new line: right after the last line of that key (a list's next value), else
                # after the last key line of its section
                if len(new.split("\n")) > len(text.split("\n")):
                    cur, of_key, of_sec = "", None, None
                    for i, l in enumerate(text.split("\n")):
                        st = l.strip()
                        if st.startswith("["):
                            cur = st[1:st.find("]")].strip().lower() if "]" in st else st[1:].strip().lower()
                        elif cur == sec.lower() and "=" in st and not st.startswith((";", "#")):
                            of_sec = i
                            if st.partition("=")[0].strip().lower() == key.lower():
                                of_key = i
                    want_at = of_key if of_key is not None else of_sec
                    if want_at is not None:
                        self.assertEqual(r["n"] - 1, want_at + 1, (name, new.split("\n")[max(0, want_at - 1):want_at + 3]))
                # every other line kept, in order
                ol, nl = text.split("\n"), new.split("\n")
                changed = [i for i in range(min(len(ol), len(nl))) if ol[i] != nl[i]]
                if len(nl) == len(ol):	# a line given its value
                    self.assertEqual(len(changed), 1, new)
                else:
                    rest = nl[:r["n"] - 1] + nl[r["n"]:]
                    if sec and not any(l.strip().lower() == "[%s]" % sec.lower() for l in ol):	# its section made
                        self.assertEqual(nl[r["n"] - 2], "[%s]" % sec.lower(), new)
                        rest = nl[:r["n"] - 2] + nl[r["n"]:]
                    self.assertEqual([l for l in rest if l.strip()], [l for l in ol if l.strip()], new)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_help_at_cursor(self):
        """the help by the editor: the line of the cursor (lineOf/textLines) and its
        key and section as ini.c reads them"""
        text = "; top\nname = Game\n\n[Keys]\n  A = esc ; back\nnot a line\n[labels.ru]\na = клик\n"
        ls = text.split("\n")
        def pos(n, col=0):
            return sum(len(l) + 1 for l in ls[:n - 1]) + col
        cases = [pos(1), pos(2, 3), pos(3), pos(4, 2), pos(5), pos(5, len(ls[4])), pos(6, 1), pos(8, 4), len(text)]
        got = self.recipe_js("D.map(p => { const l = lineOf(textLines(%s), p); return [l.n, l.kind, l.sec, l.name || null, "
                             "l.value === undefined ? null : l.value]; })" % json.dumps(text), cases)
        self.assertEqual(got, [[1, "comment", "", None, None], [2, "key", "", "name", "Game"], [3, "blank", "", None, None],
                               [4, "section", "keys", "Keys", None], [5, "key", "keys", "A", "esc"],
                               [5, "key", "keys", "A", "esc"], [6, "bad", "keys", None, None],
                               [8, "key", "labels.ru", "a", "клик"], [9, "blank", "labels.ru", None, None]])

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_env_preset_put(self):
        """an env preset added to the env line: its variables of the same names replaced, the others kept"""
        text = self.wine_text()
        cases = ["WINEBARE_FPS=1", "BOX64_DYNAREC_BIGBLOCK=0", "WINE_FAST_MUTEX=1"]
        got = self.recipe_js("D.map(v => envPut(%s, v).text)" % json.dumps(text), cases)
        old = bw.ini_sections(bw.ini_parse(text))[""]["env"].split()
        for v, new in zip(cases, got):
            with self.subTest(v):
                env = bw.ini_sections(bw.ini_parse(new))[""]["env"].split()
                name = v.split("=")[0]	# its variable given the new value where it is, else added at the end
                self.assertEqual(env, [v if x.split("=")[0] == name else x for x in old] +
                                 ([] if any(x.split("=")[0] == name for x in old) else [v]))
        got = self.recipe_js("envPut('name = a\\n[keys]\\na = b\\n', 'WINEBARE_FPS=1').text", None)
        self.assertEqual(bw.ini_sections(bw.ini_parse(got))[""]["env"], "WINEBARE_FPS=1")

    def guide_schema(self):
        with open(os.path.join(STATIC, "schema.json"), encoding="utf-8") as f:
            schema = json.load(f)
        acts, defs = bw.wine_tables()
        schema["actions"], schema["start_select"] = acts, False
        return schema

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_guide_complete(self):
        """the guide «Как редактировать рецепт» has every key of schema.json with its
        hint (wine.ini and game.ini), its values (a number's other words too), every
        env preset, every button's name and note; each line it writes is one the
        server takes without an error or a remark"""
        schema = self.guide_schema()
        acts = schema["actions"]
        for kind, lst in (("wine", schema["wine"]), ("native", schema["game"])):
            with self.subTest(kind):
                r = {"defaults": bw.defaults_of(kind), "base": {},
                     "player_controls": {"value": "a=b,x=-", "pairs": [{"from": "a", "to": "b"}, {"from": "x", "to": "-"}]}}
                groups = self.recipe_js("guideModel(D[0], D[1], D[2])", [schema, kind, r])
                entries = {e["id"]: e for g in groups for e in g["entries"]}
                for e in lst:
                    ent = entries.get(e["section"] + "/" + e["key"])
                    self.assertIsNotNone(ent, e)
                    self.assertEqual(ent["hint"], e["hint"])
                    self.assertTrue(ent["line"].startswith(e["key"] + " = "), ent)
                    for w in e.get("also", []):	# «или none, 0»
                        self.assertIn(w, ent["values"], ent)
                    if e.get("hidden"):
                        self.assertEqual(ent["value"], "", ent)	# an old key: nothing to write
                    else:
                        self.assertTrue(ent["value"], ent)
                        self.assertEqual(bw.value_problem(kind, e["section"], e["key"], ent["value"]), (None, None), ent["line"])
                    for n in ent["notes"]:	# sentences
                        self.assertTrue(n[0].isupper() and n.endswith("."), n)
                self.assertEqual(len([x for x in entries.values() if not x.get("any")]), len(lst))
                words = " ".join(w for g in groups for w in g["words"])
                if kind == "wine":
                    env = [g for g in groups if g["id"] == "env"][0]
                    self.assertEqual(env["presets"], schema["env_presets"])
                    for c in schema["controls"]:
                        ent = entries["keys/" + c["key"]]
                        self.assertEqual(ent["button"], c["ru"])
                        if c.get("note"):
                            self.assertIn(c["note"][0].upper() + c["note"][1:] + ".", ent["notes"])
                    self.assertIn("У игрока на приставке: как B.", entries["keys/a"]["notes"])
                    self.assertIn("У игрока на приставке: ничего.", entries["keys/x"]["notes"])
                    self.assertIn("a=b,x=-", words)	# the player's own buttons, said once
                    if acts:
                        names = {a["name"] for a in acts}
                        listed = {n.split(" (")[0] for g in groups for _, ns in g.get("actions") or [] for n in ns}
                        self.assertEqual(listed, names)
                        self.assertEqual(entries["keys/l1"]["def"], "pgup")
                else:
                    any_env = [e for e in entries.values() if e.get("any") and e["sec"] == "env"]
                    self.assertEqual(len(any_env), 1)
                    self.assertEqual(bw.value_problem(kind, "env", any_env[0]["key"], any_env[0]["value"]), (None, None))
                ex = self.recipe_js("guideExamples(D)", kind)
                self.assertTrue(6 <= len(ex) <= 8, len(ex))
                for x in ex:
                    for s, k, v in x["lines"]:
                        self.assertEqual(bw.value_problem(kind, s, k, v), (None, None), (s, k, v))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_guide_says_only_its_kind(self):
        """the guide of a kind of recipe names only its sections and keys: wine.ini has
        [keys], reg, modes, saves; game.ini has [env], needs, keys, gamepad (bare_app's
        wine.c, native.c); its introduction, groups and examples say nothing of the
        other's"""
        schema = self.guide_schema()
        names = {"wine": {e["key"] for e in schema["wine"]} | set(schema.get("obsolete", [])),
                 "native": {e["key"] for e in schema["game"]} | set(schema.get("obsolete", []))}
        secs = self.recipe_js("SECTIONS", None)
        for kind, lst in (("wine", schema["wine"]), ("native", schema["game"])):
            with self.subTest(kind):
                self.assertEqual(sorted(secs[kind]), sorted({e["section"] for e in lst if e["section"]} |
                                                            ({"env"} if kind == "native" else set())))
                r = {"defaults": bw.defaults_of(kind), "base": {}, "player_controls": {}}
                intro, groups, ex = self.recipe_js("[guideIntro(D[1]), guideModel(D[0], D[1], D[2]), guideExamples(D[1])]",
                                                   [schema, kind, r])
                texts = intro["short"] + intro["more"] + [w for g in groups for w in g["words"]] + \
                    [x["want"] + " " + x["words"] for x in ex] + \
                    [("[%s] " % s if s else "") + "%s = %s" % (k, v) for x in ex for s, k, v in x["lines"]] + \
                    [e["hint"] for g in groups for e in g["entries"] if e.get("any")]
                other = (names["native"] if kind == "wine" else names["wine"]) - names[kind]
                for text in texts:
                    for s in re.findall(r"\[([A-Za-z0-9_.]+)\]", text):
                        self.assertIn(s.lower(), secs[kind], (kind, text))
                    bare = re.sub(r"\[[A-Za-z0-9_.]+\]", " ", text)
                    for k in other:
                        self.assertIsNone(re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(k), bare), (kind, k, text))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_guide_search_in_russian(self):
        """the guide's search by Russian words: the key wanted comes first"""
        schema = self.guide_schema()
        cases = {"wine": [("разрешение", "/mode"), ("размер экрана", "/mode"), ("кадры", "/fps_limit"),
                          ("фпс", "/fps_limit"), ("растянуть", "/scale"), ("масштаб", "/scale"), ("пропорции", "/scale"),
                          ("яркость", "/gamma"), ("мышь", "/mouse"), ("курсор", "/cursor"), ("сохранения", "/saves"),
                          ("запуск", "/exe"), ("переменная", "/env"), ("реестр", "/reg"), ("язык", "/locale"),
                          ("крестовина", "keys/dpad"), ("скорость курсора", "keys/cursor_speed"), ("свернуть", "/minimize")],
                 "native": [("переназначить", "/keys"), ("кнопки", "/keys"), ("геймпад", "/gamepad"),
                            ("предел кадров", "/fps_limit"), ("переменная", "env/*"), ("окружение", "env/*"),
                            ("гироскоп", "/gyro"), ("растянуть", "/scale")]}
        for kind, qs in cases.items():
            r = {"defaults": bw.defaults_of(kind), "base": {}, "player_controls": {}}
            got = self.recipe_js("(() => { const g = guideModel(D[0], D[1], D[2]); return D[3].map(q => guideSearch(g, q)); })()",
                                 [schema, kind, r, [q for q, _ in qs]])
            for (q, want), ids in zip(qs, got):
                with self.subTest(kind=kind, q=q):
                    self.assertTrue(ids and ids[0] == want, (q, ids[:5]))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_guide_actions_every_recipe(self):
        """Every action of the guide on every recipe of the repository: «Вставить строку»
        of every key the text has not, «Добавить ещё строку» of every list, every
        example («Вписать»), every env preset. Each (a) changes only what it names and
        loses nothing: a set of pairs (keys, gamepad, env) keeps the pairs it does not
        name; (b) gives a text the server takes with no error and no remark; (c) makes
        no list value twice; what bare_app makes of the text saved (ini_layer.c and
        ini.c here) differs from the recipe only in the key named"""
        schema = self.guide_schema()
        files = sorted(set(
            [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(SDK, "games")) for f in fs
             if f in ("wine.ini", "game.ini")] + [os.path.join(BARE_APP_SRC, "ports", "wine", "wine.ini")]))
        self.assertGreater(len(files), 30)
        sets = {"wine": {"env": (r"[ \t]+", True)}, "native": {"keys": (r"[ \t]*,[ \t]*", False),
                                                                 "gamepad": (r"[ \t]*,[ \t]*", False)}}
        d = os.path.join(TOP, "actions")
        os.makedirs(d, exist_ok=True)
        n_done = 0
        for f in files:
            kind = "native" if f.endswith("game.ini") else "wine"
            with open(f, encoding="utf-8") as fh:
                src = fh.read()
            base = bw.ini_parse(src)
            text = bw.merge_text(src, [])
            r = {"defaults": bw.defaults_of(kind), "base": bw.ini_sections(base), "player_controls": {}}
            prog = """(() => {
              const g = guideModel(D[0], D[1], D[2]), t = D[3], ls = textLines(t), out = [];
              for (const e of g.flatMap(x => x.entries)) {
                if (e.hidden || !e.value) continue;
                const there = keyLines(ls, e.sec, e.key).length > 0;
                if (!there) out.push(["insert " + e.id, [[e.sec, e.key]], guidePut(t, D[1], e.sec, e.key, e.value, e.list)]);
                else if (e.list) out.push(["add " + e.id, [[e.sec, e.key]], guidePut(t, D[1], e.sec, e.key, e.value, true)]);
              }
              for (const x of guideExamples(D[1])) if (x.lines.length)
                out.push(["example " + x.want, x.lines.map(l => [l[0], l[1]]), examplePut(t, D[1], x)]);
              for (const p of D[0].env_presets || []) if (D[1] === "wine")
                out.push(["preset " + p.name, [["", "env"]], envPut(t, p.value)]);
              return out;
            })()"""
            acts = self.recipe_js(prog, [schema, kind, r, text])
            bpath = os.path.join(d, os.path.basename(f))
            with open(bpath, "w", encoding="utf-8") as fh:
                fh.write(src)
            before = read_meaning(text)
            for what, named, res in acts:
                with self.subTest(recipe=os.path.relpath(f, SDK), action=what):
                    if res is None:	# nothing to do: the text says so already (an example) or a list has that value
                        continue
                    new = res["text"]
                    entries, want, errors, warnings = bw.text_layer(kind, new, base)
                    self.assertEqual((errors, warnings), ([], []), new.split("\n")[res["n"] - 1])
                    lpath = os.path.join(d, "layer.ini")
                    with open(lpath, "w", encoding="utf-8") as fh:
                        fh.write(bw.layer_text(entries, "g", bpath) if entries else "")
                    if not entries:
                        os.remove(lpath)
                    after = effective_meaning(bpath, lpath)
                    self.assertEqual(after, read_meaning(new))
                    keys = {(s.lower(), k if s.lower() == "env" else k.lower()) for s, k in named}
                    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
                    self.assertLessEqual(changed, keys, what)
                    for s, k in named:
                        kk = (s.lower(), k if s.lower() == "env" else k.lower())
                        v = after.get(kk)
                        if isinstance(v, tuple):	# (c) no value twice
                            self.assertEqual(len(v), len(set(v)), v)
                        sp = sets[kind].get(k.lower()) if not s else None
                        if sp and before.get(kk):	# (a) the pairs not named kept
                            nm = (lambda p: p.split("=")[0].strip()) if sp[1] else (lambda p: p.split("=")[0].strip().lower())
                            old = {nm(p): p for p in re.split(sp[0], before[kk]) if p}
                            now = {nm(p): p for p in re.split(sp[0], v) if p}
                            self.assertLessEqual(set(old), set(now), (before[kk], v))
                    n_done += 1
        self.assertGreater(n_done, 1000)

    def test_no_forms_left(self):
        """the forms are gone: no word of their tabs, their saves or their windows
        in the page, the schema or the server"""
        for f in (os.path.join(STATIC, "app.js"), os.path.join(STATIC, "index.html"), os.path.join(STATIC, "schema.json"),
                  BARE_WEB):
            with open(f, encoding="utf-8") as fh:
                text = fh.read()
            for words in ("правки форм", "правок форм", "Сохранить текст", "«Файл»", "«Экран»",
                          "«Дополнительно»", "formsDirty", "saveForms", '"tab":', "Собрать подсказку"):
                self.assertNotIn(words, text, (f, words))
            self.assertIsNone(re.search(r"вкладк\w* «?(Управление|Экран|Дополнительно|Файл)", text), f)

    def test_install_page_one_field(self):
        html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
        page = html[html.index('id="page-install"'):html.index('id="page-games"')]
        self.assertEqual(page.count('class="drop"'), 1)
        self.assertIn('data-place="auto"', page)
        for f in ("app.js", "index.html", "app.css"):
            with open(os.path.join(STATIC, f), encoding="utf-8") as fh:
                self.assertNotIn("Тонк", fh.read(), f)	# C6: «Дополнительно»



def pe_i386(tag=b""):
    """a file game-install takes for a 32-bit Windows DLL (MZ, PE, machine 0x14c)"""
    h = bytearray(b"MZ" + b"\0" * 0x3a + (0x40).to_bytes(4, "little"))
    h += b"PE\0\0" + (0x14c).to_bytes(2, "little") + b"\0" * 18 + tag
    return bytes(h)


def cab(name, data):
    """a cabinet (MSCF) of one file, not compressed: as cabextract reads them"""
    fname = name.encode() + b"\0"
    files_off = 36 + 8
    data_off = files_off + 16 + len(fname)
    total = data_off + 8 + len(data)
    out = b"MSCF" + (0).to_bytes(4, "little") + total.to_bytes(4, "little") + (0).to_bytes(4, "little")
    out += files_off.to_bytes(4, "little") + (0).to_bytes(4, "little") + bytes([3, 1])
    out += (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + b"\0\0" + b"\0\0" + b"\0\0"
    out += data_off.to_bytes(4, "little") + (1).to_bytes(2, "little") + (0).to_bytes(2, "little")
    out += len(data).to_bytes(4, "little") + (0).to_bytes(4, "little") + b"\0\0" + (0x5b21).to_bytes(2, "little")
    out += (0).to_bytes(2, "little") + (0x20).to_bytes(2, "little") + fname
    out += (0).to_bytes(4, "little") + len(data).to_bytes(2, "little") + len(data).to_bytes(2, "little") + data
    return out


HEAL_LOG = """bare_app: a launch of healme
err:module:import_dll Library xinput1_3.dll (which is needed by L"C:\\\\windows\\\\system32\\\\x.exe") not found
err:module:import_dll Library D3DX9_43.dll (which is needed by L"D:\\\\healme\\\\bin\\\\game.exe") not found
err:module:loader_init Importing dlls for L"D:\\\\healme\\\\bin\\\\game.exe" failed, status c0000135
fopen /games/healme/Save/slot1.sav: Read-only file system
"""


class HealTest(unittest.TestCase):
    """stage 8: game-install heal through /api/heal (a game without a recipe)"""

    def setUp(self):
        self.game = os.path.join(GAMES, "healme")
        for d in (self.game, os.path.join(GAMES, "recipes", "healme"), os.path.join(GAMES, "redist", "DirectX")):
            shutil.rmtree(d, True)
        os.makedirs(os.path.join(self.game, "bin"))
        os.makedirs(os.path.join(self.game, "Save"))
        touch(os.path.join(self.game, "bin", "game.exe"), b"MZ")
        touch(os.path.join(self.game, "wine.ini"), b"name = Heal me\nexe = bin/game.exe\nwritable = Data\n")
        os.makedirs(os.path.join(LOGS, "healme"), exist_ok=True)
        touch(os.path.join(LOGS, "healme", "1.log"), HEAL_LOG.encode())
        os.makedirs(os.path.join(GAMES, "redist", "DirectX"))
        self.dll = pe_i386(b"d3dx9_43")
        touch(os.path.join(GAMES, "redist", "DirectX", "Jun2010_d3dx9_43_x86.cab"), cab("d3dx9_43.dll", self.dll))
        touch(os.path.join(GAMES, "redist", "xinput1_3.dll"), pe_i386(b"xinput"))
        touch(os.path.join(GAMES, "redist", "x64only.dll"), pe_i386(b"")[:0x44] + (0x8664).to_bytes(2, "little"))
        self.games_json()
        del BARE_APP.lines[:]

    def tearDown(self):
        for d in (self.game, os.path.join(GAMES, "recipes"), os.path.join(GAMES, "redist", "DirectX"),
                  os.path.join(LOGS, "healme")):
            shutil.rmtree(d, True)
        for f in ("xinput1_3.dll", "x64only.dll"):
            os.remove(os.path.join(GAMES, "redist", f))

    def games_json(self, running=None):
        os.makedirs(ENV["BARE_WEB_RUN"], exist_ok=True)
        with open(os.path.join(ENV["BARE_WEB_RUN"], "games.json"), "w") as f:
            json.dump({"version": 1, "pid": os.getpid(), "running": running, "games": [
                {"folder": "healme", "name": "Heal me", "kind": "wine", "key": "0000beef", "dir": self.game},
                {"folder": "fake", "name": "Fake", "kind": "native", "key": "00000fa4",
                 "dir": os.path.join(GAMES, "fake")},
                {"folder": "homm3", "name": "Heroes", "kind": "homm3", "key": "fef6251f",
                 "dir": os.path.join(GAMES, "heroes3")}]}, f)

    def heal(self, kind, arg):
        return jreq("POST", "/api/heal/healme", {"kind": kind, "arg": arg})

    def test_suggestions(self):
        s, r = jreq("GET", "/api/heal/healme")
        self.assertEqual(s, 200, r)
        self.assertEqual([(x["kind"], x["arg"]) for x in r["suggestions"]],
                         [("dll", "D3DX9_43.dll"), ("writable", "Save/slot1.sav")])
        # without loader_init's line (required) no library; a log without them: nothing
        touch(os.path.join(LOGS, "healme", "1.log"), HEAL_LOG.replace("loader_init", "x").encode())
        self.assertEqual([x["kind"] for x in jreq("GET", "/api/heal/healme")[1]["suggestions"]], ["writable"])
        touch(os.path.join(LOGS, "healme", "1.log"), b"all well\n")
        self.assertEqual(jreq("GET", "/api/heal/healme")[1]["suggestions"], [])
        self.assertEqual(jreq("GET", "/api/heal/fake")[0], 400)
        self.assertEqual(jreq("GET", "/api/heal/homm3")[0], 400)
        self.assertEqual(jreq("GET", "/api/heal/nothere")[0], 404)

    def test_dll(self):
        n = len(card_rw_calls())
        s, r = self.heal("dll", "D3DX9_43.dll")	# the log's case; the cabinet's member in lower case
        self.assertEqual(s, 200, r)
        self.assertEqual(r["line"], "done dll bin/D3DX9_43.dll")
        self.assertEqual(open(os.path.join(self.game, "bin", "D3DX9_43.dll"), "rb").read(), self.dll)
        gi = [c[0] for c in card_rw_calls()[n:] if c[2] in ("game-install", "python3")]
        self.assertEqual(gi, ["begin", "end"])
        self.assertEqual(self.heal("dll", "d3dx9_43.dll")[0], 400)	# there already (any case)
        s, r = self.heal("dll", "xinput1_3.dll")	# a file of redist itself
        self.assertEqual(s, 200, r)
        s, r = self.heal("dll", "x64only.dll")	# 64-bit only: none
        self.assertEqual(s, 400)
        self.assertIn("redist", r["error"])
        s, r = self.heal("dll", "nothere.dll")
        self.assertEqual(s, 400)
        self.assertFalse(os.path.exists(os.path.join(self.game, "bin", "nothere.dll")))
        for bad in ("../x.dll", "a/b.dll", "x.exe", ""):
            self.assertEqual(self.heal("dll", bad)[0], 400, bad)
        self.assertEqual(sorted(os.listdir(os.path.join(self.game, "bin"))),
                         ["D3DX9_43.dll", "game.exe", "xinput1_3.dll"])
        card_rw_balanced(self, n)

    def test_writable(self):
        layer = os.path.join(GAMES, "recipes", "healme", "wine.ini")
        s, r = self.heal("writable", "Save/slot1.sav")	# not there: its directory
        self.assertEqual(s, 200, r)
        self.assertEqual(r["line"], "done writable Data Save")
        self.assertIn("reload healme", BARE_APP.lines)
        self.assertEqual([l for l in open(layer).read().splitlines() if not l.startswith(";")],
                         ["writable = Data Save"])
        mtime = os.stat(layer).st_mtime_ns
        s, r = self.heal("writable", "save\\slot2.sav")	# there already (any case, "\\"): nothing written
        self.assertEqual((s, r["line"]), (200, "done writable Data Save"))
        self.assertEqual(os.stat(layer).st_mtime_ns, mtime)
        # a layer of the player's: its other lines kept, its writable replaced
        touch(layer, b"; mine\nmode = 640x480\nwritable = Data Save\n[keys]\na = esc\n")
        touch(os.path.join(self.game, "game.cfg"), b"c")
        s, r = self.heal("writable", "GAME.CFG")
        self.assertEqual(s, 200, r)
        self.assertEqual(open(layer).read(), "; mine\nmode = 640x480\nwritable = Data Save game.cfg\n[keys]\na = esc\n")
        # a layer without writable: one line before its first section
        touch(layer, b"[keys]\na = esc\n")
        s, r = self.heal("writable", "new.ini")
        self.assertEqual(r["line"], "done writable Data new.ini")
        self.assertEqual(open(layer).read(), "writable = Data new.ini\n[keys]\na = esc\n")
        # what writable cannot say, outside the game
        for bad in ("../x", "/etc/x", "a b", "a,b", "C:\\x", ""):
            self.assertEqual(self.heal("writable", bad)[0], 400, bad)
        self.assertEqual(open(layer).read(), "writable = Data new.ini\n[keys]\na = esc\n")
        # bare_app reads the layer: it is one by ini_layer's rules
        self.assertEqual(bw.ini_sections(bw.ini_merge(bw.ini_parse(open(os.path.join(self.game, "wine.ini")).read()),
                                                      bw.ini_parse(open(layer).read(), strict=True)))[""]["writable"],
                         "Data new.ini")

    def test_writable_one_layer_change_at_a_time(self):
        """heal writable waits while the workshop changes a layer (RECIPE_LOCK
        held), then writes; dll does not wait"""
        layer = os.path.join(GAMES, "recipes", "healme", "wine.ini")
        res = []
        with bw.RECIPE_LOCK:
            t = threading.Thread(target=lambda: res.append(self.heal("writable", "Save/slot1.sav")))
            t.start()
            t.join(1.0)
            self.assertTrue(t.is_alive())
            self.assertFalse(os.path.exists(layer))
            s, r = self.heal("dll", "D3DX9_43.dll")
            self.assertEqual(s, 200, r)
        t.join(30)
        self.assertEqual(res[0][0], 200, res)
        self.assertEqual([l for l in open(layer).read().splitlines() if not l.startswith(";")],
                         ["writable = Data Save"])

    def test_refused_while_running(self):
        self.games_json(running={"folder": "healme"})
        self.assertEqual(self.heal("dll", "xinput1_3.dll")[0], 409)
        self.assertFalse(os.path.exists(os.path.join(self.game, "bin", "xinput1_3.dll")))
        self.assertEqual(jreq("POST", "/api/heal/healme", {"kind": "rm", "arg": "x"})[0], 400)
        # an install or removal running (game-install's lock): busy, nothing written
        self.games_json()
        with open(ENV["GAME_INSTALL_LOCK"], "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            for kind, arg in (("dll", "xinput1_3.dll"), ("writable", "Save")):
                s, r = self.heal(kind, arg)
                self.assertEqual((s, r["line"].split(" ")[:2]), (409, ["fail", "busy"]), r)
        self.assertFalse(os.path.exists(os.path.join(self.game, "bin", "xinput1_3.dll")))
        self.assertFalse(os.path.exists(os.path.join(GAMES, "recipes", "healme")))


SHOT_HELPER = r"""
import os, signal, sys, time
path, mode = sys.argv[1], sys.argv[2]
def shot(*_):
    if mode == "deaf":
        return
    time.sleep(0.05)
    w, h = 64, 32
    px = bytes((x * 4, y * 8, 128) [c] for y in range(h) for x in range(w) for c in range(3))
    with open(path + ".tmp", "wb") as f:
        f.write(b"P6\n%d %d\n255\n" % (w, h) + px)
    os.rename(path + ".tmp", path)
    with open(path + ".count", "a") as f:
        f.write("1")
signal.signal(signal.SIGUSR1, shot)
print("ready", flush=True)
while True:
    time.sleep(1)
"""


class CheckTest(unittest.TestCase):
    """the check of a game: state, launch/quit, screenshot, pad, live log"""

    setUp = RecipeTest.setUp
    state = RecipeTest.state

    def write_state(self, running, age=0):
        p = os.path.join(ENV["BARE_WEB_RUN"], "state.json")
        with open(p, "w") as f:
            json.dump({"running": running, "pid": 123 if running else 0, "fps": 30.5 if running else None,
                       "cpu_pct": 80, "time": int(time.time())}, f)
        t = time.time() - age
        os.utime(p, (t, t))

    def test_state(self):
        self.assertEqual(jreq("GET", "/api/state")[1]["running"], None)
        self.write_state("pirates")
        s, r = jreq("GET", "/api/state")
        self.assertEqual((s, r["running"], r["fps"], r["stale"]), (200, "pirates", 30.5, False))
        self.write_state("pirates", age=5)	# not renewed: no game
        self.assertEqual(jreq("GET", "/api/state")[1]["running"], None)

    def test_launch_quit_options(self):
        self.write_state("coldfear")
        s, r = jreq("POST", "/api/game/pirates/launch")
        self.assertEqual(s, 409, r)
        self.assertIn("coldfear", r["error"])
        self.assertEqual(jreq("POST", "/api/game/pirates/options")[0], 409)
        self.assertEqual(BARE_APP.lines, [])
        self.write_state("pirates")
        s, r = jreq("POST", "/api/game/pirates/launch")
        self.assertEqual((s, r.get("already")), (200, True))
        os.remove(os.path.join(ENV["BARE_WEB_RUN"], "state.json"))
        self.assertEqual(jreq("POST", "/api/game/pirates/launch")[0], 200)
        self.assertEqual(jreq("POST", "/api/game/pirates/options")[0], 200)
        self.assertEqual(jreq("POST", "/api/game/pirates/quit")[0], 200)
        time.sleep(0.1)
        self.assertEqual(BARE_APP.lines, ["launch pirates", "options pirates", "quit-game"])
        # games.json says one runs (state.json not there yet)
        self.state(running={"folder": "coldfear", "key": "1", "pid": os.getpid()})
        self.assertEqual(jreq("POST", "/api/game/pirates/launch")[0], 409)
        self.assertEqual(jreq("POST", "/api/game/nothere/launch")[0], 404)
        self.assertEqual(jreq("POST", "/api/game/pirates/kill")[0], 404)

    def test_shot(self):
        path = ENV["BARE_WEB_SHOT"]
        for mode in ("draw", "deaf"):
            p = subprocess.Popen([sys.executable, "-c", SHOT_HELPER, path, mode], stdout=subprocess.PIPE)
            try:
                self.assertEqual(p.stdout.readline().strip(), b"ready")
                self.state(pid=p.pid)	# SIGUSR1 goes to the helper, never to this test
                if mode == "deaf":
                    # a picture of before is there: not the screen now
                    with open(path, "wb") as f:
                        f.write(b"P6\n2 2\n255\n" + bytes(12))
                    old, bw.SHOT_WAIT = bw.SHOT_WAIT, 0.5
                    try:
                        s, h, d = req("GET", "/api/shot.png")
                    finally:
                        bw.SHOT_WAIT = old
                    self.assertEqual(s, 504, d)
                    self.assertFalse(os.path.exists(path))
                    continue
                s, h, d = req("GET", "/api/shot.png")
                self.assertEqual((s, dict(h)["Content-Type"]), (200, "image/png"), d)
                from PIL import Image
                im = Image.open(io.BytesIO(d))
                self.assertEqual(im.size, (64, 32))
                want = bytes((x * 4, y * 8, 128)[c] for y in range(32) for x in range(64) for c in range(3))
                self.assertEqual(im.convert("RGB").tobytes(), want)	# every pixel as bare_app wrote it
                self.assertFalse(os.path.exists(path))	# not left in /run
                s, h, d = req("GET", "/api/shot.png?w=32")
                small = Image.open(io.BytesIO(d))
                self.assertEqual(small.size, (32, 16))	# every 2nd pixel and row
                self.assertEqual(small.convert("RGB").getpixel((5, 3)), (40, 48, 128))
                # at the same time: one after another, each its own picture
                res = []
                ts = [threading.Thread(target=lambda: res.append(req("GET", "/api/shot.png")[0])) for _ in range(3)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                self.assertEqual(res, [200, 200, 200])
                self.assertEqual(open(path + ".count").read(), "11111")
            finally:
                p.kill()
                p.wait()
                p.stdout.close()
                self.state()
                for f in (path + ".count",):
                    if os.path.exists(f):
                        os.remove(f)

    def test_pad(self):
        self.assertEqual(jreq("POST", "/api/pad", {"button": "f1", "down": True})[0], 200)
        self.assertEqual(jreq("POST", "/api/pad", {"button": "f1", "down": False})[0], 200)
        self.assertEqual(jreq("POST", "/api/pad", {"button": "power", "down": True})[0], 400)
        self.assertEqual(jreq("POST", "/api/pad", {"button": "a; reboot", "down": True})[0], 400)
        old, bw.PRESS_MAX = bw.PRESS_MAX, 0.2
        try:
            jreq("POST", "/api/pad", {"button": "a", "down": True})
            time.sleep(0.5)	# the page never let go: released on its own
        finally:
            bw.PRESS_MAX = old
        self.assertEqual(BARE_APP.lines, ["press f1", "release f1", "press a", "release a"])
        # the sticks: no device in this test
        s, r = jreq("POST", "/api/stick", {"stick": "stick", "x": 1, "y": 0})
        self.assertEqual(s, 503, r)
        self.assertEqual(jreq("POST", "/api/stick", {"stick": "stick", "x": 5, "y": 0})[0], 400)

    def test_log_live(self):
        d = os.path.join(LOGS, "livegame")
        os.makedirs(d, exist_ok=True)
        log1 = os.path.join(d, "1.log")
        with open(log1, "w") as f:
            f.write("first\nsecond\n")
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        c.request("GET", "/api/logs/livegame/live")
        r = c.getresponse()
        self.assertEqual(r.getheader("Content-Type"), "text/event-stream; charset=utf-8")

        def next_events(n):
            out = []
            while len(out) < n:
                line = r.readline().decode().rstrip("\n")
                if line.startswith("data: "):
                    out.append(json.loads(line[6:]))
            return out
        self.assertEqual(next_events(2), [{"line": "first"}, {"line": "second"}])
        with open(log1, "a") as f:
            f.write("third\nhalf")
        self.assertEqual(next_events(1), [{"line": "third"}])
        with open(log1, "a") as f:
            f.write(" of it\n")
        self.assertEqual(next_events(1), [{"line": "half of it"}])
        # the next start: a new 1.log
        os.rename(log1, os.path.join(d, "2.log"))
        with open(log1, "w") as f:
            f.write("new start\n")
        self.assertEqual(next_events(2), [{"reset": True}, {"line": "new start"}])
        c.close()
        shutil.rmtree(d)



class DeleteTest(unittest.TestCase):
    """a game deleted from the card (POST /api/game/FOLDER/delete): only its own
    folder, as a job, under card-rw, game-install's lock held meanwhile; refused
    while it runs or anything else works on the games"""

    setUp_state = RecipeTest.state

    def setUp(self):
        self.pirates = os.path.join(GAMES, "pirates")	# for games.json (RecipeTest.state)
        os.makedirs(self.pirates, exist_ok=True)
        self.setUp_state()
        del BARE_APP.lines[:]
        for f in ("state.json",):
            p = os.path.join(ENV["BARE_WEB_RUN"], f)
            if os.path.exists(p):
                os.remove(p)
        # the game: files, folders, a link to a file outside and to a folder outside
        self.top = os.path.join(GAMES, "deltest")
        self.outside = os.path.join(TOP, "outside")
        os.makedirs(os.path.join(self.outside, "dir"), exist_ok=True)
        touch(os.path.join(self.outside, "keep.txt"), b"keep")
        touch(os.path.join(self.outside, "dir", "keep2.txt"), b"keep")
        os.makedirs(os.path.join(self.top, "data", "deep", "er"))
        with open(os.path.join(self.top, "wine.ini"), "w") as f:
            f.write("name = Delete Test\nexe = game.exe\n")
        for i in range(30):
            touch(os.path.join(self.top, "data", "f%d.bin" % i), b"x" * 100)
        touch(os.path.join(self.top, "data", "deep", "er", "z.bin"), b"z")
        os.symlink(os.path.join(self.outside, "keep.txt"), os.path.join(self.top, "link-file"))
        os.symlink(os.path.join(self.outside, "dir"), os.path.join(self.top, "data", "link-dir"))
        # its layer and its saved games stay
        self.layer = os.path.join(GAMES, "recipes", "deltest", "wine.ini")
        os.makedirs(os.path.dirname(self.layer), exist_ok=True)
        touch(self.layer, b"mode = 640x480\n")
        self.mark = os.path.join(ENV["BARE_WEB_RUN"], "deleting", "deltest")
        self.saves = os.path.join(DATA, "saves-deltest", "slot1.sav")
        os.makedirs(os.path.dirname(self.saves), exist_ok=True)
        touch(self.saves, b"save")
        self.rw = len(card_rw_calls())

    def tearDown(self):
        for d in (self.top, self.outside, os.path.dirname(self.layer), os.path.dirname(self.saves)):
            if os.path.isdir(d) and not os.path.islink(d):
                for root, dirs, files in os.walk(d):
                    os.chmod(root, 0o755)
                shutil.rmtree(d)
        for p in (os.path.join(GAMES, "dellink"),):
            if os.path.lexists(p):
                os.unlink(p)
        with open(ENV["BARE_WEB_MOUNTS"], "w") as f:
            f.write("/dev/root / ext4 ro 0 0\n")

    def untouched(self):
        for p, data in ((os.path.join(self.outside, "keep.txt"), b"keep"),
                        (os.path.join(self.outside, "dir", "keep2.txt"), b"keep"),
                        (self.layer, b"mode = 640x480\n"), (self.saves, b"save")):
            with open(p, "rb") as f:
                self.assertEqual(f.read(), data, p)

    def install_lock_free(self):
        """game-install can take its lock (none holds it)"""
        fd = os.open(ENV["GAME_INSTALL_LOCK"], os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def test_delete(self):
        s, r = jreq("POST", "/api/game/deltest/delete")
        self.assertEqual(s, 200, r)
        ev = events(r["job"])
        self.assertEqual(ev[-1]["type"], "done", ev)
        self.assertIn("Delete Test", ev[-1]["text"])
        self.assertEqual([e["n"] for e in ev if e["type"] == "step"], [1, 2])
        self.assertFalse(os.path.lexists(self.top))
        self.untouched()
        card_rw_balanced(self)
        self.assertEqual([c[0] for c in card_rw_calls()[self.rw:]], ["begin", "end"])
        self.assertTrue(self.install_lock_free())
        time.sleep(0.1)
        self.assertEqual(BARE_APP.lines, ["reload deltest"])
        self.assertEqual(jreq("GET", "/api/job")[1]["job"]["kind"], "delete")
        # gone: 404, nothing written
        self.assertEqual(jreq("POST", "/api/game/deltest/delete")[0], 404)
        self.assertEqual(len(card_rw_calls()), self.rw + 2)

    def test_refused_while_it_runs(self):
        with open(os.path.join(ENV["BARE_WEB_RUN"], "state.json"), "w") as f:
            json.dump({"running": "deltest", "pid": 1, "time": int(time.time())}, f)
        s, r = jreq("POST", "/api/game/deltest/delete")
        self.assertEqual(s, 409, r)
        self.assertIn("идёт", r["error"])
        os.remove(os.path.join(ENV["BARE_WEB_RUN"], "state.json"))
        # games.json says it runs (state.json not there yet)
        self.setUp_state(running={"folder": "deltest", "key": "1", "pid": os.getpid()})
        self.assertEqual(jreq("POST", "/api/game/deltest/delete")[0], 409)
        self.assertTrue(os.path.isfile(os.path.join(self.top, "wine.ini")))
        self.assertEqual(len(card_rw_calls()), self.rw)
        self.assertFalse(os.path.lexists(self.mark))	# the refusal takes its mark back
        self.assertTrue(self.install_lock_free())

    def test_refused_while_installing(self):
        # game-install holds its lock (an install, a removal, a heal of the device's)
        fd = os.open(ENV["GAME_INSTALL_LOCK"], os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            s, r = jreq("POST", "/api/game/deltest/delete")
            self.assertEqual((s, r.get("code")), (409, "busy"), r)
            self.assertIn("ставит", r["error"])
        finally:
            os.close(fd)
        # bare-backup makes or restores a copy
        fd = os.open(ENV["BARE_WEB_BACKUP_LOCK"], os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            s, r = jreq("POST", "/api/game/deltest/delete")
            self.assertEqual((s, r.get("code")), (409, "busy"), r)
            self.assertIn("копия", r["error"])
        finally:
            os.close(fd)
        self.assertTrue(self.install_lock_free())	# the refusal let it go
        # a job of the site runs (an update held)
        upd = os.path.join(GAMES, "updates", "ogu-hold2.upd")
        make_upd(upd)
        touch(os.path.join(STATE, "hold-update"))
        try:
            s, r = jreq("POST", "/api/update/run", {"file": upd})
            self.assertEqual(s, 200)
            job = r["job"]
            s, r = jreq("POST", "/api/game/deltest/delete")
            self.assertEqual((s, r.get("code")), (409, "busy"), r)
        finally:
            os.remove(os.path.join(STATE, "hold-update"))
        self.assertEqual(events(job)[-1]["type"], "done")
        os.remove(upd)
        self.assertTrue(os.path.isfile(os.path.join(self.top, "wine.ini")))
        self.assertTrue(self.install_lock_free())

    def test_holds_install_lock(self):
        """while it deletes, game-install (the real one) says busy"""
        go = threading.Event()
        walk = bw.walk_up

        def slow(top, dev):
            for x in walk(top, dev):
                go.wait(10)
                yield x
        bw.walk_up = slow
        try:
            s, r = jreq("POST", "/api/game/deltest/delete")
            self.assertEqual(s, 200, r)
            time.sleep(0.2)
            p = subprocess.run([sys.executable, GAME_INSTALL, "remove", os.path.join(GAMES, "install", "x")],
                               capture_output=True, text=True, timeout=60)
            self.assertIn("fail busy", p.stdout, (p.stdout, p.stderr))
            # bare_app's mark: this game is being deleted, by the server's pid
            with open(self.mark) as f:
                self.assertEqual(f.read(), "%d\n" % os.getpid())
            self.assertEqual(jreq("POST", "/api/game/deltest/delete")[0], 409)	# one at a time
        finally:
            go.set()
            bw.walk_up = walk
        self.assertEqual(events(r["job"])[-1]["type"], "done")
        self.assertFalse(os.path.lexists(self.top))
        self.assertTrue(self.install_lock_free())
        self.assertFalse(os.path.lexists(self.mark))	# gone with the job

    def test_other_file_system(self):
        """a folder inside of another file system (its st_dev differs from the
        game's folder's): refused before anything is deleted"""
        real = os.lstat
        top = self.top

        def lstat(p, *a, **k):
            st = real(p, *a, **k)
            if os.fspath(p) == top:
                v = list(st)
                v[2] = st.st_dev + 1	# st_dev
                return os.stat_result(v)
            return st
        os.lstat = lstat
        try:
            s, r = jreq("POST", "/api/game/deltest/delete")
            self.assertEqual(s, 200, r)
            ev = events(r["job"])
        finally:
            os.lstat = real
        self.assertEqual(ev[-1]["type"], "fail", ev)
        self.assertIn("другая файловая система", ev[-1]["text"])
        self.assertEqual(len(os.listdir(os.path.join(self.top, "data"))), 32)	# nothing deleted
        self.assertEqual(len(card_rw_calls()), self.rw)	# the card not made writable
        self.assertTrue(self.install_lock_free())
        self.assertFalse(os.path.lexists(self.mark))

    def test_only_its_own_folder(self):
        # a link in /games to a game elsewhere: not deleted, nor what it points at
        other = os.path.join(self.outside, "game")
        os.makedirs(other)
        touch(os.path.join(other, "wine.ini"), b"name = Elsewhere\n")
        os.symlink(other, os.path.join(GAMES, "dellink"))
        s, r = jreq("POST", "/api/game/dellink/delete")
        self.assertEqual(s, 400, r)
        self.assertIn("ссылка", r["error"])
        self.assertTrue(os.path.isfile(os.path.join(other, "wine.ini")))
        # no game in it, a built-in one, names that are no folder's
        self.assertEqual(jreq("POST", "/api/game/install/delete")[0], 404)
        self.assertEqual(jreq("POST", "/api/game/heroes3/delete")[0], 400)
        self.assertEqual(jreq("POST", "/api/game/..%2Fdata/delete")[0], 400)
        self.assertEqual(jreq("POST", "/api/game/nothere/delete")[0], 404)
        # a GET changes nothing; a form of another site is refused
        self.assertNotEqual(req("GET", "/api/game/deltest/delete")[0], 200)
        self.assertEqual(req("POST", "/api/game/deltest/delete", b"", page=False,
                             headers={"Content-Type": "application/x-www-form-urlencoded"})[0], 403)
        self.assertTrue(os.path.isfile(os.path.join(self.top, "wine.ini")))
        self.assertEqual(len(card_rw_calls()), self.rw)
        self.untouched()

    def test_mount_inside(self):
        with open(ENV["BARE_WEB_MOUNTS"], "w") as f:
            f.write("/dev/root / ext4 ro 0 0\n/dev/sdz1 %s vfat rw 0 0\n" %
                    os.path.join(os.path.realpath(self.top), "data", "deep").replace(" ", "\\040"))
        s, r = jreq("POST", "/api/game/deltest/delete")
        self.assertEqual(s, 409, r)
        self.assertIn("смонтирован", r["error"])
        self.assertTrue(os.path.isfile(os.path.join(self.top, "data", "deep", "er", "z.bin")))
        self.assertEqual(len(card_rw_calls()), self.rw)

    def test_fails_midway(self):
        """a file that cannot be removed: the job fails saying so, the card's
        writer ends, the lock goes, bare_app reloads what is left"""
        os.chmod(os.path.join(self.top, "data", "deep"), 0o555)
        s, r = jreq("POST", "/api/game/deltest/delete")
        self.assertEqual(s, 200, r)
        ev = events(r["job"])
        self.assertEqual(ev[-1]["type"], "fail", ev)
        self.assertIn("не до конца", ev[-1]["text"])
        self.assertTrue(os.path.isdir(os.path.join(self.top, "data", "deep", "er")))	# its folder could not go
        card_rw_balanced(self)
        self.assertTrue(self.install_lock_free())
        time.sleep(0.1)
        self.assertEqual(BARE_APP.lines, ["reload deltest"])
        self.untouched()


class FakeStream:
    """bare_app's stream (stream.c) for GET /live.ts on 127.0.0.1: the head,
    then numbered TS packets every 10 ms until the other side closes
    (closed_at) or its count is sent (then it closes itself); refuse: 403"""

    def __init__(self, port):
        self.port = port
        self.listener = None
        self.requests = []
        self.closed_at = None
        self.mode = "ok"
        self.packets = 1000

    def listen(self):
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", self.port))
        self.listener.listen(4)
        threading.Thread(target=self.serve, args=(self.listener,), daemon=True).start()

    def shut(self):
        if self.listener:
            try:
                self.listener.shutdown(socket.SHUT_RDWR)	# its accept() ends: the port is free
            except OSError:
                pass
            self.listener.close()
            self.listener = None

    def serve(self, ls):
        while True:
            try:
                c, _ = ls.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    @staticmethod
    def packet(n):
        return bytes([0x47, 0x01, 0x00, 0x10]) + n.to_bytes(4, "big") + bytes(180)

    def one(self, c):
        head = b""
        while b"\r\n\r\n" not in head:
            d = c.recv(4096)
            if not d:
                return c.close()
            head += d
        self.requests.append(head.split(b"\r\n")[0].decode())
        if self.mode == "refuse":
            c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return c.close()
        try:
            # the head and the first packets in one piece, as they may come
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: video/mp2t\r\nConnection: close\r\n\r\n" +
                      b"".join(self.packet(n) for n in range(10)))
            for n in range(10, self.packets):
                c.sendall(self.packet(n))
                time.sleep(0.01)
        except OSError:
            self.closed_at = time.monotonic()
        c.close()


STREAM = FakeStream(int(ENV["BARE_WEB_STREAM"]))


class StreamTest(unittest.TestCase):
    """the check's stream: GET /api/stream.ts passes bare_app's /live.ts on,
    POST /api/stream is FIFO "stream on|off"; neither for Wi-Fi without the PIN"""

    def setUp(self):
        del BARE_APP.lines[:]
        del STREAM.requests[:]
        STREAM.closed_at = None
        STREAM.mode = "ok"
        STREAM.packets = 1000
        STREAM.shut()
        STREAM.listen()

    def tearDown(self):
        STREAM.shut()
        bw.STREAM_WAIT = 4.0

    def open_stream(self, source=None, timeout=10):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout,
                                       source_address=(source, 0) if source else None)
        c.request("GET", "/api/stream.ts")
        return c, c.getresponse()

    def test_passed_on(self):
        c, r = self.open_stream()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "video/mp2t")
        self.assertIsNone(r.getheader("Content-Length"))
        data = r.read(188 * 40)
        self.assertEqual(data, b"".join(FakeStream.packet(n) for n in range(40)))	# as it came, in order
        self.assertEqual(STREAM.requests, ["GET /live.ts HTTP/1.1"])
        # the browser goes: bare_app's side closed soon after
        t = time.monotonic()
        c.close()
        r.close()
        for _ in range(100):
            if STREAM.closed_at:
                break
            time.sleep(0.05)
        self.assertIsNotNone(STREAM.closed_at, "the stream to bare_app was not closed")
        self.assertLess(STREAM.closed_at - t, 3)

    def test_bare_app_ends(self):
        """bare_app's end (the stream stopped): the answer ends"""
        STREAM.packets = 30
        c, r = self.open_stream()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.read(), b"".join(FakeStream.packet(n) for n in range(30)))
        c.close()

    def test_refused_or_not_running(self):
        STREAM.mode = "refuse"
        s, h, d = req("GET", "/api/stream.ts")
        self.assertEqual(s, 503)
        self.assertIn("отказал", json.loads(d)["error"])
        STREAM.shut()
        bw.STREAM_WAIT = 0.6
        t = time.monotonic()
        s, h, d = req("GET", "/api/stream.ts")
        self.assertEqual(s, 503)
        self.assertIn("не запущен", json.loads(d)["error"])
        self.assertGreaterEqual(time.monotonic() - t, 0.6)

    def test_waits_for_its_start(self):
        """a stream just asked for: its port opens a moment later"""
        STREAM.shut()
        threading.Timer(0.7, STREAM.listen).start()
        c, r = self.open_stream()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.read(188 * 5), b"".join(FakeStream.packet(n) for n in range(5)))
        c.close()

    def test_on_off(self):
        self.assertEqual(jreq("POST", "/api/stream", {"on": True}), (200, {"ok": True}))
        self.assertEqual(jreq("POST", "/api/stream", {"on": False}), (200, {"ok": True}))
        self.assertEqual(jreq("POST", "/api/stream", {"on": "yes"})[0], 400)
        self.assertEqual(jreq("POST", "/api/stream", {})[0], 400)
        self.assertEqual(req("POST", "/api/stream", b"on=1", {"Content-Type": "application/x-www-form-urlencoded"})[0], 400)
        self.assertEqual(req("GET", "/api/stream")[0], 404)
        time.sleep(0.1)
        self.assertEqual(BARE_APP.lines, ["stream on", "stream off"])
        # a form of another site cannot ask for it
        self.assertEqual(req("POST", "/api/stream", b"{}", {"Content-Type": "text/plain"}, page=False)[0], 403)
        BARE_APP.stop()
        try:
            self.assertEqual(jreq("POST", "/api/stream", {"on": True})[0], 503)
        finally:
            BARE_APP.start()

    def test_wifi_without_pin(self):
        """Wi-Fi without a session: 401 for both, bare_app not asked"""
        with open(os.path.join(DATA, "bare-web.pin"), "w") as f:
            f.write("123456\n")
        try:
            s, h, d = freq("GET", "/api/stream.ts")
            self.assertEqual(s, 401)
            s, h, d = freq("POST", "/api/stream", {"on": True})
            self.assertEqual(s, 401)
        finally:
            os.unlink(os.path.join(DATA, "bare-web.pin"))
        time.sleep(0.1)
        self.assertEqual((STREAM.requests, BARE_APP.lines), ([], []))


if __name__ == "__main__":
    unittest.main()
