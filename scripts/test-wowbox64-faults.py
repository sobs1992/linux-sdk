#!/usr/bin/env python3
"""Faults of Windows programs under Wine + wowbox64 on a GO Ultra: wowbox64
0005 (write faults) and Wine 0038 (a frame that unwinds to itself).

  scripts/test-wowbox64-faults.py HOST [SCENARIO...]

HOST is an address or ogu1 / ogu2. Builds scripts/wowbox64-wfault.c (i686)
and scripts/wine-unwind-no-progress.c (aarch64) with llvm-mingw, copies
them to /data/wtest on the unit and runs every scenario (default: all) as
its own process under the unit's Wine, in the games' prefix, with a
deadline: a run that takes longer is a hang and is killed. The hangs
fixed: a write fault that is not box64's own retried forever (0005); an
exception dispatch spinning on a frame that unwinds to itself (0038:
bad_jump, a call to x86 0x200, ends the process instead; on Windows the
guest's handler would get it, under wowbox64 it does not: KNOWN); a
program with no handler of its own waiting for winedbg, which never
attaches under wowbox64 (0039: no_handler ends, no winedbg left).
Refuses while a Windows game runs (the prefix and wineserver are shared). Exit status 0 when every scenario printed PASS.
"""
import os
import subprocess
import sys

import devlib

ALIASES = {"ogu1": "192.168.7.2", "ogu2": "192.168.8.2"}
SCENARIOS = ["ro_write", "text_write", "rep_movsd", "smc", "mixed_page", "race", "unhandled",
             "no_handler", "bad_jump", "unwind_no_progress"]
DEADLINE = 60   # seconds; a scenario takes 1-5 s
HERE = os.path.dirname(os.path.abspath(__file__))
MINGW = devlib.output("ogu", "buildroot", "host", "llvm-mingw", "bin")
# exe on the unit: (source, compiler)
EXES = {"wfault.exe": (os.path.join(HERE, "wowbox64-wfault.c"), "i686-w64-mingw32-clang"),
        "unwind.exe": (os.path.join(HERE, "wine-unwind-no-progress.c"), "aarch64-w64-mingw32-clang")}


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    host = ALIASES.get(sys.argv[1], sys.argv[1])
    names = sys.argv[2:] or SCENARIOS
    ssh = ["ssh", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR", "-o", "BatchMode=yes",
           "root@" + host]

    out = devlib.output("ogu", "wfault")
    os.makedirs(out, exist_ok=True)
    for exe, (src, cc) in EXES.items():
        subprocess.run([os.path.join(MINGW, cc), "-O1", "-Wall", "-o", os.path.join(out, exe), src], check=True)

    busy = subprocess.run(ssh + ["pidof bare_app_wine || true"], capture_output=True,
                          text=True, check=True).stdout.strip()
    if busy:
        sys.exit("test-wowbox64-faults: a Windows game runs on %s (pid %s); quit it first" % (host, busy))
    for exe in EXES:
        with open(os.path.join(out, exe), "rb") as f:
            subprocess.run(ssh + ["mkdir -p /data/wtest && cat > /data/wtest/" + exe], stdin=f, check=True)

    failed = []
    for name in names:
        # busybox has no timeout(1): poll the program, kill it at the deadline
        cmd = ("cd /data/wtest; export WINEPREFIX=/data/wine/prefix WINEDEBUG=-all; "
               "wine %s 2>&1 & p=$!; i=0; "
               "while kill -0 $p 2>/dev/null && [ $i -lt %d ]; do sleep 1; i=$((i+1)); done; "
               "if kill -0 $p 2>/dev/null; then echo HANG; kill -9 $p; wineserver -k; fi; "
               "wait $p; echo rc=$?" % ("unwind.exe" if name == "unwind_no_progress" else "wfault.exe " + name,
                                       DEADLINE))
        res = subprocess.run(ssh + [cmd], capture_output=True, text=True).stdout
        lines = [l for l in res.splitlines() if l.startswith(("PASS", "FAIL", "HANG", "rc=", "bad_jump:",
                                                               "no_handler:", "winedbg"))]
        if name == "no_handler":
            # it wrote and ended by Wine's own filter, no debugger left
            # (Wine names its processes with .exe: winedbg.exe)
            dbg = subprocess.run(ssh + ["pidof winedbg.exe && echo winedbg left || true"],
                                 capture_output=True, text=True).stdout.strip()
            if dbg:
                lines.append(dbg.splitlines()[-1])
            # Wine's own line: no debugger started (over ssh, without the
            # games' display driver, winedbg would end by itself: the hang
            # is under bare_app, where its window waits for good)
            nodbg = "no debugger (WINE_AEDEBUG unset)" in res and "starting debugger" not in res
            lines.append("wine: no debugger" if nodbg else "wine: debugger started")
            ok = "no_handler: writing" in lines and "HANG" not in lines and not dbg and nodbg \
                and not any(l.startswith(("FAIL", "PASS")) for l in lines) and "rc=0" not in lines
        elif name == "bad_jump":
            # it made the call and ended: by the guest's handler (0x77) or
            # as an unhandled exception
            ok = "bad_jump: calling 0x200" in lines and "HANG" not in lines \
                and not any(l.startswith("FAIL") for l in lines) and "rc=0" not in lines
        else:
            ok = any(l.startswith("PASS " + name) for l in lines) and "rc=0" in lines \
                and not any(l.startswith(("FAIL", "HANG")) for l in lines)
        print("%-11s %s   %s" % (name, "ok" if ok else "FAILED", " | ".join(lines)))
        if not ok:
            failed.append(name)
    subprocess.run(ssh + ["WINEPREFIX=/data/wine/prefix wineserver -k 2>/dev/null; rm -f "
                          + " ".join("/data/wtest/" + e for e in EXES)])
    if failed:
        sys.exit("test-wowbox64-faults: failed: " + " ".join(failed))
    print("test-wowbox64-faults: all %d passed" % len(names))


if __name__ == "__main__":
    main()
