"""
voicefit.py: a voice of Tales of Monkey Island made shorter, its pitch kept
(chorefit.py's "mixed" mode, games/monkey1/README.md "Russian lines cut
short"). A PC's tool: it needs ffmpeg (its atempo filter, libvorbis) and,
for chapter 1's Speex voices, libspeex; without them available() is False
and chorefit.py gives the line its time in the chore only.

The game's voices are Telltale streams (ERTM, one class):
- .aud: an AudioData header (a float, the length in seconds, at 0x1c) and
  an Ogg Vorbis stream after it (from "OggS");
- .vox: a VoiceData header (a byte, the length, the data's size, samples a
  packet, the rate, the Speex mode, the packets' offsets as a block of
  size and count) and the Speex packets, one frame each.
shorter() decodes one, plays it faster by atempo (WSOLA: the pitch kept),
makes it exactly ceil(samples / tempo) samples (atempo's own count differs
by a few ms: the end cut or given silence), encodes it the same way (the same rate and mode; at
least the bitrate of the original and a fifth: the second encoding's loss
kept small) and gives the stream back with its header's length set.
"""
import ctypes
import ctypes.util
import shutil
import struct
import subprocess

VORBIS_MARGIN = 1.2	# the new stream's nominal bitrate at least this over the original's
SPEEX_MARGIN = 1.2	# the same for Speex (bytes a second)
_vorbis_q = {}		# rate -> [(q, nominal bitrate)]


def available():
    """ffmpeg with atempo and libvorbis here (Speex is checked by speex())"""
    if not shutil.which("ffmpeg"):
        return False
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30)
        f = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return " libvorbis " in r.stdout and " atempo " in f.stdout


def _ff(args, data):
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin"] + args, input=data, capture_output=True)
    if r.returncode:
        raise RuntimeError("ffmpeg: %s" % r.stderr.decode(errors="replace").strip()[-300:])
    return r.stdout


def tempo_filter(t):
    """atempo for a factor T (1 < T <= 2 in one stage)"""
    if not 0.5 <= t <= 2.0:
        raise ValueError("tempo %.3f" % t)
    return "atempo=%.6f" % t


def _fit(raw, frames, width):
    """RAW (WIDTH bytes a sample) made FRAMES samples: cut at the end or silence after"""
    n = frames * width
    return raw[:n] + bytes(max(0, n - len(raw)))


def header_length(d):
    """the length a voice's header says"""
    o = 8 + struct.unpack_from("<I", d, 4)[0] * 12
    if b"OggS" in d[:256]:
        return struct.unpack_from("<f", d, o + 8)[0]
    return struct.unpack_from("<f", d, o + 1)[0]


# ---- .aud: Ogg Vorbis -------------------------------------------------------

def _vorbis_id(ogg):
    i = ogg.find(b"\x01vorbis")
    if i < 0:
        raise ValueError("no Vorbis header")
    _, ch, rate, _, nominal, _ = struct.unpack_from("<IBIiii", ogg, i + 7)
    return ch, rate, nominal


def vorbis_quality(rate, channels, nominal):
    """the lowest libvorbis quality (0-10) whose nominal bitrate at RATE is
    at least the original's NOMINAL and VORBIS_MARGIN"""
    key = (rate, channels)
    if key not in _vorbis_q:
        _vorbis_q[key] = []
        for q in range(11):
            o = _ff(["-f", "lavfi", "-i", "anullsrc=r=%d:cl=%s:d=0.1" % (rate, "mono" if channels == 1 else "stereo"),
                     "-c:a", "libvorbis", "-q:a", str(q), "-f", "ogg", "-"], b"")
            _vorbis_q[key].append((q, _vorbis_id(o)[2]))
    for q, nom in _vorbis_q[key]:
        if nom >= nominal * VORBIS_MARGIN:
            return q
    return 10


