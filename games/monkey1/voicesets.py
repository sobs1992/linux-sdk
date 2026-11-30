#!/usr/bin/env python3
"""
voicesets.py: chorefit.py's work for a card written before (games/monkey1/
README.md, "Russian lines cut short"), made on the PC and put on a board.

  voicesets.py build SRC_PACK OUT
      SRC_PACK (a chapter's Pack of the edition: only read) copied into
      OUT/work (its two archives and Buka's voices), chorefit.py run there in
      each mode, and what each leaves of its own kept as a set:
      OUT/mixed, OUT/stretch, OUT/off (the edition's own voices, no chores):
      the files under their paths in the game's directory, files.md5, and
      managed.txt (every path any set has: what a set removes when it has
      not got it). TOMI_VOICE_LIMIT as chorefit.py's.
  voicesets.py push HOST OUT GAME_DIR [MODE]
      the sets and voiceset.sh copied to HOST:/data/tomi-voice/<chapter>/
      (tar over ssh, then checked by md5), the board's files of managed.txt
      kept once in .../before (the way back: voiceset.sh .../before
      GAME_DIR), then MODE's set (mixed if not said) put on the card by
      voiceset.sh (card-rw, md5 checked). The game is not to run meanwhile.
"""
import hashlib
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODES = ("mixed", "stretch", "off")
BOARD = "/data/tomi-voice"


def md5(p):
    with open(p, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def build(src, out):
    work = os.path.join(out, "work")
    pack = os.path.join(work, "Pack")
    if os.path.exists(out):
        sys.exit("voicesets: %s: there already" % out)
    os.makedirs(pack)
    orig = {}
    for n in sorted(os.listdir(src)):
        if n.endswith((".aud", ".vox")) and n.split(".")[0].isdigit() or \
                n.endswith(("_pc_data.ttarch", "_pc_voice.ttarch")):
            shutil.copyfile(os.path.join(src, n), os.path.join(pack, n))
            orig[n] = md5(os.path.join(pack, n))
    own = {}
    for mode in MODES:
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "chorefit.py"), pack, "--mode=" + mode])
        if r.returncode:
            sys.exit("voicesets: chorefit.py --mode=%s failed" % mode)
        files = {}
        for n in os.listdir(pack):
            p = os.path.join(pack, n)
            if n.endswith(".chore") or n in orig and md5(p) != orig[n]:
                files["Pack/" + n] = p
        vd = os.path.join(work, "voicefit")
        for root, _, names in os.walk(vd):
            for n in names:
                p = os.path.join(root, n)
                files[os.path.relpath(p, work)] = p
        own[mode] = files
        dst = os.path.join(out, mode)
        os.makedirs(dst)
        with open(os.path.join(dst, "files.md5"), "w") as f:
            for rel, p in sorted(files.items()):
                os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
                shutil.copyfile(p, os.path.join(dst, rel))
                f.write("%s  %s\n" % (md5(p), rel))
    # a voice another set has made faster is in "off" and "stretch" as the edition has it
    managed = sorted(set().union(*own.values()))
    for mode in MODES:
        dst = os.path.join(out, mode)
        with open(os.path.join(dst, "files.md5"), "a") as f:
            for rel in managed:
                n = rel[5:]
                if rel.startswith("Pack/") and n in orig and rel not in own[mode]:
                    os.makedirs(os.path.join(dst, "Pack"), exist_ok=True)
                    shutil.copyfile(os.path.join(src, n), os.path.join(dst, rel))
                    if md5(os.path.join(dst, rel)) != orig[n]:
                        sys.exit("voicesets: %s changed while read" % n)
                    f.write("%s  %s\n" % (orig[n], rel))
        with open(os.path.join(dst, "managed.txt"), "w") as f:
            f.write("".join(r + "\n" for r in managed))
    shutil.rmtree(work)
    for mode in MODES:
        print("voicesets: %s: %d files" % (os.path.join(out, mode), sum(1 for _ in open(os.path.join(out, mode, "files.md5")))))


def ssh(host, cmd, data=None):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "root@" + host, cmd], input=data)
    if r.returncode:
        sys.exit("voicesets: %s: %s failed" % (host, cmd))


def push(host, out, game, mode):
    if mode not in MODES:
        sys.exit(__doc__)
    ch = os.path.basename(os.path.normpath(game))
    dst = "%s/%s" % (BOARD, ch)
    tar = subprocess.run(["tar", "-C", out, "-cf", "-"] + list(MODES), capture_output=True, check=True).stdout
    ssh(host, "set -e; mkdir -p %s; rm -rf %s.new; mkdir %s.new; tar -C %s.new -xf -; "
              "for m in %s; do (cd %s.new/$m && md5sum -c -s files.md5); done; "
              "for m in %s; do rm -rf %s/$m; mv %s.new/$m %s/$m; done; rmdir %s.new"
        % (dst, dst, dst, dst, " ".join(MODES), dst, " ".join(MODES), dst, dst, dst, dst), tar)
    with open(os.path.join(HERE, "voiceset.sh"), "rb") as f:
        ssh(host, "cat > %s/voiceset.sh.new && chmod 755 %s/voiceset.sh.new && mv %s/voiceset.sh.new %s/voiceset.sh"
            % (BOARD, BOARD, BOARD, BOARD), f.read())
    ssh(host, "[ -d %s/before ] || %s/voiceset.sh --save %s/before %s %s/mixed/managed.txt"
        % (dst, BOARD, dst, game, dst))
    ssh(host, "%s/voiceset.sh %s/%s %s" % (BOARD, dst, mode, game))


def main():
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "build":
        build(a[1], a[2])
    elif len(a) in (4, 5) and a[0] == "push":
        push(a[1], a[2], a[3], a[4] if len(a) == 5 else "mixed")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
