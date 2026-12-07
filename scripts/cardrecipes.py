"""
cardrecipes: the recipe files of the games installed on a games card kept
as the system's (docs/update-tools-plan.md).

A game's recipe files are what belongs to its recipe, not to the player:
wine.ini and game.ini at the top of its section's overlay, and its cover
(cover.png, by the cover* keys). Everything else in an overlay (profiles,
saved games, the game's own settings) is the player's from the first start
on: never touched here.

On the PC, at the firmware's build (board/ogu/buildroot/post-build.sh):
  build(root, out, cache)   out/card/recipes.list, out/card/id and the
                            covers out/card/covers/<dir>.png, made by
                            gamerecipe.make_cover() from the PC's files
                            (most of a cover's pictures are there only),
                            cached by their signature (the keys, the cover
                            code, the inputs' size and time); and
                            out/card/data.list (data_list())
  data_list(root, out)      the files of the manifest's "data" lines, a
                            line each: the game's folder, its path on
                            /data, the file's name (TAB between; the PC's
                            files the globs match now). The board's
                            card-recipes looks at it at every start: a game
                            on the card whose file is not on /data has it
                            copied from the redist folders (game-install
                            data), where games-image.py --card puts them
On the board (game-install recipes):
  refresh(...)              every game of the card the recipes know (its
                            folder's name the section's dir, recognised by
                            recipe_of(); a section with nothing of its
                            game on the card, "install = none" without
                            "detect" or "gog" (Doom), by the folder's name
                            alone): a recipe file other than the
                            system's written anew (the old one kept on
                            /data), then the card's mark /games/.recipes
"""
import glob
import hashlib
import inspect
import json
import os
import re
import shutil
import time

import gamerecipe

LIST = "card/recipes.list"	# under the recipes' root
DATA_LIST = "card/data.list"
ID = "card/id"
COVERS = "card/covers"
MARK = ".recipes"		# on the card
TMP = ".%s.recipe-new"		# a file being written, beside it
RECIPE_FILES = ("wine.ini", "game.ini")
COVER_KEYS = ("cover", "cover_crop", "cover_back", "cover_frame", "cover_alt", "cover_alt_crop")
BACKUPS_KEPT = 5
NOT_GAMES = ("install", "redist", "recipes", "updates", "backups", "reports")


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def md5_or_none(path):
    try:
        return md5(path)
    except OSError:
        return None


# ---- the PC: the system's set --------------------------------------------------

def cover_code():
    """the text of the code a cover is made by"""
    parts = [inspect.getsource(f) for f in (gamerecipe.make_cover, gamerecipe.framed, gamerecipe._fit,
                                            gamerecipe.load_picture)]
    gp = os.path.join(os.path.dirname(os.path.abspath(gamerecipe.__file__)), "game_pictures.py")
    try:
        parts.append(open(gp, encoding="utf-8").read())
    except OSError:
        pass
    parts.append(str(gamerecipe.COVER))
    return "\n".join(parts)


def _input_path(spec, source):
    """the file a cover's picture spec reads (game:PATH: of the game's source
    on the PC; ARCHIVE:ENTRY: the archive)"""
    if not spec:
        return None
    if spec.startswith("game:"):
        if not source:
            return None
        spec = os.path.join(source, spec[5:])
    m = re.match(r"^(.+\.(?:lod|wad|exe|dll|bik)):([^/:]+)$", spec, re.I)
    return gamerecipe.path(m.group(1) if m else spec)


def cover_sig(g, code):
    h = hashlib.sha256()
    h.update(json.dumps({k: g.get(k) for k in COVER_KEYS}, sort_keys=True).encode())
    h.update(code.encode())
    source = g.get("source") and gamerecipe.path(g["source"])
    for k in ("cover", "cover_back", "cover_frame", "cover_alt"):
        p = _input_path(g.get(k), source)
        try:
            st = os.stat(p) if p else None
            h.update(("%s %d %d\n" % (k, st.st_size, st.st_mtime_ns) if st else "%s -\n" % k).encode())
        except OSError:
            h.update(("%s -\n" % k).encode())
    return h.hexdigest()[:32]


