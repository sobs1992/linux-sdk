#!/usr/bin/env python3
"""
Tests of the GO Ultra's codec headroom (docs/game-fixes-plan.md, "A"): its
two places, alsa-lib's (board/ogu/buildroot/rootfs-overlay/etc/asound.conf)
and bare_app's (apps/bare_app/src/platforms/ogu.c, AUDIO_HEADROOM), on the
PC with its own alsa-lib (libasound.so.2, through ctypes), nothing of the
system's configuration used but alsa-lib's base file:

  1. the file parses; "default" is a plug over "speaker";
  2. "speaker" expands, with ALSA_CARD / ALSA_PCM_DEVICE set (0/0, 1/0,
     2/3) and without them (0/0), into plug -> route -> dmix -> hw of that
     card and device, the route's table the gain on both channels and
     nothing across them; the dmix as the games had the device before it
     (S32_LE, 48000 Hz, periods of 480 frames, 1920 in all), its ipc_key
     not the loopback's dmix's (alsa-lib's defaults.pcm.ipc_key), root's;
  3. that gain is under 1 and equal to bare_app's AUDIO_HEADROOM, which
     ogu.c gives its interface sounds' device and game_pcm_gain;
  4. --mutate: a copy of asound.conf with the table at 1.0 must fail 3.

Run: python3 scripts/test-asound-conf.py [--mutate]
"""
import ctypes
import os
import re
import sys
import tempfile

SDK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(SDK, "board", "ogu", "buildroot", "rootfs-overlay", "etc", "asound.conf")
OGU_C = os.path.join(SDK, "apps", "bare_app", "src", "platforms", "ogu.c")
ALSA_BASE = "/usr/share/alsa/alsa.conf"
failures = []


def check(name, ok, detail=""):
    print("%-72s %s %s" % (name, "ok" if ok else "FAIL", "" if ok else detail), flush=True)
    if not ok:
        failures.append(name)


class Alsa:
    def __init__(self):
        self.l = ctypes.CDLL("libasound.so.2")
        self.l.snd_config_get_id.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
        self.l.snd_config_search.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        self.l.snd_config_get_string.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
        self.l.snd_config_get_integer.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long)]
        self.l.snd_config_get_real.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double)]
        self.l.snd_config_get_type.argtypes = [ctypes.c_void_p]
        self.l.snd_config_search_definition.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p,
                                                        ctypes.POINTER(ctypes.c_void_p)]
        self.l.snd_config_delete.argtypes = [ctypes.c_void_p]

    def load(self, conf_text):
        """the configuration: alsa-lib's base file without its hooks (the
        PC's /etc/asound.conf, conf.d: not the board's), then conf_text"""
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
        top = tempfile.NamedTemporaryFile("w", suffix=".conf", dir=os.path.expanduser("~/.cache"), delete=False)
        top.write("%s\n%s\n" % (base[:i] + base[j:], conf_text))
        top.close()
        os.environ["ALSA_CONFIG_PATH"] = top.name
        self.l.snd_config_update_free_global()
        r = self.l.snd_config_update()
        os.unlink(top.name)
        return r >= 0

    def top(self):
        return ctypes.c_void_p.in_dll(self.l, "snd_config")

    def define(self, name):
        out = ctypes.c_void_p()
        r = self.l.snd_config_search_definition(self.top(), b"pcm", name.encode(), ctypes.byref(out))
        return out if r >= 0 else None

    def get(self, node, key):
        n = ctypes.c_void_p()
        if self.l.snd_config_search(node, key.encode(), ctypes.byref(n)) < 0:
            return None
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


def headroom_c():
    with open(OGU_C) as f:
        src = f.read()
    m = re.search(r"#define AUDIO_HEADROOM ([0-9.]+)f", src)
    uses = len(re.findall(r"=\s*AUDIO_HEADROOM\b", src))
    return (float(m.group(1)) if m else None), uses


