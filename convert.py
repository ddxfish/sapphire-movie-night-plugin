# convert.py — one film into a copy any browser plays: H.264 picture, AAC
# stereo sound, cut into short pieces with a playlist that grows while the
# work goes on (HLS), so the film can start seconds after the copy does.
#
# A program of its own, started by copies.py and stopped by it: a file that
# makes a decoder hang takes this process with it, not Sapphire. It imports
# nothing of Sapphire's, only PyAV. The original is only read.
#
#   python convert.py <film> <folder for the copy> '<json options>'
#       copy_video   true = the picture is already H.264: only the sound is redone
#       max_height   a taller picture is scaled down to this (1080)
#
# <film> is '-': how to open it is JSON in the environment variable
# MOVIE_NIGHT_SOURCE, never on the command line (every user of the machine can
# read that: a film's name and folder are the person's own, and a device's
# door may hold a login),
#       {"path"}                      a file on this machine
#       {"url", "headers"}            a file FFmpeg reads over HTTP itself
#       {"module", "call", "args"}    load that .py file, call(**args) -> a file to read
# (A path as <film> is still taken: tests, and running it by hand.)
#
# In the folder: index.m3u8 and s00000.ts ... (the copy), progress.json while
# it works, then done.json, or error.json with the reason.
import json
import os
import sys
import time
from fractions import Fraction
from pathlib import Path

SEG_S = 6
MIN_FREE = 2 * 1024 ** 3    # the copy stops itself when the disk it writes to has less than this left
FULL = 'The disk is almost full'       # copies.py knows a copy that ended of this by these words
SOURCE_ENV = 'MOVIE_NIGHT_SOURCE'
READ_AHEAD = 1 << 20        # bytes asked of a file on a device at a time
STILLS = ('mjpeg', 'png', 'bmp', 'gif')
CLOCK = 90000
MADE = 2                    # how a redone picture is made. Raised when copies made before are WRONG and must be made
                            # again (copies.py reads it off done.json). 2 = frame times put back in order (Times).
REORDER = 16                # frames a decoder may hand out before the time that is theirs (HEVC's limit)
RESTART = 8                 # this many frames in a row with a time far behind: the clock started over (one is a bad stamp)
RESET_S = 5.0               # a time this far behind the latest one is the file's clock starting over, not a shuffle
                            # (convert() asks for less when it knows the frame rate: twice what a shuffle can reach)
# What a film file may BE. FFmpeg opens a file by what is in it, not by its name: a text file named .mkv
# that is a playlist or a list of files would have it read other files, or fetch from the net, as "the
# film". Containers only, and (for a file on this machine) nothing but files read.
FORMATS = ('matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts,mpeg,mpegvideo,m4v,asf,flv,ogg,rm,wtv,'
           'h264,hevc,ivf,nut,mxf,dv,gxf')
SAFE = {'format_whitelist': FORMATS}
SAFE_FILE = {**SAFE, 'protocol_whitelist': 'file'}


