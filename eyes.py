# eyes.py — what is inside a film file, read on the Sapphire machine with PyAV
# (the FFmpeg libraries her speech-to-text already brings: no ffmpeg program
# is needed, in Docker or on Windows either). Three things:
#
#   probe(src)                 what the file is: codecs, size, length, its subtitle tracks
#   sheet(src, times)          ONE picture of several moments of the film, in order,
#                              each stamped with its film time: what she is shown
#   embedded_cues(src, i)      a text subtitle track inside the file, as cues
#
# `src` is the film's path on this machine, or, for a film on a device (a NAS),
# a call that gives the file to read (opened()).
#
# The film is only read. What is written: in Sapphire's cache folder
# (cache_dir), what can be made again (the subtitle tracks pulled out of a
# file, copies.py's copies, scratch sound); in the data folder (kept_dir),
# what cannot be made again for free (a subtitle file a person gave, what
# speech-to-text heard of a film).
import contextlib
import hashlib
import io
import json
import logging
import re
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

TEXT_SUBS = ('subrip', 'srt', 'ass', 'ssa', 'mov_text', 'webvtt', 'text')
STILLS = ('mjpeg', 'png', 'bmp', 'gif')          # a cover picture stored as a "video" track
CELL_W = 512
EXACT_UNDER_S = 20.0        # cells closer together than this are decoded to the moment, not to the nearest keyframe
SHEET_BUDGET_S = 20.0       # a sheet that takes longer is sent with the cells it has
MAX_DECODE = 900            # frames decoded at most to reach one exact moment
MAX_SHEET_BYTES = 900_000   # core/perception.py drops a frame over 1.5M base64 chars
FULL_W = 1920               # one frame "whole" (sheet with cell_w 0): the film's own width, at most this

ABANDON_S = 180.0           # a sheet still being made after this long is given up on: the next one is not held back by it
HDR = (16, 18)              # FFmpeg's numbers for the HDR transfer curves: PQ (HDR10, Dolby Vision) and HLG

CACHE = None                # tests point this somewhere else
_sheets = threading.Lock()
_sheet = {'n': 0, 'since': None, 'told': 0.0}    # the sheet being made now: one at a time


def cache_dir():
    """Sapphire's cache folder (out of backups and folder syncs), one folder per install: two Sapphires on one
    computer share the cache folder, and the map of whose film a copy is (owners.json) is each install's own."""
    if CACHE is not None:
        return Path(CACHE)
    from core import paths
    return paths.cache('movie-night', hashlib.sha1(str(paths.data_base()).encode('utf-8')).hexdigest()[:12])


KEPT = ('given', 'heard')    # kinds of kept file that are NOT cache: see kept_dir()


def kept_dir():
    """Where what cannot be made again for free is kept: the subtitle file a person gave for a film (the only
    copy of it here) and what speech-to-text heard of a film with no subtitles (hours of listening). In the
    data folder: Sapphire's cache folder is the OS's to clear at any time. Small files, and out of backups
    with the rest of the Game Room's library."""
    if CACHE is not None:
        return Path(CACHE) / 'kept'
    from core import paths
    return paths.user('game-room', 'library', 'movie-night', 'kept')


def _dir_of(kind):
    return (kept_dir() if kind in KEPT else cache_dir()) / kind


