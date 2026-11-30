#!/usr/bin/env python3
"""
Tests of the GO Ultra's codec headroom (docs/game-fixes-plan.md, "A"): its
two places, alsa-lib's (board/ogu/buildroot/rootfs-overlay/etc/asound.conf)
and bare_app's (apps/bare_app/src/platforms/ogu.c, AUDIO_HEADROOM), on the
PC with its own alsa-lib (libasound.so.2, through ctypes), nothing of the
system's configuration used but alsa-lib's base file:

  1. the file parses; "default" is a plug over "speaker_mix" (Windows
     games: WINEALSA_DEVICE=default), over BARE_APP_ALSA_DEFAULT when that
     is set (bare_app_loop: a Windows game into the loopback);
  2. "speaker" (native games, the media player: speaker:CARD=c,DEV=d)
     expands, with ALSA_CARD / ALSA_PCM_DEVICE set (0/0, 1/0, 2/3) and
     without them (0/0), into plug -> route -> hw of that card and device:
     no dmix (or any other plugin fixing a rate) anywhere under it, no rate
     or format set: the device plays the program's own rate;
  3. "speaker_mix" expands into plug -> route -> dmix -> hw of that card
     and device, the dmix as Windows games had the device before it
     (S32_LE, 48000 Hz, periods of 480 frames, 1920 in all), its ipc_key
     not the loopback's dmix's (alsa-lib's defaults.pcm.ipc_key), root's;
  4. in both the route's table is the gain on both channels and nothing
     across them; the gain is under 1, the same in both and equal to
     bare_app's AUDIO_HEADROOM, which ogu.c gives its interface sounds'
     device and game_pcm_gain;
  5. played through "speaker" with its hw replaced by a file (a WAV over
     the null PCM, which takes any rate), 44100 Hz S16 comes out at 44100
     Hz, every sample the input's times the gain (no resampling);
  6. --mutate: copies of asound.conf with the gain at 1.0 (both, then one
     name), with speaker going through the dmix (as before r15), with
     speaker's plug at a fixed 48000 Hz, with "default" over "speaker" (no
     dmix for Windows games), each must fail its checks.

Run: python3 scripts/test-asound-conf.py [--mutate]
"""
import ctypes
import math
import os
import re
import struct
import sys
import tempfile
import wave

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(SDK, "board", "ogu", "buildroot", "rootfs-overlay", "etc", "asound.conf")
OGU_C = os.path.join(SDK, "apps", "bare_app", "src", "platforms", "ogu.c")
ALSA_BASE = "/usr/share/alsa/alsa.conf"
TMP = os.path.expanduser("~/.cache")
failures = []


def check(name, ok, detail=""):
    print("%-78s %s %s" % (name, "ok" if ok else "FAIL", "" if ok else detail), flush=True)
    if not ok:
        failures.append(name)