def make_pc_cover(g, dst):
    """the cover as games-image.py makes it on the PC (game:PATH: of the
    source), else cover_alt; RecipeError/OSError if neither can be made"""
    source = g.get("source") and gamerecipe.path(g["source"])

    def spec(k):
        v = g.get(k)
        if v and v.startswith("game:"):
            return os.path.join(source, v[5:]) if source else None
        return v
    try:
        gamerecipe.make_cover(spec("cover"), dst, g.get("cover_crop", "center"), spec("cover_back"),
                              spec("cover_frame"))
    except (gamerecipe.RecipeError, OSError, TypeError):
        if not g.get("cover_alt") or not spec("cover_alt"):
            raise
        gamerecipe.make_cover(spec("cover_alt"), dst, g.get("cover_alt_crop", "center"))


def data_files(root, g):
    """[(source file, its path on /data)] of a section's "data" lines (the
    PC's files the globs match; relative paths of root): as
    gamerecipe.install_game() puts them, DST a directory when it ends in
    "/" or the glob matches more than one file"""
    out = []
    for spec in g.get("data", []):
        s, d = gamerecipe.arrow(spec)
        if not d:
            continue
        found = sorted(glob.glob(s if os.path.isabs(s) else os.path.join(root, s)))
        d = d.lstrip("/")
        for f in found:
            if not os.path.isfile(f):
                continue
            to_dir = d.endswith("/") or len(found) > 1
            out.append((f, os.path.normpath(os.path.join(d, os.path.basename(f)) if to_dir else d)))
    return out


def data_list(root, out, log=print):
    """out/card/data.list: "folder<TAB>path on /data<TAB>name" a file of the
    manifest's data lines (empty: none); the number of lines"""
    secs = [(n, g) for n, g in gamerecipe.read_manifest(os.path.join(root, "games", "games.manifest"))
            if n != "image"]
    lines = []
    for name, g in secs:
        d = g.get("dir", name)
        files = data_files(root, g)
        if g.get("data") and not files:
            log("data %s: no file of its data lines on this PC: not in data.list" % d)
        for f, rel in files:
            if "\t" in d + rel or "\n" in d + rel or rel.startswith("..") or os.path.isabs(rel):
                log("data %s: %s: not a path on /data, left out" % (d, rel))
                continue
            lines.append("%s\t%s\t%s" % (d, rel, os.path.basename(f)))
    os.makedirs(os.path.join(out, "card"), exist_ok=True)
    with open(os.path.join(out, DATA_LIST), "w", encoding="utf-8") as f:
        f.write("".join(l + "\n" for l in lines))
    return len(lines)


def read_data_list(root):
    """[(folder, path on /data, name)] of the system's data.list; [] none"""
    out = []
    try:
        text = open(os.path.join(root, DATA_LIST), encoding="utf-8").read()
    except OSError:
        return out
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) == 3 and all(p):
            out.append(tuple(p))
    return out