class Times:
    """The times of a picture's frames, put back in order.

    A decoder hands frames out in the order they are SHOWN, each carrying the
    time its packet had in the file. In a file whose packets are stamped in
    the order they are DECODED (an .mp4 with no composition offsets: pts =
    dts on a picture with B-frames; a film Krem watched, 2026-12-29) those times
    come out shuffled: +83 ms, -42, +167, -83... Stamped as they came, with
    "never earlier than the last one", four frames in ten got the time of
    the frame before them plus nothing and the browser dropped them: 14
    frames a second of a 24-frame film, with a stutter every eighth of a
    second. The times themselves are right, only whose is whose is not: so
    each frame shown gets the EARLIEST time not yet given out, with REORDER
    frames looked ahead. A file stamped properly comes through unchanged.
    feed(frame, time) gives back the (frame, time) pairs ready to be written;
    rest() the ones still held, at the end."""

    def __init__(self, ahead=REORDER, reset=RESET_S):
        import heapq
        self._heap, self._push, self._pop = [], heapq.heappush, heapq.heappop
        self._frames, self._ahead, self._top, self._reset = [], ahead, None, reset

    def _next(self):
        # a frame that came with NO time takes none: it used to take the next frame's, and every
        # frame after it was a frame early for the rest of the film
        frame, timed = self._frames.pop(0)
        return frame, (self._pop(self._heap) if timed and self._heap else None)

    def feed(self, frame, at):
        out = []
        if at is not None:
            if self._top is not None and at < self._top - self._reset:
                # the file's clock started over (recordings joined end to end, a broadcast's clock wrapping):
                # what is held belongs to the old clock and goes out with ITS times. Mixed, the old frames
                # took the new clock's first times and the picture ran sixteen frames off the sound.
                out, self._top = self.rest(), None
            self._top = at if self._top is None else max(self._top, at)
            self._push(self._heap, at)
        self._frames.append((frame, at is not None))
        while len(self._frames) > self._ahead:
            out.append(self._next())
        return out

    def rest(self):
        out = []
        while self._frames:
            out.append(self._next())
        self._heap.clear()
        return out


def _write(path, data, tries=6):
    """Whole or not at all. On Windows a reader holding the old file open
    refuses the swap for a moment: tried again, then left for the next time."""
    tmp = Path(str(path) + '.tmp')
    tmp.write_text(json.dumps(data), encoding='utf-8')
    for n in range(tries):
        try:
            os.replace(tmp, path)
            return True
        except OSError:
            time.sleep(0.05 * (n + 1))
    return False


def _parent_alive(parent):
    """Is the Sapphire that started this still there? (On Windows a child
    keeps its parent's number after the parent is gone.)"""
    try:
        import psutil
        return psutil.pid_exists(parent)
    except Exception:
        return os.getppid() == parent


def _options(encoder, gop):
    if encoder == 'h264_nvenc':
        return {'preset': 'p4', 'rc': 'vbr', 'cq': '24', 'b': '0', 'g': gop}
    return {'preset': 'veryfast', 'crf': '22', 'g': gop, 'sc_threshold': '0'}


def _encoder(av, width, height, fps, gop):
    """The graphics card's H.264 encoder when it opens here WITH the settings
    it will be run with, else the processor's."""
    try:
        cc = av.CodecContext.create('h264_nvenc', 'w')
        cc.width, cc.height, cc.pix_fmt = width, height, 'yuv420p'
        cc.time_base = Fraction(1, CLOCK)
        cc.framerate = fps
        cc.options = _options('h264_nvenc', gop)
        cc.open()
        return 'h264_nvenc'
    except Exception:
        return 'libx264'


def _square(stream, w, h):
    """The picture's size with square pixels: a DVD's 720x480 is shown 16:9."""
    try:
        sar = stream.sample_aspect_ratio or stream.codec_context.sample_aspect_ratio
        sar = float(sar) if sar else 1.0
    except Exception:
        sar = 1.0
    return (round(w * sar), h) if 0.3 < sar < 3.5 and abs(sar - 1.0) > 0.01 else (w, h)


def _audio(streams):
    """The sound to keep: the film's own. English or untagged before the
    rest, a commentary or a description for the blind last, the track the
    file marks as its default first, then the file's order (eyes.audio_rank
    is the same rule, for what the board is told)."""
    def rank(s):
        try:
            flags = str(s.disposition).lower()
        except Exception:
            flags = ''
        words = f"{flags} {str((s.metadata or {}).get('title') or '').lower()}"
        aside = any(w in words for w in ('comment', 'descri', 'visual_impaired', 'hearing_impaired'))
        return (aside, str(getattr(s, 'language', '') or '').lower() not in ('', 'en', 'eng', 'und', 'english'),
                'default' not in flags, s.index)
    return min(streams, key=rank) if streams else None


