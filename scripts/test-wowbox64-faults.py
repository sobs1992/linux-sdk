#!/usr/bin/env python3
"""Write faults of 32-bit guest code under wowbox64 on a GO Ultra (patch 0005).

  scripts/test-wowbox64-faults.py HOST [SCENARIO...]

HOST is an address or ogu1 / ogu2. Builds scripts/wowbox64-wfault.c with
llvm-mingw (i686), copies it to /data/wtest on the unit and runs every
scenario (default: all) as its own process under the unit's Wine, in the
games' prefix, with a deadline: a run that takes longer is a hang (the bug
0005 fixes: a write fault that is not box64's own retried forever) and is
killed. Refuses while a Windows game runs (the prefix and wineserver are
shared). Exit status 0 when every scenario printed PASS.
"""
import os
import subprocess
import sys

import devlib

ALIASES = {"ogu1": "192.168.7.2", "ogu2": "192.168.8.2"}
SCENARIOS = ["ro_write", "text_write", "rep_movsd", "smc", "mixed_page", "race", "unhandled"]
DEADLINE = 60   # seconds; a scenario takes 1-5 s
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wowbox64-wfault.c")
CC = devlib.output("ogu", "buildroot", "host", "llvm-mingw", "bin", "i686-w64-mingw32-clang")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    host = ALIASES.get(sys.argv[1], sys.argv[1])
    names = sys.argv[2:] or SCENARIOS
    ssh = ["ssh", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR", "-o", "BatchMode=yes",
           "root@" + host]

    exe = os.path.join(devlib.output("ogu", "wfault"), "wfault.exe")
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    subprocess.run([CC, "-O1", "-Wall", "-o", exe, SRC], check=True)

    busy = subprocess.run(ssh + ["pidof bare_app_wine || true"], capture_output=True,
                          text=True, check=True).stdout.strip()
    if busy:
        sys.exit("test-wowbox64-faults: a Windows game runs on %s (pid %s); quit it first" % (host, busy))
    with open(exe, "rb") as f:
        subprocess.run(ssh + ["mkdir -p /data/wtest && cat > /data/wtest/wfault.exe"], stdin=f, check=True)

    failed = []
    for name in names:
        # busybox has no timeout(1): poll the program, kill it at the deadline
        cmd = ("cd /data/wtest; export WINEPREFIX=/data/wine/prefix WINEDEBUG=-all; "
               "wine wfault.exe %s & p=$!; i=0; "
               "while kill -0 $p 2>/dev/null && [ $i -lt %d ]; do sleep 1; i=$((i+1)); done; "
               "if kill -0 $p 2>/dev/null; then echo HANG; kill -9 $p; wineserver -k; fi; "
               "wait $p; echo rc=$?" % (name, DEADLINE))
        out = subprocess.run(ssh + [cmd], capture_output=True, text=True).stdout
        lines = [l for l in out.splitlines() if l.startswith(("PASS", "FAIL", "HANG", "rc="))]
        ok = any(l.startswith("PASS " + name) for l in lines) and "rc=0" in lines \
            and not any(l.startswith(("FAIL", "HANG")) for l in lines)
        print("%-11s %s   %s" % (name, "ok" if ok else "FAILED", " | ".join(lines)))
        if not ok:
            failed.append(name)
    subprocess.run(ssh + ["wineserver -k 2>/dev/null; rm -f /data/wtest/wfault.exe"])
    if failed:
        sys.exit("test-wowbox64-faults: failed: " + " ".join(failed))
    print("test-wowbox64-faults: all %d passed" % len(names))


if __name__ == "__main__":
    main()