def build(root, out, cache, log=print):
    """the card set of the recipes in root (games/games.manifest) into out
    (the board's /usr/share/game-recipes); covers through cache"""
    secs = [(n, g) for n, g in gamerecipe.read_manifest(os.path.join(root, "games", "games.manifest"))
            if n != "image"]
    code = cover_code()
    os.makedirs(os.path.join(out, COVERS), exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    lines = []
    for name, g in secs:
        d = g.get("dir", name)
        if g.get("overlay"):
            o = os.path.join(root, g["overlay"])
            for f in RECIPE_FILES:
                p = os.path.join(o, f)
                if os.path.isfile(p):
                    lines.append("file\t%s\t%s\t%s\t%s\t%s" % (d, name, f, md5(p), os.path.join(g["overlay"], f)))
        if not g.get("cover"):
            continue
        sig = cover_sig(g, code)
        cached = os.path.join(cache, "%s-%s.png" % (d, sig))
        if not os.path.isfile(cached):
            tmp = cached + ".tmp.png"
            try:
                make_pc_cover(g, tmp)
                os.replace(tmp, cached)
                log("cover %s: made" % d)
            except Exception as e:	# a picture PIL cannot read, too: the build goes on
                log("cover %s: not made on this PC (%s): the cards keep theirs" % (d, e))
                if os.path.exists(tmp):
                    os.remove(tmp)
                continue
        dst = os.path.join(out, COVERS, d + ".png")
        shutil.copyfile(cached, dst)
        lines.append("cover\t%s\t%s\tcover.png\t%s\t%s" % (d, name, md5(dst), sig))
    text = "".join(l + "\n" for l in sorted(lines))
    with open(os.path.join(out, LIST), "w", encoding="utf-8") as f:
        f.write(text)
    h = hashlib.sha256(text.encode())
    h.update(open(os.path.abspath(__file__).replace(".pyc", ".py"), "rb").read())
    with open(os.path.join(out, ID), "w") as f:
        f.write(h.hexdigest()[:32] + "\n")
    log("card data: %d files of data lines (%s)" % (data_list(root, out, log), DATA_LIST))
    return len(lines)


# ---- the board: the card ----------------------------------------------------------

def read_set(root):
    """(id, {dir: [entries]}) of the system; an entry a dict kind, dir,
    section, name, md5, src (file: under root) or sig (cover)"""
    fw_id = open(os.path.join(root, ID)).read().strip()
    out = {}
    for line in open(os.path.join(root, LIST), encoding="utf-8"):
        p = line.rstrip("\n").split("\t")
        if len(p) != 6:
            continue
        e = {"kind": p[0], "dir": p[1], "section": p[2], "name": p[3], "md5": p[4]}
        if p[0] == "file":
            e["src"] = os.path.join(root, p[5])
        else:
            e["src"] = os.path.join(root, COVERS, p[1] + ".png")
            e["sig"] = p[5]
        out.setdefault(p[1], []).append(e)
    return fw_id, out


def read_mark(games):
    """(id, {dir: cover sig}, text) of the card's mark; (None, {}, None) none"""
    try:
        text = open(os.path.join(games, MARK), encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        return None, {}, None
    mid, covers = None, {}
    for line in text.splitlines():
        p = line.split()
        if len(p) == 2 and p[0] == "id":
            mid = p[1]
        elif len(p) == 3 and p[0] == "cover":
            covers[p[1]] = p[2]
    return mid, covers, text


def mark_text(fw_id, covers):
    return "id %s\n" % fw_id + "".join("cover %s %s\n" % (d, covers[d]) for d in sorted(covers))


def up_to_date(games, root):
    """the card's mark is the system's id: nothing to look at"""
    try:
        fw_id = open(os.path.join(root, ID)).read().strip()
    except OSError:
        return True	# a system without the set: nothing to do
    return read_mark(games)[0] == fw_id


def fsync_dir(d):
    try:
        fd = os.open(d, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass	# FAT and exFAT: not every kernel takes a directory's fsync
    finally:
        os.close(fd)


def write_file(src, dst):
    """src's bytes to dst through TMP beside it: fsync, rename, the
    directory's fsync"""
    d, n = os.path.split(dst)
    tmp = os.path.join(d, TMP % n)
    with open(src, "rb") as f:
        data = f.read()
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dst)
    fsync_dir(d)


def by_name(d, sections):
    """(name, keys) of the section whose directory d is, when the card holds
    nothing of its game to know it by: "install = none" (the game is in the
    firmware: Doom's doom1.wad) and no "detect" or "gog"; None otherwise.
    Only here: the games' install (gamerecipe.recipe_of) never takes a
    folder by its name"""
    for name, g in sections:
        if g.get("dir", name) == d and g.get("install") == "none" and \
                not gamerecipe.detect_files(g) and not g.get("gog"):
            return name, g
    return None


def plan(games, root, fw, mark_covers, sections, log):
    """[(dir, [entries to write], [leftover temp files])], {dir: sig} of the
    covers as the card has them then"""
    todo, covers = [], {}
    try:
        names = sorted(os.listdir(games))
    except OSError as e:
        raise gamerecipe.RecipeError("%s: %s" % (games, e))
    for d in names:
        if d.startswith(".") or d in NOT_GAMES or d not in fw:
            continue
        p = os.path.join(games, d)
        if os.path.islink(p) or not os.path.isdir(p):
            continue
        hit = gamerecipe.recipe_of(p, sections) or by_name(d, sections)
        if not hit or hit[1].get("dir", hit[0]) != d:
            continue
        entries = [e for e in fw[d] if e["section"] == hit[0]]
        writes, leftovers = [], []
        for e in entries:
            target = os.path.join(p, e["name"])
            tmp = os.path.join(p, TMP % e["name"])
            if os.path.lexists(tmp):
                leftovers.append(tmp)
            if os.path.islink(target) or (os.path.lexists(target) and not os.path.isfile(target)):
                log("%s/%s: not a file: left as it is" % (d, e["name"]))
                continue
            if e["kind"] == "cover":
                if mark_covers.get(d) == e["sig"] and os.path.isfile(target) and not leftovers:
                    covers[d] = e["sig"]
                    continue
                if md5_or_none(target) == e["md5"]:
                    covers[d] = e["sig"]
                    continue
                writes.append(e)
            elif md5_or_none(target) != e["md5"]:
                writes.append(e)
        if writes or leftovers:
            todo.append((d, writes, leftovers))
    return todo, covers


def prune_backups(top, keep=BACKUPS_KEPT, current=None):
    """the oldest runs' copies removed, `keep` left. Never the run going on
    (`current`): with the clock wrong (a year 2000 after a flat RTC) its
    name sorts first, and its copies are the only ones of what it replaced"""
    try:
        runs = sorted(n for n in os.listdir(top)
                      if re.match(r"^\d{4}-\d\d-\d\d-\d{6}$", n) and n != current)
    except OSError:
        return
    if current:
        keep -= 1
    for n in runs[:len(runs) - keep] if len(runs) > keep else []:
        shutil.rmtree(os.path.join(top, n), ignore_errors=True)


def refresh(games, data, root, begin, end, force=False, log=print, step=None):
    """the card's recipe files as the system's. begin() makes the card
    writable (False: it cannot be), end() read-only again. Returns
    {"state": "current"|"done", "changed": [dirs], "written": [paths],
     "errors": [text], "mark": written or not}"""
    step = step or (lambda *a: None)
    res = {"state": "current", "changed": [], "written": [], "errors": [], "mark": False}
    fw_id, fw = read_set(root)
    mid, mcovers, mtext = read_mark(games)
    if mid == fw_id and not force:
        return res
    res["state"] = "done"
    sections = [(n, g) for n, g in gamerecipe.read_manifest(os.path.join(root, "games", "games.manifest"))
                if n != "image"]
    todo, covers = plan(games, root, fw, mcovers, sections, log)
    new_mark = mark_text(fw_id, covers)
    if not todo and new_mark == mtext:
        return res	# nothing to write, not even the mark
    if not begin():
        res["errors"].append("the card cannot be made writable")
        return res
    try:
        backup = os.path.join(data, "sdk-backup", "recipes", time.strftime("%Y-%m-%d-%H%M%S"))
        for d, writes, leftovers in todo:
            step("game", d)
            try:
                for t in leftovers:
                    os.remove(t)
                    log("%s: %s left by a stop, removed" % (d, os.path.basename(t)))
                for e in writes:
                    target = os.path.join(games, d, e["name"])
                    if os.path.isfile(target):
                        os.makedirs(os.path.join(backup, d), exist_ok=True)
                        shutil.copyfile(target, os.path.join(backup, d, e["name"]))
                    step("write", d, e["name"])
                    write_file(e["src"], target)
                    if md5(target) != e["md5"]:
                        raise OSError("%s: written, but not as the system's" % target)
                    res["written"].append(target)
                    if e["kind"] == "cover":
                        covers[d] = e["sig"]
                    log("%s/%s: the system's now" % (d, e["name"]))
                if writes:
                    res["changed"].append(d)
            except OSError as e:
                res["errors"].append("%s: %s" % (d, e))
                log("%s: %s" % (d, e))
        if os.path.isdir(backup):
            prune_backups(os.path.dirname(backup), current=os.path.basename(backup))
        if not res["errors"]:
            new_mark = mark_text(fw_id, covers)
            if new_mark != mtext:
                try:
                    tmp = os.path.join(games, TMP % MARK)
                    with open(tmp, "w", encoding="utf-8") as f:
                        f.write(new_mark)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, os.path.join(games, MARK))
                    fsync_dir(games)
                    res["mark"] = True
                except OSError as e:
                    res["errors"].append("mark: %s" % e)
    finally:
        end()
    return res