def _aud(d, t, tempo):
    i = d.find(b"OggS")
    head, ogg = d[:i], d[i:]
    ch, rate, nominal = _vorbis_id(ogg)
    pcm = _ff(["-i", "-", "-f", "f32le", "-ac", str(ch), "-ar", str(rate), "-"], ogg)
    n_old = len(pcm) // (4 * ch)
    n_new = -(-n_old * 1000000 // round(t * 1000000))
    fast = _ff(["-f", "f32le", "-ac", str(ch), "-ar", str(rate), "-i", "-", "-af", tempo(n_old / n_new),
                "-f", "f32le", "-"], pcm)
    fast = _fit(fast, n_new, 4 * ch)
    out = _ff(["-f", "f32le", "-ac", str(ch), "-ar", str(rate), "-i", "-", "-c:a", "libvorbis",
               "-q:a", str(vorbis_quality(rate, ch, nominal)), "-fflags", "+bitexact", "-flags:a", "+bitexact",
               "-map_metadata", "-1", "-f", "ogg", "-"], fast)
    head = bytearray(head)
    o = 8 + struct.unpack_from("<I", head, 4)[0] * 12
    struct.pack_into("<f", head, o + 8, header_length(d) * n_new / n_old)
    return bytes(head) + out, n_old, n_new, rate


# ---- .vox: Speex frames -----------------------------------------------------

class _Bits(ctypes.Structure):
    _fields_ = [("chars", ctypes.c_char_p), ("nbBits", ctypes.c_int), ("charPtr", ctypes.c_int),
                ("bitPtr", ctypes.c_int), ("owner", ctypes.c_int), ("overflow", ctypes.c_int),
                ("buf_size", ctypes.c_int), ("reserved1", ctypes.c_int), ("reserved2", ctypes.c_void_p)]


_sp = None


def speex():
    """libspeex, or None"""
    global _sp
    if _sp is None:
        name = ctypes.util.find_library("speex")
        if not name:
            _sp = False
            return None
        s = ctypes.CDLL(name)
        s.speex_lib_get_mode.restype = ctypes.c_void_p
        s.speex_decoder_init.restype = ctypes.c_void_p
        s.speex_decoder_init.argtypes = [ctypes.c_void_p]
        s.speex_encoder_init.restype = ctypes.c_void_p
        s.speex_encoder_init.argtypes = [ctypes.c_void_p]
        s.speex_decoder_destroy.argtypes = [ctypes.c_void_p]
        s.speex_encoder_destroy.argtypes = [ctypes.c_void_p]
        s.speex_encoder_ctl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        s.speex_decoder_ctl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        s.speex_decode_int.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Bits), ctypes.POINTER(ctypes.c_short)]
        s.speex_encode_int.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_short), ctypes.POINTER(_Bits)]
        s.speex_bits_read_from.argtypes = [ctypes.POINTER(_Bits), ctypes.c_char_p, ctypes.c_int]
        s.speex_bits_init.argtypes = [ctypes.POINTER(_Bits)]
        s.speex_bits_destroy.argtypes = [ctypes.POINTER(_Bits)]
        s.speex_bits_reset.argtypes = [ctypes.POINTER(_Bits)]
        s.speex_bits_write.argtypes = [ctypes.POINTER(_Bits), ctypes.c_char_p, ctypes.c_int]
        _sp = s
    return _sp or None


SPEEX_GET_FRAME_SIZE, SPEEX_SET_QUALITY, SPEEX_SET_VBR, SPEEX_SET_VBR_QUALITY = 3, 4, 12, 14
# samples from a sample encoded to it decoded (libspeex 1.2, measured
# 2026-11-30 on chapter 1's voices and tone bursts: the envelopes' best
# match): wideband (16 kHz) and ultra-wideband (32 kHz), the edition's two
SPEEX_DELAY = {1: 543, 2: 1149}


def vox_parse(d):
    o = 8 + struct.unpack_from("<I", d, 4)[0] * 12
    size, psamp, rate, mode, blk, cnt = struct.unpack_from("<6I", d, o + 5)
    if blk != 8 + 4 * cnt:
        raise ValueError("VoiceData: offsets block %d for %d packets" % (blk, cnt))
    offs = list(struct.unpack_from("<%dI" % cnt, d, o + 29))
    start = o + 29 + 4 * cnt
    if len(d) - start != size:
        raise ValueError("VoiceData: %d bytes of data, the header says %d" % (len(d) - start, size))
    data = d[start:]
    pk = [data[a:b] for a, b in zip(offs, offs[1:] + [len(data)])]
    return o, psamp, rate, mode, pk


def vox_decode(d):
    """(pcm s16le bytes, rate, samples a packet, mode)"""
    s = speex()
    o, psamp, rate, mode, pk = vox_parse(d)
    st = s.speex_decoder_init(s.speex_lib_get_mode(mode))
    fs = ctypes.c_int()
    s.speex_decoder_ctl(st, SPEEX_GET_FRAME_SIZE, ctypes.byref(fs))
    if fs.value != psamp:
        raise ValueError("Speex frame %d, the header %d" % (fs.value, psamp))
    bits = _Bits()
    s.speex_bits_init(ctypes.byref(bits))
    frame = (ctypes.c_short * psamp)()
    out = bytearray()
    for p in pk:
        s.speex_bits_read_from(ctypes.byref(bits), p, len(p))
        s.speex_decode_int(st, ctypes.byref(bits), frame)
        out += bytes(frame)
    s.speex_bits_destroy(ctypes.byref(bits))
    s.speex_decoder_destroy(st)
    return bytes(out), rate, psamp, mode