def drop_old_cache():
    """The cache kept in the data folder before 0.14.0: copies of films, many GB, that rode every folder sync.
    The copies and the read tracks are made again where they live now. What is KEPT is moved to kept_dir()
    first: from the old folder, and from the cache folder (a build of 0.14.0 before its release wrote it
    there, and removed the old folder whole). The old folder goes only when nothing of that is left in it;
    a file that could not be moved stays where it is and is tried again at the next start."""
    if CACHE is not None:
        return
    import shutil
    from core import paths
    old = paths.user('game-room', 'library', 'movie-night', 'cache')
    moved = left = 0
    for root in (cache_dir(), old):                     # the cache folder's are the newer ones: they win
        for kind in KEPT:
            src, dst = root / kind, kept_dir() / kind
            if not src.is_dir() or src == dst:
                continue
            try:
                dst.mkdir(parents=True, exist_ok=True)
                names = [f for f in src.iterdir() if f.is_file() and f.suffix == '.json']
            except OSError as e:
                logger.warning(f"[MOVIE] kept files in {src} could not be moved: {e}")
                left += 1
                continue
            for f in names:
                try:
                    if (dst / f.name).exists():
                        f.unlink()                      # already kept (an earlier start, or the newer one)
                    else:
                        shutil.move(str(f), str(dst / f.name))
                        moved += 1
                except OSError as e:
                    logger.warning(f"[MOVIE] a kept file could not be moved out of {src}: {e}")
                    left += 1
    if moved:
        _carry_owners(old)
        logger.info(f"[MOVIE] {moved} kept file(s) (given subtitles, what was heard) moved to {kept_dir()}")
    if not old.is_dir() or old == cache_dir():
        return
    if not left:
        shutil.rmtree(old, ignore_errors=True)
        return
    for child in old.iterdir():                         # the many GB still go; what could not be moved stays
        if child.name in KEPT:
            continue
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            try:
                child.unlink()
            except OSError:
                pass