def _soft(frame, wide):
    """Sound folded down from 5.1 or 7.1 adds its channels up: a loud scene
    reaches twice full scale and the browser cuts it off flat (explosions
    crackle). Turned down a little, and what still goes over is rounded off,
    not cut. Speech (the centre) stays where the fold put it."""
    if not wide:
        return frame
    try:
        import numpy as np
    except ImportError:
        return frame
    a = frame.to_ndarray() * 0.8
    over = np.abs(a) > 0.6                             # rounded off towards 0.85: the AAC coder overshoots a little on top
    if over.any():
        a = np.where(over, np.sign(a) * (0.6 + 0.25 * np.tanh((np.abs(a) - 0.6) / 0.25)), a)
    out = type(frame).from_ndarray(a.astype('float32'), format='fltp', layout='stereo')
    out.sample_rate = frame.sample_rate
    return out


def _silence(av, like, samples):
    """`samples` of quiet in the shape of the frame `like`."""
    f = av.AudioFrame(format=like.format.name, layout=like.layout.name, samples=samples)
    for p in f.planes:
        p.update(bytes(p.buffer_size))
    f.sample_rate = like.sample_rate
    return f


def _low_disk(folder):
    try:
        import shutil
        return shutil.disk_usage(folder).free < MIN_FREE
    except OSError:
        return False


def _open(av, src):
    """The film, open to read. `src` is a path, or how to open it: {"path"},
    or what a device's door said."""
    if not isinstance(src, dict):
        return av.open(str(src), options=dict(SAFE_FILE))
    if src.get('path'):
        return av.open(str(src['path']), options=dict(SAFE_FILE))
    if src.get('url'):
        head = ''.join(f'{k}: {v}\r\n' for k, v in (src.get('headers') or {}).items())
        return av.open(str(src['url']), options={**SAFE, **({'headers': head} if head else {})})
    import importlib.util
    spec = importlib.util.spec_from_file_location('movie_night_source', src['module'])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return av.open(getattr(mod, src['call'])(**(src.get('args') or {})), buffer_size=READ_AHEAD, options=dict(SAFE))


def _yield():
    """She thinks and speaks on the same processor: the copy yields to her."""
    try:
        os.nice(10)
    except AttributeError:                             # Windows has no nice: its own word for the same thing
        try:
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass
    except OSError:
        pass