def vox_encode(pcm, psamp, mode, q, vbr=True):
    """s16le PCM (a whole number of frames) as Speex packets, quality Q (VBR
    or constant); the codec's delay (SPEEX_DELAY) taken off the start so the
    decoded voice is where the PCM's is"""
    s = speex()
    st = s.speex_encoder_init(s.speex_lib_get_mode(mode))
    if vbr:
        on = ctypes.c_int(1)
        s.speex_encoder_ctl(st, SPEEX_SET_VBR, ctypes.byref(on))
        qf = ctypes.c_float(q)
        s.speex_encoder_ctl(st, SPEEX_SET_VBR_QUALITY, ctypes.byref(qf))
    else:
        qi = ctypes.c_int(q)
        s.speex_encoder_ctl(st, SPEEX_SET_QUALITY, ctypes.byref(qi))
    if mode not in SPEEX_DELAY:
        raise ValueError("Speex mode %d: its delay not known" % mode)
    pcm = pcm[2 * SPEEX_DELAY[mode]:] + bytes(2 * SPEEX_DELAY[mode])
    bits = _Bits()
    s.speex_bits_init(ctypes.byref(bits))
    buf = ctypes.create_string_buffer(4096)
    out = []
    for k in range(0, len(pcm), 2 * psamp):
        frame = (ctypes.c_short * psamp).from_buffer_copy(pcm[k:k + 2 * psamp])
        s.speex_bits_reset(ctypes.byref(bits))
        s.speex_encode_int(st, frame, ctypes.byref(bits))
        out.append(buf.raw[:s.speex_bits_write(ctypes.byref(bits), buf, len(buf))])
    s.speex_bits_destroy(ctypes.byref(bits))
    s.speex_encoder_destroy(st)
    return out


def vox_build(d, packets, length):
    """D's header with PACKETS and LENGTH"""
    o = 8 + struct.unpack_from("<I", d, 4)[0] * 12
    _, psamp, rate, mode, _, _ = struct.unpack_from("<6I", d, o + 5)
    offs, p = [], 0
    for k in packets:
        offs.append(p)
        p += len(k)
    data = b"".join(packets)
    head = bytearray(d[:o + 29])
    struct.pack_into("<f", head, o + 1, length)
    struct.pack_into("<6I", head, o + 5, len(data), psamp, rate, mode, 8 + 4 * len(packets), len(packets))
    return bytes(head) + struct.pack("<%dI" % len(offs), *offs) + data


def _vox(d, t, tempo):
    pcm, rate, psamp, mode = vox_decode(d)
    n_old = len(pcm) // 2
    old_bps = sum(len(k) for k in vox_parse(d)[4]) / (n_old / rate)
    n_new = -(-n_old * 1000000 // round(t * 1000000))
    fast = _ff(["-f", "s16le", "-ac", "1", "-ar", str(rate), "-i", "-", "-af", tempo(n_old / n_new),
                "-f", "s16le", "-"], pcm)
    frames = -(-n_new // psamp) * psamp
    fast = _fit(_fit(fast, n_new, 2), frames, 2)
    for q, vbr in [(q, True) for q in range(11)] + [(10, False)]:
        pk = vox_encode(fast, psamp, mode, q, vbr)
        if sum(len(k) for k in pk) / (frames / rate) >= old_bps * SPEEX_MARGIN:
            break
    return vox_build(d, pk, header_length(d) * n_new / n_old), n_old, n_new, rate


def is_vox(d):
    return b"OggS" not in d[:256]


def shorter(d, t, tempo=tempo_filter):
    """voice D (bytes of a .aud or .vox) played T times faster (1 < T): its
    samples N made ceil(N / T), never fewer, its header's length as much
    shorter; (bytes, old samples, new, rate)"""
    if d[:4] != b"ERTM":
        raise ValueError("not a Telltale stream")
    if not 1.0 < t <= 2.0:
        raise ValueError("tempo %.4f" % t)
    if is_vox(d):
        if not speex():
            raise RuntimeError("no libspeex")
        return _vox(d, t, tempo)
    return _aud(d, t, tempo)
