#!/usr/bin/env python3
"""
Tests of Wine's DirectSound output limiter (board/common/buildroot/package/
wine-wow64/0030, 0031, 0036: DSOUND_Limit() in dlls/dsound/mixer.c) on the
PC, without a board: the function is taken out of a patched Wine tree's
mixer.c as it is, compiled with a stub of the device and run on signals.

  WINE_DSOUND_DIR=<wine tree>/dlls/dsound scripts/test-dsound-limiter.py
      [--mutate] [--file PRE.f32 OUT_PREFIX]

WINE_DSOUND_DIR: the dsound directory of a Wine tree with the patches
applied (Buildroot's build/wine-wow64-*/dlls/dsound after the patch step);
nothing is written there. Without it the test refuses to run.

Checks (the limiter's defaults: ceiling -0.2 dBFS, look-ahead 192 frames,
release 0.3 s; the old ones, -0.2 dBFS / 64 / 0.1 s, and a ceiling of -3 dB,
as keys set them):
  1. quiet material (peaks under the ceiling: music-like noise, sines,
     silence) comes out bit for bit, only later by the look-ahead;
  2. a mix far over full scale (a sine 4x full scale, bursts, a mix of a
     loud bell and a voice) never passes the ceiling, no run of samples at
     it longer than a few frames (no flat tops), and the gain changes
     smoothly (no step over 2 % a frame);
  3. --mutate: the limiter's gain left out of the output; the overload
     checks must fail (the test sees what it tests).
--file: a pre-limiter dump (WINEDSOUND_DUMP: float stereo 48 kHz) through
the old and the new limiter; OUT_PREFIX-old.wav, -new.wav and statistics.
"""
import os
import re
import struct
import subprocess
import sys
import tempfile
import wave

import numpy as np