def convert(src, folder, opts):
    import av
    # FFmpeg's own log level, errors only (they go to this program's log file). NOT av.logging.set_level:
    # that routes every FFmpeg message through a Python callback, and a decoder thread that logs while
    # the main thread waits for it (closing a file, a damaged frame) is a deadlock: the copy just stops.
    try:
        av.logging.set_libav_level(av.logging.ERROR)
    except Exception:
        pass
    folder.mkdir(parents=True, exist_ok=True)
    # Sapphire's own number, as it gave it: a launcher in between (a Windows venv) is not the one to watch
    parent = int(opts.get('parent') or 0) or os.getppid()
    _yield()
    _write(folder / 'pid.json', {'pid': os.getpid()})
    began = time.time()
    with _open(av, src) as inp:
        vids = list(inp.streams.video)
        vin = next((s for s in vids if s.codec_context.name not in STILLS), vids[0] if vids else None)
        if vin is None:
            raise RuntimeError('this file has no picture')
        ain = _audio(list(inp.streams.audio))
        zero = float(inp.start_time or 0) / 1e6
        total = float(inp.duration or 0) / 1e6
        copy = bool(opts.get('copy_video')) and vin.codec_context.name == 'h264'
        out = av.open(str(folder / 'index.m3u8'), 'w', format='hls', options={
            'hls_time': str(SEG_S), 'hls_list_size': '0', 'hls_playlist_type': 'event',
            'hls_segment_filename': str(folder / 's%05d.ts'),
            'hls_flags': 'independent_segments+temp_file',
        })
        with out:
            if copy:
                vout, encoder = out.add_stream_from_template(vin), 'copy'
            else:
                fps = vin.average_rate or Fraction(24, 1)
                if not 5 <= float(fps) <= 120:
                    fps = Fraction(24, 1)                         # a file that says 1000 a second: its clock's tick, not its rate
                step = int(CLOCK / float(fps))
                cap = int(opts.get('max_height') or 1080)
                w, h = _square(vin, vin.codec_context.width, vin.codec_context.height)
                if h > cap:
                    w, h = round(w * cap / h), cap
                w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)
                gop = str(max(12, round(float(fps) * 2)))       # a keyframe every two seconds: every piece starts on one
                encoder = _encoder(av, w, h, fps, gop)
                vout = out.add_stream(encoder, rate=fps)
                vout.width, vout.height, vout.pix_fmt = w, h, 'yuv420p'
                vout.codec_context.time_base = Fraction(1, CLOCK)
                vout.options = _options(encoder, gop)
                vin.thread_type = 'AUTO'
            aout = rs = shape = None
            if ain is not None:
                aout = out.add_stream('aac', rate=48000)
                aout.layout = 'stereo'
                aout.bit_rate = 160000

            def sound(frames):
                """Resampled frames into the copy, counted in samples."""
                nonlocal heard
                for r in frames:
                    r = _soft(r, wide)
                    r.pts, r.time_base = heard, Fraction(1, 48000)
                    heard += r.samples
                    for p in aout.encode(r):
                        out.mux(p)
            # The picture's times: counted from the file's own start in a copy that is redone;
            # left as they are when the picture is copied (the sound then keeps the file's clock too).
            shift = 0.0 if copy else zero
            pos, last_pts, told, bad, heard, wide, off, behind = 0.0, -1, 0.0, 0, None, False, 0, 0
            reset = 1.0 if copy else max(1.0, 2 * REORDER / float(fps))
            times = Times(reset=reset)

            def picture(f, at):
                nonlocal last_pts, pos, off, behind
                if at is None:
                    pts = last_pts + step
                else:
                    pts = int(round(at * CLOCK)) + off
                    if pts < last_pts - int(reset * CLOCK):
                        # A time far behind the last one. ONE such is a bad stamp (a damaged recording has
                        # them): the frame goes where the count puts it and nothing else moves. RESTART of
                        # them in a row is the file's clock starting over: the picture goes on from where
                        # it was, as the sound does (it is counted in samples). Held to "never earlier than
                        # the last one", every frame from there on got the same instant and the browser
                        # showed none of them.
                        behind += 1
                        if behind >= RESTART:
                            off += last_pts + step - pts
                            behind = 0
                        pts = last_pts + step
                    else:
                        behind = 0
                    pts = max(last_pts + 1, pts)
                last_pts = pts
                g = f.reformat(width=w, height=h, format='yuv420p')
                g.pts, g.time_base = pts, Fraction(1, CLOCK)
                g.pict_type = 0                           # the encoder picks its own keyframes, not the original's
                for p in vout.encode(g):
                    out.mux(p)
                pos = max(pos, pts / CLOCK)
            for pkt in inp.demux(*[s for s in (vin, ain) if s is not None]):
                try:
                    if pkt.stream is vin:
                        if copy:
                            if pkt.dts is None:
                                continue
                            if pkt.pts is not None:
                                pos = max(pos, float(pkt.pts * vin.time_base) - zero)
                            pkt.stream = vout
                            out.mux(pkt)
                        else:
                            for f in pkt.decode():
                                for ready, at in times.feed(f, f.time - shift if f.time is not None else None):
                                    picture(ready, at)
                    elif aout is not None:
                        for f in pkt.decode():
                            at = None if f.time is None else int(round((f.time - shift) * 48000))
                            if heard is None:                     # where the sound begins; from there it is counted in samples,
                                heard = max(0, at or 0)           # so a broken stamp can't turn it back
                            now_shape = (f.format.name, f.layout.name, f.sample_rate)
                            if now_shape != shape:
                                # the sound changes its shape mid-film (5.1 to stereo at an advert, joined files):
                                # a resampler is made for one shape, and fed another it refuses every frame after
                                if rs is not None:
                                    sound(rs.resample(None))
                                rs = av.AudioResampler(format='fltp', layout='stereo', rate=48000, frame_size=1024)
                                shape, wide = now_shape, len(f.layout.channels) > 2
                            # a hole in the file's sound (a damaged stretch, a recording with gaps): filled with
                            # quiet. Counted on without it, every sound after the hole would play that much early.
                            hole = 0 if at is None else at - heard
                            if hole > 4800 and hole < 48000 * 1800:
                                left = int(hole * f.sample_rate / 48000)
                                while left > 0:
                                    n = min(left, f.sample_rate)
                                    sound(rs.resample(_silence(av, f, n)))
                                    left -= n
                            f.pts = None
                            sound(rs.resample(f))
                    bad = 0
                except (av.error.InvalidDataError, ValueError) as e:
                    bad += 1                                      # a damaged stretch (a recording that starts mid-picture): skipped,
                    if bad > 300:                                 # as a player would, unless it is the whole file
                        raise RuntimeError(f'too much of this file cannot be read ({e})')
                    continue
                now = time.time()
                if now - told >= 1.0:
                    told = now
                    if not _parent_alive(parent):
                        raise RuntimeError('Sapphire went away')     # nobody is left to watch this copy
                    if _low_disk(folder):
                        raise RuntimeError(f'{FULL}: the copy was stopped before it filled it.')
                    _write(folder / 'progress.json', {'t': pos, 'total': total, 'encoder': encoder,
                                                      'speed': round(pos / max(0.1, now - began), 1)})
            if not copy:
                for ready, at in times.rest():
                    picture(ready, at)
                for p in vout.encode(None):
                    out.mux(p)
            if aout is not None:
                heard = heard or 0
                if rs is not None:
                    sound(rs.resample(None))
                for p in aout.encode(None):
                    out.mux(p)
    # Windows refuses to swap a file someone is reading: a playlist or a last piece whose swap was refused
    # (the browser was fetching it) is still under its .tmp name. Put in place now, before the copy is called whole.
    for tmp in folder.glob('*.tmp'):
        if tmp.name.startswith(('index.m3u8', 's')) and tmp.suffix == '.tmp':
            for n in range(6):
                try:
                    os.replace(tmp, tmp.with_suffix(''))
                    break
                except OSError:
                    time.sleep(0.2 * (n + 1))
    _write(folder / 'done.json', {'duration': pos, 'encoder': encoder, 'took': round(time.time() - began, 1), 'made': MADE})


if __name__ == '__main__':
    folder = Path(sys.argv[2])
    try:
        film = sys.argv[1]
        if film == '-':
            film = json.loads(os.environ.pop(SOURCE_ENV))
        convert(film, folder, json.loads(sys.argv[3]) if len(sys.argv) > 3 else {})
    except BaseException as e:                                     # said in a file the watcher reads, then gone
        why = f'{type(e).__name__}: {e}'[:400]
        if isinstance(e, OSError) and getattr(e, 'errno', None) == 28:
            why = f'{FULL}: the copy ran out of room.'
        if FULL in why:
            # a full disk is the one failure whose pieces must not stay: Sapphire's own writes share this disk.
            # Done here and now, whether or not anyone is looking at this film any more.
            for f in folder.glob('s*.ts'):
                try:
                    f.unlink()
                except OSError:
                    pass
        try:
            folder.mkdir(parents=True, exist_ok=True)
            _write(folder / 'error.json', {'error': why})
        except OSError:
            pass
        raise