def _carry_owners(old):
    """Whose the moved files are (owners.json, forget_source): the old folder's notes, where this one has none."""
    try:
        was = json.loads((old / 'owners.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if not isinstance(was, dict):
        return
    try:
        with _own_lock:
            owners = _owners()
            new = {n: s for n, s in was.items() if n not in owners and isinstance(s, str)}
            if new:
                owners.update(new)
                _owners_save(owners)
    except OSError as e:
        logger.info(f"[MOVIE] whose the moved files are could not be noted: {e}")


def clock(sec):
    sec = max(0, int(sec or 0))
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


# ── what the file is ─────────────────────────────────────────────────────────

READ_AHEAD = 262144         # bytes FFmpeg asks a file on a device for at a time: fewer questions over the network


@contextlib.contextmanager
def opened(src):
    """The film, open in PyAV. `src` is its path on this machine, or (a film
    on a device) a call that gives a file to read: read, seek, tell, close."""
    import av
    import convert
    # containers only, and for a file on this machine nothing but files read (convert.FORMATS says why)
    if not callable(src):
        with av.open(str(src), options=dict(convert.SAFE_FILE)) as c:
            yield c
        return
    f = src()
    try:
        with av.open(f, buffer_size=READ_AHEAD, options=dict(convert.SAFE)) as c:
            yield c
    finally:
        try:
            f.close()
        except Exception:
            pass


def _name(src):
    return 'a film on a device' if callable(src) else Path(str(src)).name


def _codec(stream):
    try:
        return str(stream.codec_context.name or '')
    except Exception:
        try:
            return str(stream.codec.name or '')
        except Exception:
            return ''


def _forced(stream):
    try:
        return 'forced' in str(stream.disposition).lower()
    except Exception:
        return False


def _flags(stream):
    try:
        return str(stream.disposition).lower()
    except Exception:
        return ''


def audio_rank(lang, flags, title, index):
    """Which sound track is THE film's: lower is better. English or untagged
    before the rest, a commentary or a description for the blind last, the
    one the file marks as its default first, then the file's own order.
    convert.py picks by the same rule (its own copy: it imports nothing)."""
    words = f'{flags} {str(title or "").lower()}'
    aside = any(w in words for w in ('comment', 'descri', 'visual_impaired', 'hearing_impaired'))
    return (aside, str(lang or '').lower() not in _ENGLISH, 'default' not in flags, index)


def probe(src):
    """{duration, container, video: {codec, width, height, pix_fmt, bits, hdr, shuffled} | None,
    audio: [{codec, channels, lang}] (the film's own track first: the one a
    copy keeps), subs: [{index, codec, lang, title, forced, text}]}.
    `text` = a track of words she can read; a Blu-ray's own subtitles are
    pictures (PGS) and are not. `hdr` = a picture made for an HDR screen
    (HDR10, Dolby Vision, HLG): a copy of it is not tone-mapped. `shuffled` =
    its frames come out with their times out of order (shuffled_times): it
    plays choppy as it is, in any player, and needs its picture redone."""
    with opened(src) as c:
        info = {'duration': float(c.duration or 0) / 1e6, 'container': str(c.format.name or ''),
                'video': None, 'audio': [], 'subs': []}
        covers = []
        for s in c.streams:
            name = _codec(s)
            lang = str(getattr(s, 'language', None) or '').lower()
            if s.type == 'video':
                cc = s.codec_context
                pix = str(getattr(cc, 'pix_fmt', '') or '')
                try:
                    trc = int(cc.color_trc)
                except Exception:
                    trc = 0
                v = {'codec': name, 'width': int(cc.width or 0), 'height': int(cc.height or 0),
                     'pix_fmt': pix, 'bits': 10 if re.search(r'p1[02]', pix) else 8,
                     'hdr': trc in HDR}
                if name in STILLS:
                    covers.append(v)
                elif info['video'] is None:
                    info['video'] = v
            elif s.type == 'audio':
                info['audio'].append({'codec': name, 'channels': int(getattr(s.codec_context, 'channels', 0) or 0),
                                      'lang': lang,
                                      'rank': audio_rank(lang, _flags(s), (s.metadata or {}).get('title'), int(s.index))})
            elif s.type == 'subtitle':
                info['subs'].append({'index': int(s.index), 'codec': name, 'lang': lang,
                                     'title': str((s.metadata or {}).get('title') or '')[:80],
                                     'forced': _forced(s), 'text': name in TEXT_SUBS})
        if info['video'] is None and covers:
            info['video'] = covers[0]
        info['audio'].sort(key=lambda a: a.pop('rank'))
        if info['video'] and info['video'] not in covers:
            try:
                info['video']['shuffled'] = shuffled_times(c)
            except Exception:
                info['video']['shuffled'] = False
        return info


def shuffled_times(c):
    """Does this file hand its picture out with the frame times out of order?
    An .mp4 whose packets are stamped in the order they are DECODED (pts = dts
    on a picture with B-frames; a film Krem watched, 2026-12-29): every player
    shows about fourteen frames a second of it, with a stutter. A redone copy
    puts the times back (convert.Times); played as it is, or with its picture
    only copied, it stays choppy, so the board is told. Cheap first: the
    stamps of the first packets (nothing decoded). Only a file that looks it
    has a second of its picture decoded, to see the times come out of order."""
    v = next((s for s in c.streams if s.type == 'video' and _codec(s) not in STILLS), None)
    if v is None or not getattr(v.codec_context, 'has_b_frames', 0):
        return False
    n = 0
    for p in c.demux(v):
        if p.dts is None or p.pts is None:
            continue
        if p.pts != p.dts:
            return False                                # stamped as a file with B-frames is: nothing to see
        n += 1
        if n >= 40:
            break
    if n < 40:
        return False
    c.seek(0)
    last, back, seen = None, 0, 0
    for f in c.decode(v):
        if f.pts is None:
            continue
        back += last is not None and f.pts < last
        last, seen = f.pts, seen + 1
        if seen >= 32:
            break
    return back >= 3


_ENGLISH = ('', 'en', 'eng', 'und', 'english')


def pick_sub(info):
    """The index of the text track she should read, or None: a full track
    before a forced one (foreign lines only), English or untagged before the
    rest, the first of those."""
    tracks = [s for s in (info or {}).get('subs', []) if s.get('text')]
    if not tracks:
        return None
    return min(tracks, key=lambda s: (bool(s.get('forced')), s.get('lang') not in _ENGLISH, s['index']))['index']


# ── a subtitle track inside the file ─────────────────────────────────────────

_ASS_TAGS = re.compile(r'\{[^}]{0,300}\}')
_HTML = re.compile(r'<[^>]{1,120}>')


def _packet_text(codec, data):
    """The words of one subtitle packet, or ''."""
    if codec == 'mov_text':
        if len(data) < 2:
            return ''
        data = data[2:2 + int.from_bytes(data[:2], 'big')]
    text = data.decode('utf-8', errors='replace')
    if codec in ('ass', 'ssa'):
        parts = text.split(',', 8)
        text = parts[8] if len(parts) == 9 else text
        if '\\p1' in text or '\\p2' in text:
            return ''                                  # a drawing, not words
        text = _ASS_TAGS.sub('', text).replace('\\N', ' ').replace('\\n', ' ').replace('\\h', ' ')
    return re.sub(r'\s+', ' ', _HTML.sub('', text)).strip()


def embedded_cues(src, index):
    """[{start, end, text}] of the text track `index`, in time order. Reads
    the whole file once (subtitles are spread through it): seconds on a disk,
    longer over a network."""
    cues = []
    with opened(src) as c:
        s = next((x for x in c.streams if x.index == index and x.type == 'subtitle'), None)
        if s is None:
            return cues
        codec, tb, zero = _codec(s), s.time_base, _zero(c)
        for pkt in c.demux(s):
            if pkt.pts is None or not pkt.size:
                continue
            text = _packet_text(codec, bytes(pkt))
            if not text:
                continue
            start = float(pkt.pts * tb) - zero
            dur = float((pkt.duration or 0) * tb)
            cues.append({'start': max(0.0, start), 'end': max(0.0, start) + (dur if 0 < dur < 30 else 4.0), 'text': text})
    cues.sort(key=lambda q: q['start'])
    return cues


def _cue_file(key):
    return cache_dir() / 'subs' / (hashlib.sha1(str(key).encode('utf-8')).hexdigest()[:24] + '.json')


def cached_cues(key):
    """Cues kept from an earlier read of this very file (`key` names the
    file, its size and its date), or None."""
    try:
        got = json.loads(_cue_file(key).read_text(encoding='utf-8'))
        return got if isinstance(got, list) else None
    except (OSError, ValueError):
        return None


def keep_cues(key, cues):
    if not kept_for(key):
        return
    try:
        f = _cue_file(key)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix('.tmp')
        tmp.write_text(json.dumps(cues), encoding='utf-8')
        tmp.replace(f)
        owned(f.stem, key)
    except OSError as e:
        logger.warning(f"[MOVIE] subtitle cache not written: {e}")


# ── whose a kept thing is ────────────────────────────────────────────────────
# What is kept for a film (its read subtitle track, a file a person gave for
# it, what was heard of it, its copy) is named by a hash of the film's key,
# and a hash does not say whose it was. cache/owners.json does: name -> the
# id of the source the film is on. When a source is taken off the shelf,
# everything kept for its films goes with it (forget_source). It used to stay
# for good: the lines of films no longer on the shelf, and their copies.

_own_lock = threading.Lock()
_own = {'dir': None, 'map': {}}
_gone = set()               # ids of sources taken off the shelf since the start (an id is never given twice)


def kept_for(key):
    """May something still be kept for this film? Not when its source was
    taken off the shelf: a subtitle read or a stretch of listening that ends
    after that writes nothing back."""
    return source_of(key) not in _gone


def name_of(key):
    return hashlib.sha1(str(key).encode('utf-8')).hexdigest()[:24]


def source_of(key):
    """The id of the source a film's key belongs to, or '' (a key is the
    film's id, its size and its date; the id holds the source)."""
    try:
        import movie_files
        parsed = movie_files.parse_id(str(key).split(':', 1)[0])
        return parsed[0] if parsed else ''
    except Exception:
        return ''


def _owners():
    """Under _own_lock. The map, read once for the folder in use."""
    d = cache_dir()
    if _own['dir'] != str(d):
        try:
            got = json.loads((d / 'owners.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            got = {}
        _own['dir'], _own['map'] = str(d), got if isinstance(got, dict) else {}
    return _own['map']


def _owners_save(owners):
    d = cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / 'owners.json.tmp'
    tmp.write_text(json.dumps(owners), encoding='utf-8')
    for n in range(6):
        try:
            tmp.replace(d / 'owners.json')
            return
        except PermissionError:
            if n == 5:
                raise
            time.sleep(0.1 * (n + 1))


def owned(name, key):
    """Note that the kept file or folder `name` is of the film `key`."""
    sid = source_of(key)
    if not sid:
        return
    try:
        with _own_lock:
            owners = _owners()
            if owners.get(name) != sid:
                owners[name] = sid
                _owners_save(owners)
    except OSError as e:
        logger.info(f"[MOVIE] whose a kept file is could not be noted: {e}")


def forget_source(sid, keys=()):
    """A source was taken off the shelf: what was kept for its films goes.
    `keys` = its films' keys as last listed, for what was kept before owners
    were noted. Returns the names that were this source's (copies.py removes
    the copies among them). Nothing of any film file is touched."""
    sid = str(sid or '')
    if not sid:
        return set()
    _gone.add(sid)
    with _own_lock:
        owners = _owners()
        names = {n for n, s in owners.items() if s == sid}
        for n in names:
            owners.pop(n, None)
        if names:
            try:
                _owners_save(owners)
            except OSError:
                pass
    names |= {name_of(k) for k in keys}
    gone = 0
    for n in names:
        if not re.fullmatch(r'[0-9a-f]{24}', n):
            continue
        for kind in ('subs', 'given', 'heard'):
            try:
                (_dir_of(kind) / (n + '.json')).unlink()
                gone += 1
            except OSError:
                pass
    if gone:
        logger.info(f"[MOVIE] a source was removed: {gone} kept file(s) of its films removed with it")
    return names


def _kept_file(kind, key):
    return _dir_of(kind) / (hashlib.sha1(str(key).encode('utf-8')).hexdigest()[:24] + '.json')


def _kept(kind, key):
    try:
        got = json.loads(_kept_file(kind, key).read_text(encoding='utf-8'))
        return got if isinstance(got, dict) else None
    except (OSError, ValueError):
        return None


def _keep(kind, key, what):
    if not kept_for(key):
        return False
    try:
        f = _kept_file(kind, key)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix('.tmp')
        tmp.write_text(json.dumps(what), encoding='utf-8')
        for n in range(6):                              # Windows: a scanner holding the file a moment refuses the swap
            try:
                tmp.replace(f)
                owned(f.stem, key)
                return True
            except PermissionError:
                if n == 5:
                    raise
                time.sleep(0.1 * (n + 1))
    except OSError as e:
        logger.warning(f"[MOVIE] {kind} not kept: {e}")
    return False


def given_kept(key):
    """The subtitle file a person gave for this very film: {'name', 'cues'}, or None."""
    got = _kept('given', key)
    return got if got and isinstance(got.get('cues'), list) and got['cues'] else None


def keep_given(key, name, cues):
    return _keep('given', key, {'name': str(name or '')[:120], 'cues': cues})


def drop_given(key):
    """True when no given file is left for this film (it is gone, or there was none)."""
    f = _kept_file('given', key)
    for n in range(4):
        try:
            f.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.1 * (n + 1))
    return not f.exists()


def heard_kept(key):
    """What speech-to-text made out of this very film before (ears.py): {'cues', 'done'}, or None."""
    return _kept('heard', key)


def keep_heard(key, what):
    return _keep('heard', key, what)


def scratch_dir():
    d = cache_dir() / 'scratch'
    d.mkdir(parents=True, exist_ok=True)
    return d


def audio_wav(src, start, end, path, rate=16000):
    """The film's own sound from `start` to `end` (film seconds) as a mono
    16 kHz WAV at `path`: what a speech-to-text engine reads. (the film time
    of the first sample written, seconds written). The track is THE film's
    (audio_rank): never a commentary."""
    import av
    import wave
    first, frames = None, 0
    with opened(src) as c:
        tracks = [s for s in c.streams if s.type == 'audio']
        if not tracks:
            return float(start), 0.0
        s = min(tracks, key=lambda x: audio_rank(str(getattr(x, 'language', None) or '').lower(), _flags(x),
                                                 (x.metadata or {}).get('title'), int(x.index)))
        zero, tb = _zero(c), s.time_base
        # The seek is the FILE's, not the sound track's. A Matroska file indexes its picture only: asked
        # for a place on the sound track it has no entry, and reads from the start of the file to get
        # there (842 MB for a stretch 50 minutes into a 2 GB film: unseen on a disk here, and on a NAS
        # no stretch was ever heard in time, so she followed a film with no subtitles by nothing).
        # A little earlier than the stretch: the picture's key frame before it is where the file lands.
        try:
            c.seek(max(0, int((start + zero - 2.0) * av.time_base)), backward=True, any_frame=False)
        except Exception:
            pass                                        # a file that cannot seek is read from where it is
        fit = av.AudioResampler(format='s16', layout='mono', rate=rate)
        with wave.open(str(path), 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            for frame in c.decode(s):
                if frame.pts is None:
                    continue
                at = float(frame.pts * tb) - zero
                if at + frame.samples / float(frame.sample_rate or rate) <= start:
                    continue                            # wholly before the stretch (half a second of the last one used to ride in)
                if at >= end:
                    break
                made = fit.resample(frame)
                for piece in (made if isinstance(made, list) else [made]):
                    if piece is None or not piece.samples:
                        continue
                    if first is None:
                        first = at
                    out.writeframes(bytes(piece.planes[0])[:piece.samples * 2])
                    frames += piece.samples
            try:
                rest = fit.resample(None) if first is not None else []      # what the resampler still holds: the stretch's last word
            except Exception:
                rest = []
            for piece in (rest if isinstance(rest, list) else [rest]):
                if piece is not None and piece.samples:
                    out.writeframes(bytes(piece.planes[0])[:piece.samples * 2])
                    frames += piece.samples
    return (float(start) if first is None else first), frames / float(rate)


# ── what she is shown ────────────────────────────────────────────────────────

def _zero(c):
    """Where the file's own clock starts, in seconds. A recording off the air
    can start hours in; the browser calls that moment 0, so film times here
    are counted from it too."""
    try:
        return float(c.start_time or 0) / 1e6
    except Exception:
        return 0.0


def _grab(c, v, t, exact, deadline=None):
    """The frame at film time `t` (exact), or the keyframe at or before it:
    never a later one, she is not shown what has not played yet. Past the
    `deadline` the frame reached so far is given: an earlier moment, never
    no picture."""
    c.seek(max(0, int(t / v.time_base)), stream=v, backward=True)
    last = None
    for n, f in enumerate(c.decode(v)):
        last = f
        if not exact or f.time is None or f.time >= t - 0.05 or n >= MAX_DECODE:
            break
        if deadline is not None and n % 8 == 7 and time.time() > deadline:
            break
    return last


def sheet(src, times, cell_w=CELL_W, cols=None, quality=78):
    """One JPEG of the film at `times` (seconds), in order left to right then
    down, each cell stamped with its film time. Returns (jpeg bytes, the
    film times of the cells): fewer cells than asked when the file gave fewer
    or the time ran out; (None, []) when it gave none. `cell_w` 0: each cell
    as wide as the film itself (FULL_W at most), for one frame shown whole."""
    from PIL import Image, ImageDraw, ImageFont
    times = sorted(float(t) for t in times if t is not None and t >= 0)
    if not times:
        return None, []
    gaps = [b - a for a, b in zip(times, times[1:])]
    exact = bool(gaps) and min(gaps) < EXACT_UNDER_S or len(times) == 1
    cells, deadline = [], time.time() + SHEET_BUDGET_S
    with opened(src) as c:
        vids = list(c.streams.video)
        v = next((s for s in vids if _codec(s) not in STILLS), vids[0] if vids else None)   # a film that IS motion JPEG is still a film
        if v is None:
            return None, []
        v.thread_type = 'AUTO'
        zero = _zero(c)
        # (keyframes are not asked for with skip_frame=NONKEY: an HEVC decoder then
        # hands frames back out of order, a later scene before an earlier one. The
        # first frame decoded after a seek IS the keyframe at or before the moment.)
        size = None
        # NOW first: when the clock runs out (a 4K film, a busy machine, a slow NAS) the cells that are
        # missing are from the middle of the stretch, never the moment the film is at
        for t in [times[-1]] + times[:-1]:
            if time.time() > deadline and t != times[-1]:
                break
            try:
                f = _grab(c, v, t + zero, exact or t == times[-1], deadline)     # the last cell is NOW, to the moment
            except Exception as e:
                logger.debug(f"[MOVIE] no frame at {t:.0f}s: {e}")
                continue
            if f is None:
                continue
            if size is None:
                wide = int(cell_w) if cell_w else max(2, min(int(f.width), FULL_W) // 2 * 2)
                size = (wide, max(2, round(wide * f.height / max(1, f.width) / 2) * 2))
            at = max(0.0, float(f.time) - zero) if f.time is not None else t
            if any(abs(have - at) < 0.5 for have, _ in cells):
                continue                               # the same keyframe twice: one cell
            cells.append((at, f.to_image(width=size[0], height=size[1])))
    if not cells:
        return None, []
    cells.sort(key=lambda cell: cell[0])
    n = len(cells)
    cols = cols or (1 if n == 1 else 2 if n <= 4 else 3 if n <= 9 else 4)
    rows = -(-n // cols)
    im = Image.new('RGB', (size[0] * cols, size[1] * rows))
    draw = ImageDraw.Draw(im)
    try:
        font = ImageFont.load_default(size=18)
    except TypeError:
        font = ImageFont.load_default()
    for i, (at, cell) in enumerate(cells):
        x, y = (i % cols) * size[0], (i // cols) * size[1]
        im.paste(cell, (x, y))
        label = clock(at)
        box = draw.textbbox((x + 8, y + 6), label, font=font)
        draw.rectangle((box[0] - 5, box[1] - 3, box[2] + 5, box[3] + 3), fill=(0, 0, 0))
        draw.text((x + 8, y + 6), label, fill=(255, 255, 255), font=font)
    for q in (quality, 60, 45, 30):                    # a big grainy sheet is made lighter, not dropped
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=q)
        if buf.tell() <= MAX_SHEET_BYTES:
            break
    return buf.getvalue(), [at for at, _ in cells]


def sheet_safely(src, times, timeout=30.0, **kw):
    """sheet() on a thread of its own with a clock on it: a file that makes
    the decoder hang costs her one picture, not the room. One sheet at a
    time; while one is stuck, none is made. Returns (jpeg | None, times)."""
    now = time.time()
    with _sheets:
        if _sheet['since'] is not None and now - _sheet['since'] < ABANDON_S:
            if now - _sheet['told'] > 60:
                _sheet['told'] = now
                logger.warning(f"[MOVIE] a picture is still being made ({now - _sheet['since']:.0f}s): this turn goes without one")
            return None, []
        if _sheet['since'] is not None:
            # one that never came back (a decoder hung on a file, a read that never returns): it is left
            # where it is and no longer holds the next one back, or she would see nothing until a restart
            logger.warning(f"[MOVIE] a picture begun {now - _sheet['since']:.0f}s ago never finished and is given up on")
        _sheet['n'] += 1
        mine, _sheet['since'] = _sheet['n'], now
    got = {}

    def free():
        with _sheets:
            if _sheet['n'] == mine:
                _sheet['since'] = None

    def run():
        try:
            got['out'] = sheet(src, times, **kw)
        except Exception as e:
            logger.warning(f"[MOVIE] no picture of {_name(src)}: {e}")
        finally:
            free()

    th = threading.Thread(target=run, daemon=True, name='movie-sheet')
    try:
        th.start()
    except RuntimeError:                               # no thread to be had: the turn goes without a picture
        free()
        return None, []
    th.join(timeout)
    if th.is_alive():
        logger.warning(f"[MOVIE] the picture of {_name(src)} took over {timeout:.0f}s and was left behind")
        return None, []
    return got.get('out') or (None, [])