STUB = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned int UINT; typedef unsigned int DWORD; typedef void *HANDLE;
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define LIMIT_AHEAD_MAX 256
#define LIMIT_CHANNELS 8
#define WARN(...)
#define MAX_PATH 260
typedef struct { UINT nChannels, nSamplesPerSec; } WFX;
typedef struct {
    WFX *pwfx;
    UINT limiter_channels, limiter_ahead, limiter_pos, limiter_head, limiter_count, limiter_frame;
    float limiter_env, limiter_sum;
    float limiter_delay[LIMIT_AHEAD_MAX * LIMIT_CHANNELS];
    float limiter_min[LIMIT_AHEAD_MAX];
    float limiter_dq[LIMIT_AHEAD_MAX + 1];
    UINT limiter_dq_frame[LIMIT_AHEAD_MAX + 1];
    HANDLE mix_dump;
} DirectSoundDevice;
static float ds_mix_gain = 1.0f, ds_limit_ceiling, ds_limit_release;
static UINT ds_limit_ahead;
static char ds_mix_dump[MAX_PATH];
%(defines)s
%(code)s
/* limit CEILING_DB AHEAD RELEASE CHANNELS < float frames > float frames */
int main(int argc, char **argv)
{
    static WFX wfx;
    static DirectSoundDevice dev;
    static float buf[480 * 8];
    size_t n;

    ds_limit_ceiling = powf(10.0f, atof(argv[1]) / 20.0f);
    ds_limit_ahead = atoi(argv[2]);
    ds_limit_release = atof(argv[3]);
    wfx.nChannels = atoi(argv[4]);
    wfx.nSamplesPerSec = 48000;
    dev.pwfx = &wfx;
    /* the mixer's periods: 480 frames at a time, as Wine's 10 ms */
    while ((n = fread(buf, sizeof(float) * wfx.nChannels, 480, stdin)) > 0) {
        DSOUND_Limit(&dev, buf, n);
        fwrite(buf, sizeof(float) * wfx.nChannels, n, stdout);
    }
    return 0;
}
"""

OLD = ("-0.2", "64", "0.1")	# before 2026-11-29 (patch 0031)
NEW = ("-0.2", "192", "0.3")	# the defaults since (patch 0036)
LOW = ("-3", "192", "0.3")	# LimitCeiling -3 (WINEDSOUND_LIMIT_CEILING=-3)
failures = []


def check(name, ok, detail=""):
    print("%-70s %s %s" % (name, "ok" if ok else "FAIL", "" if ok else detail), flush=True)
    if not ok:
        failures.append(name)


def extract(mixer):
    src = open(mixer, encoding="utf-8").read()
    out = []
    for fn in ("DSOUND_DumpMix", "DSOUND_Limit"):
        m = re.search(r"^static void %s\(.*?^}\n" % fn, src, re.S | re.M)
        if not m:
            sys.exit("test-dsound-limiter: %s not in %s (patch 0036 not applied?)" % (fn, mixer))
        out.append(m.group(0))
    defines = "\n".join(re.findall(r"^#define LIMIT_DQ .*$", src, re.M))
    code = "\n".join(out)
    # the dump writes a file through Windows' calls: not in these tests
    code = re.sub(r"(static void DSOUND_DumpMix\([^)]*\)\n\{).*?^}\n", r"\1\n    (void)device; (void)buf; (void)frames;\n}\n",
                  code, flags=re.S | re.M)
    return defines, code


def build(work, mutate):
    d = os.environ.get("WINE_DSOUND_DIR")
    if not d:
        sys.exit("test-dsound-limiter: set WINE_DSOUND_DIR to a patched Wine tree's dlls/dsound (refused)")
    mixer = os.path.join(d, "mixer.c")
    if not os.path.isfile(mixer):
        sys.exit("test-dsound-limiter: %s: no such file" % mixer)
    defines, code = extract(mixer)
    if mutate:
        code2 = code.replace("buf[c] = held[c] * gain;", "buf[c] = held[c];")
        if code2 == code:
            sys.exit("test-dsound-limiter: the mutation's line is not in DSOUND_Limit")
        code = code2
    c = os.path.join(work, "limit.c")
    with open(c, "w") as f:
        f.write(STUB % {"defines": defines, "code": code})
    exe = os.path.join(work, "limit")
    subprocess.run(["gcc", "-O2", "-std=gnu99", "-o", exe, c, "-lm"], check=True)
    return exe


def run(exe, sig, params, channels=2):
    r = subprocess.run([exe, *params, str(channels)], input=sig.astype("<f4").tobytes(), capture_output=True,
                       check=True)
    return np.frombuffer(r.stdout, dtype="<f4").reshape(-1, channels)


def longest_run(mask):
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def tests(exe):
    fs = 48000
    t = np.arange(fs * 3) / fs
    rng = np.random.default_rng(7)
    for label, params in (("new", NEW), ("old", OLD), ("ceiling -3", LOW)):
        ceiling = 10 ** (float(params[0]) / 20)
        ahead = int(params[1])
        # 1. quiet: under the ceiling -> bit for bit, later by `ahead`
        music = 0.25 * np.sin(2 * np.pi * 220 * t) + 0.1 * rng.standard_normal(len(t)).clip(-3, 3) / 3
        music *= 0.99 * ceiling / np.abs(music).max()
        quiet = np.stack([music, 0.5 * music], axis=1).astype(np.float32)
        quiet[fs:fs + 2000] = 0
        out = run(exe, quiet, params)
        same = np.array_equal(out[ahead:], quiet[:len(quiet) - ahead])
        check("%s: quiet material (peak %.3f) bit for bit, %d frames later" % (label, np.abs(quiet).max(), ahead),
              same, "max diff %g" % np.abs(out[ahead:] - quiet[:len(quiet) - ahead]).max())
        # 2. overload: a sine at 4x full scale, bursts, a loud bell over a voice
        bell = np.exp(-3 * t) * (np.sin(2 * np.pi * 1450 * t) + 0.6 * np.sin(2 * np.pi * 3900 * t))
        voice = 0.9 * np.sin(2 * np.pi * 180 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
        bursts = np.where((t % 0.5) < 0.05, 3.0, 0.2) * np.sin(2 * np.pi * 440 * t)
        for name, sig in (("sine 4x full scale", 4 * np.sin(2 * np.pi * 300 * t)),
                          ("bursts 3x full scale", bursts),
                          ("bell over a voice", bell + voice)):
            st = np.stack([sig, -sig], axis=1).astype(np.float32)
            out = run(exe, st, params)
            peak = float(np.abs(out).max())
            at = np.abs(out[:, 0]) >= ceiling * 0.999
            check("%s: %s: never over the ceiling %.3f" % (label, name, ceiling), peak <= ceiling * 1.0001,
                  "peak %.4f" % peak)
            check("%s: %s: no flat top (run at the ceiling <= 4)" % (label, name), longest_run(at) <= 4,
                  "run %d" % longest_run(at))
            # the gain: output / input (delayed) where the input is not tiny
            src = st[: len(st) - ahead, 0]
            o = out[ahead:, 0]
            ok = np.abs(src) > 0.05
            g = np.ones(len(src))
            g[ok] = o[ok] / src[ok]
            pair = ok[1:] & ok[:-1]	# two frames in a row with a gain to see
            step = float(np.abs(np.diff(g))[pair].max()) if pair.any() else 0.0
            check("%s: %s: the gain changes smoothly (step %.4f <= 0.02)" % (label, name, step), step <= 0.02,
                  "step %.4f" % step)


def wav(path, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(np.clip(np.round(x * 32767), -32768, 32767).astype("<i2").tobytes())


def from_file(exe, path, prefix):
    pre = np.fromfile(path, dtype="<f4").reshape(-1, 2)
    for label, params in (("old", OLD), ("new", NEW), ("ceiling-3", LOW)):
        ceiling = 10 ** (float(params[0]) / 20)
        ahead = int(params[1])
        out = run(exe, pre, params)
        src = pre[: len(pre) - ahead]
        o = out[ahead:]
        a = np.abs(src).max(axis=1)
        mask = a > 1e-3
        g = np.ones(len(src))
        g[mask] = np.abs(o[mask]).max(axis=1) / a[mask]
        limited = (g < 0.999).sum()
        print("%s: peak in %.3f out %.3f; frames limited %d (%.2f %%), least gain %.3f (%.1f dB), "
              "frames under -1 dB %d" % (label, np.abs(pre).max(), np.abs(out).max(), limited,
                                         100.0 * limited / len(g), g.min(), 20 * np.log10(g.min()),
                                         (g < 10 ** (-1 / 20)).sum()))
        if prefix:
            wav("%s-%s.wav" % (prefix, label), out)
    if prefix:
        wav("%s-pre.wav" % prefix, np.clip(pre, -1, 1))


def main():
    mutate = "--mutate" in sys.argv
    with tempfile.TemporaryDirectory(prefix="dsound-limiter-") as work:
        exe = build(work, mutate)
        if "--file" in sys.argv:
            i = sys.argv.index("--file")
            from_file(exe, sys.argv[i + 1], sys.argv[i + 2] if len(sys.argv) > i + 2 else None)
            return
        tests(exe)
    if mutate:
        # the overload checks must have failed, the quiet ones passed
        over = [f for f in failures if "ceiling" in f or "flat top" in f]
        print("mutation: %d overload checks failed (must be > 0)" % len(over))
        sys.exit(0 if over else 1)
    if failures:
        print("FAILED: %d" % len(failures))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    main()