class Alsa:
    def __init__(self):
        self.l = ctypes.CDLL("libasound.so.2")
        v = ctypes.c_void_p
        self.l.snd_config_get_id.argtypes = [v, ctypes.POINTER(ctypes.c_char_p)]
        self.l.snd_config_search.argtypes = [v, ctypes.c_char_p, ctypes.POINTER(v)]
        self.l.snd_config_get_string.argtypes = [v, ctypes.POINTER(ctypes.c_char_p)]
        self.l.snd_config_get_integer.argtypes = [v, ctypes.POINTER(ctypes.c_long)]
        self.l.snd_config_get_real.argtypes = [v, ctypes.POINTER(ctypes.c_double)]
        self.l.snd_config_get_type.argtypes = [v]
        self.l.snd_config_search_definition.argtypes = [v, ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(v)]
        self.l.snd_config_delete.argtypes = [v]
        self.l.snd_config_iterator_first.argtypes = [v]
        self.l.snd_config_iterator_first.restype = v
        self.l.snd_config_iterator_next.argtypes = [v]
        self.l.snd_config_iterator_next.restype = v
        self.l.snd_config_iterator_end.argtypes = [v]
        self.l.snd_config_iterator_end.restype = v
        self.l.snd_config_iterator_entry.argtypes = [v]
        self.l.snd_config_iterator_entry.restype = v
        self.l.snd_pcm_open.argtypes = [ctypes.POINTER(v), ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        self.l.snd_pcm_set_params.argtypes = [v, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                                              ctypes.c_int, ctypes.c_uint]
        self.l.snd_pcm_writei.argtypes = [v, ctypes.c_void_p, ctypes.c_ulong]
        self.l.snd_pcm_writei.restype = ctypes.c_long
        self.l.snd_pcm_drain.argtypes = [v]
        self.l.snd_pcm_close.argtypes = [v]

    def load(self, conf_text, keep=False):
        """the configuration: alsa-lib's base file without its hooks (the
        PC's /etc/asound.conf, conf.d: not the board's), then conf_text;
        keep: the file stays (snd_pcm_open reads it again), self.path"""
        with open(ALSA_BASE) as f:
            base = f.read()
        i = base.index("@hooks [")
        depth, j = 0, i
        while True:
            c = base[j]
            depth += c == "["
            depth -= c == "]"
            j += 1
            if c == "]" and depth == 0:
                break
        top = tempfile.NamedTemporaryFile("w", suffix=".conf", dir=TMP, delete=False)
        top.write("%s\n%s\n" % (base[:i] + base[j:], conf_text))
        top.close()
        os.environ["ALSA_CONFIG_PATH"] = top.name
        self.l.snd_config_update_free_global()
        r = self.l.snd_config_update()
        self.path = top.name
        if not keep:
            os.unlink(top.name)
        return r >= 0

    def top(self):
        return ctypes.c_void_p.in_dll(self.l, "snd_config")

    def define(self, name):
        out = ctypes.c_void_p()
        r = self.l.snd_config_search_definition(self.top(), b"pcm", name.encode(), ctypes.byref(out))
        return out if r >= 0 else None

    def value(self, n):
        t = self.l.snd_config_get_type(n)
        if t == 0:	# integer
            v = ctypes.c_long()
            self.l.snd_config_get_integer(n, ctypes.byref(v))
            return v.value
        if t == 2:	# real
            v = ctypes.c_double()
            self.l.snd_config_get_real(n, ctypes.byref(v))
            return v.value
        if t == 3:	# string
            v = ctypes.c_char_p()
            self.l.snd_config_get_string(n, ctypes.byref(v))
            return v.value.decode()
        return n	# compound

    def get(self, node, key):
        n = ctypes.c_void_p()
        if self.l.snd_config_search(node, key.encode(), ctypes.byref(n)) < 0:
            return None
        return self.value(n)

    def leaves(self, node, path=""):
        """every (path, value) under a compound node"""
        out = []
        if self.l.snd_config_get_type(node) != 1024:	# not SND_CONFIG_TYPE_COMPOUND
            return [(path, self.value(node))]
        i, end = self.l.snd_config_iterator_first(node), self.l.snd_config_iterator_end(node)
        while i != end:
            e = self.l.snd_config_iterator_entry(i)
            ident = ctypes.c_char_p()
            self.l.snd_config_get_id(e, ctypes.byref(ident))
            out += self.leaves(ctypes.c_void_p(e), (path + "." if path else "") + ident.value.decode())
            i = self.l.snd_config_iterator_next(i)
        return out


def headroom_c():
    with open(OGU_C) as f:
        src = f.read()
    m = re.search(r"#define AUDIO_HEADROOM ([0-9.]+)f", src)
    uses = len(re.findall(r"=\s*AUDIO_HEADROOM\b", src))
    return (float(m.group(1)) if m else None), uses


def card_of(v):
    return int(v) if isinstance(v, (int, str)) and str(v).isdigit() else v


ENVS = (({}, (0, 0)), ({"ALSA_CARD": "0", "ALSA_PCM_DEVICE": "0"}, (0, 0)),
        ({"ALSA_CARD": "1", "ALSA_PCM_DEVICE": "0"}, (1, 0)),
        ({"ALSA_CARD": "2", "ALSA_PCM_DEVICE": "3"}, (2, 3)))


def table(a, s, label, what):
    t00, t11 = a.get(s, "slave.pcm.ttable.0.0"), a.get(s, "slave.pcm.ttable.1.1")
    cross = a.get(s, "slave.pcm.ttable.0.1"), a.get(s, "slave.pcm.ttable.1.0")
    check("%s: %s: the same gain on both channels, none across" % (label, what),
          isinstance(t00, float) and t00 == t11 and cross == (None, None), str((t00, t11, cross)))
    return t00


def structure(a, label):
    d = a.define("default")
    mix_name = d is not None and a.get(d, "slave.pcm")
    check("%s: default is a plug over \"speaker_mix\" (Windows games: the dmix)" % label,
          d is not None and a.get(d, "type") == "plug" and mix_name == "speaker_mix",
          str(d and (a.get(d, "type"), mix_name)))
    # bare_app's Windows games into the loopback: BARE_APP_ALSA_DEFAULT
    os.environ["BARE_APP_ALSA_DEFAULT"] = "bare_app_loop"
    d = a.define("default")
    check("%s: default with BARE_APP_ALSA_DEFAULT=bare_app_loop is a plug over it" % label,
          d is not None and a.get(d, "slave.pcm") == "bare_app_loop", str(d and a.get(d, "slave.pcm")))
    del os.environ["BARE_APP_ALSA_DEFAULT"]
    gains = {"speaker": [], "default": []}
    for env, want in ENVS:
        for k in ("ALSA_CARD", "ALSA_PCM_DEVICE"):
            os.environ.pop(k, None)
        os.environ.update(env)
        where = env and "%s/%s" % (env["ALSA_CARD"], env["ALSA_PCM_DEVICE"]) or "no ALSA_CARD"
        # native games, the media player: straight onto hw, at their rate
        s = a.define("speaker")
        chain = s and (a.get(s, "type"), a.get(s, "slave.pcm.type"), a.get(s, "slave.pcm.slave.pcm.type"),
                       card_of(a.get(s, "slave.pcm.slave.pcm.card")), a.get(s, "slave.pcm.slave.pcm.device"))
        check("%s: speaker (%s): plug -> route -> hw %s" % (label, where, want),
              chain is not None and chain[:3] == ("plug", "route", "hw") and chain[3:] == want, str(chain))
        if s:
            leaves = a.leaves(s)
            fixed = [(p, v) for p, v in leaves
                     if (p.endswith("type") and v not in ("plug", "route", "hw"))
                     or re.search(r"(^|\.)(rate|format|channels|period_size|buffer_size|period_time|"
                                  r"buffer_time|rate_converter)$", p)]
            check("%s: speaker (%s): no dmix, no rate or format fixed under it" % (label, where),
                  not fixed, str(fixed))
            gains["speaker"].append(table(a, s, label, "speaker (%s)" % where))
        # Windows games: "default" = speaker_mix, the dmix
        m = a.define(mix_name or "speaker_mix")
        dm = "slave.pcm.slave.pcm"
        chain = m and (a.get(m, "type"), a.get(m, "slave.pcm.type"), a.get(m, dm + ".type"),
                       a.get(m, dm + ".slave.pcm.type"),
                       card_of(a.get(m, dm + ".slave.pcm.card")), a.get(m, dm + ".slave.pcm.device"))
        check("%s: default's %s (%s): plug -> route -> dmix -> hw %s" % (label, mix_name, where, want),
              chain is not None and chain[:4] == ("plug", "route", "dmix", "hw") and chain[4:] == want,
              str(chain))
        if m:
            dmix = tuple(a.get(m, dm + k) for k in (".slave.format", ".slave.rate", ".slave.channels",
                                                     ".slave.period_size", ".slave.buffer_size"))
            check("%s: default (%s): the dmix at S32_LE, 48000 Hz, 2 channels, 480/1920 frames" % (label, where),
                  dmix == ("S32_LE", 48000, 2, 480, 1920), str(dmix))
            key, perm = a.get(m, dm + ".ipc_key"), a.get(m, dm + ".ipc_perm")
            loop_key = a.get(a.top(), "defaults.pcm.ipc_key")
            check("%s: default (%s): its own ipc_key (not the loopback dmix's %s), root's" % (label, where, loop_key),
                  isinstance(key, int) and key != loop_key and perm in (384, "0600"), str((key, perm)))
            gains["default"].append(table(a, m, label, "default (%s)" % where))
        # the explicit form bare_app gives native games: speaker:CARD=c,DEV=d
        e = a.define("speaker:CARD=%d,DEV=%d" % want)
        check("%s: speaker:CARD=%d,DEV=%d names that device" % ((label,) + want),
              e is not None and (str(a.get(e, "slave.pcm.slave.pcm.card")), a.get(e, "slave.pcm.slave.pcm.device"))
              == (str(want[0]), want[1]))
    for k in ("ALSA_CARD", "ALSA_PCM_DEVICE"):
        os.environ.pop(k, None)
    return gains


def gains_check(gains, label):
    g, uses = headroom_c()
    sp = gains["speaker"][0] if gains["speaker"] and isinstance(gains["speaker"][0], float) else None
    df = gains["default"][0] if gains["default"] and isinstance(gains["default"][0], float) else None
    check("%s: the gain is a headroom (under 1, over 0.5)" % label,
          sp is not None and 0.5 < sp < 1.0, str(sp))
    check("%s: speaker's and default's gains are one" % label,
          sp is not None and df is not None and sp == df, "%s vs %s" % (sp, df))
    check("%s: asound.conf's gain is bare_app's AUDIO_HEADROOM (%s)" % (label, g),
          sp is not None and g is not None and abs(sp - g) < 1e-6, "%s vs %s" % (sp, g))
    check("%s: ogu.c gives it its interface sounds' device and game_pcm_gain" % label, uses == 2, str(uses))


HW_RE = re.compile(r"type hw\s+card \$CARD\s+device \$DEV")


def through(conf_text, label, rate=44100):
    """speaker with its hw a WAV file over null (any rate): what a native
    game's 44.1 kHz becomes"""
    out = os.path.join(TMP, "test-asound-conf-%d.wav" % os.getpid())
    spk = conf_text[conf_text.index("pcm.speaker {"):]
    spk = spk[:block_end(spk)]
    tapped = conf_text.replace(spk, HW_RE.sub(
        'type file\n\t\t\tfile "%s"\n\t\t\tformat "wav"\n\t\t\tslave.pcm "null"' % out, spk, count=1))
    a = Alsa()
    if not a.load(tapped, keep=True):
        os.unlink(a.path)
        check("%s: speaker over a file parses" % label, False)
        return
    n = rate // 10
    pcm_in = [int(16000 * math.sin(2 * math.pi * 1000 * i / rate)) for i in range(n)]
    frames = struct.pack("<%dh" % (2 * n), *[v for s in pcm_in for v in (s, -s)])
    p = ctypes.c_void_p()
    r = a.l.snd_pcm_open(ctypes.byref(p), b"speaker", 0, 0)
    ok = r >= 0 and a.l.snd_pcm_set_params(p, 2, 3, 2, rate, 1, 100000) >= 0	# S16_LE, RW interleaved, resampling allowed (as a game opens it)
    ok = ok and a.l.snd_pcm_writei(p, frames, n) == n
    if r >= 0:
        a.l.snd_pcm_drain(p)
        a.l.snd_pcm_close(p)
    os.unlink(a.path)
    check("%s: speaker over a file opens at %d Hz and takes the frames" % (label, rate), ok, str(r))
    try:
        w = wave.open(out)
        got_rate, data = w.getframerate(), w.readframes(w.getnframes())
        width = w.getsampwidth()
        w.close()
    except (OSError, EOFError, wave.Error) as e:
        check("%s: the file is a WAV" % label, False, str(e))
        return
    finally:
        if os.path.exists(out):
            os.unlink(out)
    check("%s: the device gets %d Hz (not resampled)" % (label, rate), got_rate == rate, str(got_rate))
    g, _ = headroom_c()
    vals = struct.unpack("<%d%s" % (len(data) // width, {2: "h", 4: "i"}[width]), data)
    scale = 1 << (8 * width - 16)
    want = [v for s in pcm_in for v in (s * g, -s * g)]
    err = max((abs(vals[i] / scale - want[i]) for i in range(min(len(vals), len(want)))), default=1e9)
    check("%s: every sample is the input's times %.3f (within 1 LSB)" % (label, g),
          len(vals) == len(want) and err <= 1.0, "frames %d/%d, max error %.2f" % (len(vals) // 2, n, err))


def block_end(text):
    depth = 0
    for i, c in enumerate(text):
        depth += c == "{"
        depth -= c == "}"
        if c == "}" and depth == 0:
            return i + 1
    return len(text)


def run(conf_text, label):
    a = Alsa()
    check("%s: the file parses with alsa-lib's base" % label, a.load(conf_text))
    gains_check(structure(a, label), label)
    through(conf_text, label)


def mutations(text):
    spk = text[text.index("pcm.speaker {"):]
    spk = spk[:block_end(spk)]
    mix = text[text.index("pcm.speaker_mix {"):]
    mix = mix[:block_end(mix)]
    return [
        ("gain 1.0 in both", text.replace("0.708", "1.0"), ("headroom", "AUDIO_HEADROOM", "times")),
        ("speaker's gain 1.0 only", text.replace(spk, spk.replace("0.708", "1.0")),
         ("gains are one", "headroom", "times")),
        ("speaker through the dmix (as before r15)", text.replace(spk, mix.replace("pcm.speaker_mix {", "pcm.speaker {")),
         ("plug -> route -> hw", "no dmix")),
        ("speaker's plug at a fixed 48000 Hz", text.replace(spk, spk.replace("\ttype plug\n\tslave.pcm {",
                                                                         "\ttype plug\n\tslave.rate 48000\n\tslave.pcm {")),
         ("no rate or format", "not resampled")),
        ("default over speaker (no dmix for Windows games)",
         text.replace('default "speaker_mix"', 'default "speaker"'), ("over \"speaker_mix\"", "-> dmix ->")),
    ]


def main():
    with open(CONF) as f:
        text = f.read()
    if "--mutate" in sys.argv:
        bad = 0
        for name, mutated, expect in mutations(text):
            if mutated == text:
                print("mutation %s: the text did not change" % name)
                bad += 1
                continue
            del failures[:]
            run(mutated, "mutated")
            hit = [f for f in failures if any(e in f for e in expect)]
            print("mutation %s: %d checks failed (must be > 0)" % (name, len(hit)))
            bad += not hit
        sys.exit(1 if bad else 0)
    run(text, "asound.conf")
    if failures:
        print("FAILED: %d" % len(failures))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    main()