def run(conf_text, label):
    a = Alsa()
    check("%s: the file parses with alsa-lib's base" % label, a.load(conf_text))
    d = a.define("default")
    check("%s: default is a plug over \"speaker\"" % label,
          d is not None and a.get(d, "type") == "plug" and a.get(d, "slave.pcm") == "speaker",
          str(d and (a.get(d, "type"), a.get(d, "slave.pcm"))))
    # bare_app's Windows games into the loopback: BARE_APP_ALSA_DEFAULT
    os.environ["BARE_APP_ALSA_DEFAULT"] = "bare_app_loop"
    d = a.define("default")
    check("%s: default with BARE_APP_ALSA_DEFAULT=bare_app_loop is a plug over it" % label,
          d is not None and a.get(d, "slave.pcm") == "bare_app_loop", str(d and a.get(d, "slave.pcm")))
    del os.environ["BARE_APP_ALSA_DEFAULT"]
    gains = []
    for env, want in (({}, (0, 0)), ({"ALSA_CARD": "0", "ALSA_PCM_DEVICE": "0"}, (0, 0)),
                      ({"ALSA_CARD": "1", "ALSA_PCM_DEVICE": "0"}, (1, 0)),
                      ({"ALSA_CARD": "2", "ALSA_PCM_DEVICE": "3"}, (2, 3))):
        for k in ("ALSA_CARD", "ALSA_PCM_DEVICE"):
            os.environ.pop(k, None)
        os.environ.update(env)
        s = a.define("speaker")
        dm = "slave.pcm.slave.pcm"
        chain = s and (a.get(s, "type"), a.get(s, "slave.pcm.type"), a.get(s, dm + ".type"),
                       a.get(s, dm + ".slave.pcm.type"),
                       a.get(s, dm + ".slave.pcm.card"), a.get(s, dm + ".slave.pcm.device"))
        card = chain and chain[4]
        card = int(card) if isinstance(card, (int, str)) and str(card).isdigit() else card
        check("%s: speaker with %s: plug -> route -> dmix -> hw %s" % (label, env or "no ALSA_CARD", want),
              chain is not None and chain[:4] == ("plug", "route", "dmix", "hw") and (card, chain[5]) == want,
              str(chain))
        if s:
            dmix = tuple(a.get(s, dm + k) for k in (".slave.format", ".slave.rate", ".slave.channels",
                                                     ".slave.period_size", ".slave.buffer_size"))
            check("%s: speaker %s: the dmix at S32_LE, 48000 Hz, 2 channels, 480/1920 frames" % (label, want),
                  dmix == ("S32_LE", 48000, 2, 480, 1920), str(dmix))
            key, perm = a.get(s, dm + ".ipc_key"), a.get(s, dm + ".ipc_perm")
            loop_key = a.get(a.top(), "defaults.pcm.ipc_key")
            check("%s: speaker %s: its own ipc_key (not the loopback dmix's %s), root's" % (label, want, loop_key),
                  isinstance(key, int) and key != loop_key and perm in (384, "0600"), str((key, perm)))
        if s:
            t00, t11 = a.get(s, "slave.pcm.ttable.0.0"), a.get(s, "slave.pcm.ttable.1.1")
            cross = a.get(s, "slave.pcm.ttable.0.1"), a.get(s, "slave.pcm.ttable.1.0")
            gains.append((t00, t11))
            check("%s: speaker %s: the same gain on both channels, none across" % (label, want),
                  isinstance(t00, float) and t00 == t11 and cross == (None, None), str((t00, t11, cross)))
        # the explicit form bare_app gives SDL games: speaker:CARD=c,DEV=d
        e = a.define("speaker:CARD=%d,DEV=%d" % want)
        check("%s: speaker:CARD=%d,DEV=%d names that device" % ((label,) + want),
              e is not None and (str(a.get(e, "slave.pcm.slave.pcm.slave.pcm.card")),
                                 a.get(e, "slave.pcm.slave.pcm.slave.pcm.device"))
              == (str(want[0]), want[1]))
    g, uses = headroom_c()
    alsa_gain = gains[0][0] if gains and isinstance(gains[0][0], float) else None
    check("%s: the gain is a headroom (under 1, over 0.5)" % label,
          alsa_gain is not None and 0.5 < alsa_gain < 1.0, str(alsa_gain))
    check("%s: asound.conf's gain is bare_app's AUDIO_HEADROOM (%s)" % (label, g),
          alsa_gain is not None and g is not None and abs(alsa_gain - g) < 1e-6, "%s vs %s" % (alsa_gain, g))
    check("%s: ogu.c gives it its interface sounds' device and game_pcm_gain" % label, uses == 2, str(uses))


def main():
    with open(CONF) as f:
        text = f.read()
    if "--mutate" in sys.argv:
        run(text.replace("0.708", "1.0"), "mutated")
        hit = [f for f in failures if "headroom" in f or "AUDIO_HEADROOM" in f]
        print("mutation: %d checks failed (must be > 0)" % len(hit))
        sys.exit(0 if hit else 1)
    run(text, "asound.conf")
    if failures:
        print("FAILED: %d" % len(failures))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    main()
