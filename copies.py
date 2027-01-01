# copies.py — the copies of films a browser can play, and the one being made.
#
# A film whose picture or sound the person's browser can't play (H.265, AC3,
# DTS) gets a copy made on the Sapphire machine by convert.py, a program of
# its own (core/process_manager.py starts and stops it). The copy is HLS: it
# plays while it is still being made, and afterwards it is kept, so the next
# time it starts at once. Two kinds per film: 't' (picture and sound redone)
# and 'c' (the picture is H.264 already and is copied, only the sound redone).
#
# Copies live in Sapphire's cache folder (eyes.cache_dir: out of backups and
# folder syncs), and are the only large thing this plugin writes. The gear
# caps their total size: unfinished copies go first, then the copy played
# longest ago. One copy is made at a time.
#
# A copy that stopped before its end (it failed, Sapphire restarted, another
# film took the one place) is KEPT: the part that exists is what someone may
# be watching. It goes when the film is asked for again (made anew from the
# start), or first of all when room is needed. The one exception is a full
# disk: that copy's pieces are removed at once (Sapphire's own files share
# the disk). No copy is started without room for it.
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

import convert
import eyes

logger = logging.getLogger(__name__)

KINDS = ('t', 'c')
STALL_S = 90                # a copy whose progress has not moved for this long is stopped
START_GRACE_S = 60          # ...once it has had this long to begin
PLAYABLE_S = 12             # this much of a copy must exist before the board starts it
FULL = 'The disk is almost full'    # convert.py's words for a copy it stopped (or that ended) for want of room
SPARE = 3 * 1024 ** 3       # room that must be left over on the disk beside a copy's own size
FROM_ENV = '-'              # convert.py's film argument when the film is on a device
SOURCE_ENV = 'MOVIE_NIGHT_SOURCE'
_NAME = re.compile(r'index\.m3u8|s\d{5}\.ts')
_EXTINF = re.compile(r'#EXTINF:([0-9.]+)')

_lock = threading.Lock()
_asking = threading.Lock()   # held for the whole of want(): one asker at a time
_job = None                 # {'dir', 'pm', 'began', 'film'}: the copy being made, at most one
_failed = {}                # folder name -> why the last try at it stopped


def root():
    return eyes.cache_dir() / 'copies'


def folder(film, kind):
    name = hashlib.sha1(f"{film['key']}|{kind}".encode('utf-8')).hexdigest()[:24]
    return root() / name


def _read(path):
    try:
        got = json.loads(Path(path).read_text(encoding='utf-8'))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _ready(d):
    """Seconds of the copy that can be played now: the pieces its playlist names."""
    try:
        text = (d / 'index.m3u8').read_text(encoding='utf-8')
    except OSError:
        return 0.0
    return sum(float(x) for x in _EXTINF.findall(text))


def _wipe(d):
    """Remove one copy's folder. Only ever a folder directly under root()."""
    d = Path(d)
    if d.parent != root() or not re.fullmatch(r'[0-9a-f]{24}', d.name):
        raise RuntimeError(f'not a copy folder: {d}')
    for n in range(4):
        shutil.rmtree(d, ignore_errors=True)
        if not d.exists():
            return
        time.sleep(0.3 * (n + 1))                       # Windows: a piece the browser is still fetching cannot go yet
    logger.info(f"[MOVIE] a copy's folder could not be removed whole (a file in it is still open): {d.name}")


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _old_way(done):
    """A finished copy whose picture was redone by a converter older than
    convert.MADE (a picture only copied is as it was in the file)."""
    return bool(done) and done.get('encoder') != 'copy' and _num(done.get('made'), 1) < convert.MADE


def _still_right(film, d):
    """An old-way copy of a film whose frame times were in order all along is
    as right as a new one (the old converter went wrong only on shuffled
    times): marked as made the new way and kept, where every H.265 copy on
    the disk (2 to 9 GB each) used to be made again. Under want()'s lock."""
    done = _done(d)
    if not _old_way(done):
        return False
    try:
        if (eyes.probe(film['src']).get('video') or {}).get('shuffled') is not False:
            return False
    except Exception:
        return False
    done['made'] = convert.MADE
    return bool(convert._write(d / 'done.json', done))


def _running(job):
    try:
        return bool(job and job['pm'].is_running())
    except Exception:
        return False


def _done(d):
    return _read(d / 'done.json')


def status(film, kind):
    """{state, ready_to, total, speed, encoder, error}. state: 'none' (no copy
    and none being made), 'running', 'done', 'failed'."""
    global _job
    d = folder(film, kind)
    done = _done(d)
    if _old_way(done):
        # A redone picture made the way an older converter made them, which was wrong (frames stamped
        # with shuffled times: 14 frames a second of a 24-frame film). It is as good as not made, and
        # that is all that is said HERE: this is asked by anyone, at any moment, and a folder removed
        # here could be the one want() had just begun to fill. want() removes it, under its own lock,
        # when the film is opened. A copy whose picture was only copied is as it was in the file and stays.
        done = None
    with _lock:
        job = _job if _job and _job['dir'] == d else None
        if done and job:
            _job = job = None                           # finished: the next film may start its own
        why = _failed.get(d.name)
    if done:
        return {'state': 'done', 'ready_to': _num(done.get('duration')) or _ready(d),
                'total': _num(done.get('duration')), 'encoder': done.get('encoder')}
    if job is None:
        return {'state': 'failed', 'error': why} if why else {'state': 'none'}
    prog = _read(d / 'progress.json')
    out = {'state': 'running', 'ready_to': _ready(d), 'total': _num(prog.get('total')),
           'speed': prog.get('speed'), 'encoder': prog.get('encoder')}
    if _running(job):
        try:
            moved = (d / 'progress.json').stat().st_mtime
        except OSError:
            moved = 0.0
        quiet = time.time() - max(moved, job['began'])
        if quiet > (STALL_S if moved > job['began'] else START_GRACE_S + STALL_S):
            _fail(job, 'The copy stopped moving and was ended. The file may be damaged.')
            return {'state': 'failed', 'error': _failed.get(d.name)}
        return out
    if _done(d) and not _old_way(_done(d)):
        return status(film, kind)                       # it finished between the two looks: a whole copy, kept
    _fail(job, _read(d / 'error.json').get('error') or 'The copy ended early. See user/logs/movie-night-convert.log.')
    return {'state': 'failed', 'error': _failed.get(d.name)}


def _fail(job, why):
    global _job
    logger.warning(f"[MOVIE] copy of {job['film']} failed: {why}")
    _end(job, why)


def _end(job, why=None):
    """A job that is over: its program stopped. What it made is kept, whole
    or not (someone may be watching the part that exists), unless it ended
    for want of disk room. `why` is what the next asker is told."""
    global _job
    try:
        job['pm'].stop()
    except Exception:
        pass
    with _lock:
        if why:
            _failed[job['dir'].name] = why
        if _job is job:
            _job = None
    if why and FULL in why and not _done(job['dir']):
        _wipe(job['dir'])


def _need(film, kind):
    """Bytes of disk a copy of this film will take, roughly, and on the safe
    side. Sound only redone (kind 'c'): the picture is kept as it is, so the
    copy is as big as the film (a Blu-ray's own picture: 20 to 35 GB). The
    picture redone: 2 to 9 GB for two hours, never more than the film."""
    size = int(film.get('size') or 0)
    if not size:
        try:
            size = Path(film['path']).stat().st_size
        except (OSError, TypeError, KeyError):
            size = 8 * 1024 ** 3
    return int(size * 1.03) if kind == 'c' else min(size, 12 * 1024 ** 3)


def _room(film, kind):
    """Why this copy cannot be started for want of disk room, or ''."""
    try:
        root().mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(root()).free
    except OSError:
        return ''
    need = _need(film, kind) + SPARE
    if free >= need:
        return ''
    gb = 1024 ** 3
    return (f"{FULL}: a copy of this film needs about {need / gb:.0f} GB and {free / gb:.0f} GB are free on the "
            f"Sapphire machine. Make room, or lower Room for copies in the gear so older copies go.")


def want(film, kind, cap_gb=20):
    """Make sure a copy of `film` exists or is being made; returns status().
    A copy of another film still being made is ended for it: one at a time.
    One asker at a time, start to end: two at once made two programs write
    one folder."""
    with _asking:
        return _want(film, kind if kind in KINDS else 't', cap_gb)


def _want(film, kind, cap_gb):
    global _job
    d = folder(film, kind)
    st = status(film, kind)
    if st['state'] == 'none' and film.get('src') is not None and _still_right(film, d):
        st = status(film, kind)
    if st['state'] in ('done', 'running'):
        _touch(d)
        return st
    with _lock:
        other = _job
        _failed.pop(d.name, None)
    if other:
        whole = bool(_done(other['dir']))
        _end(other, None if whole else 'Another film needed the one place where copies are made. Open this film again to make its copy.')
        if not whole:
            logger.info(f"[MOVIE] the unfinished copy of {other['film']} was ended for another film")
    _end_orphan(d)
    if d.exists():
        _wipe(d)                                        # what an earlier run left unfinished
    _evict(cap_gb, keep=d)
    short = _room(film, kind)
    if short:
        logger.warning(f"[MOVIE] no copy of {film['name']}: {short}")
        with _lock:
            _failed[d.name] = short
        return status(film, kind)
    try:
        where = film['fs'].reopen(film['rel']) if film.get('fs') else {'path': str(film['path'])}
    except (OSError, ValueError) as e:
        where = None
        logger.info(f"[MOVIE] no way to read {film['name']} from the copy program: {e}")
    if not where:
        with _lock:
            _failed[d.name] = "A copy of a film on this device can't be made: its plugin gives no way to read it from another program."
        return status(film, kind)
    d.mkdir(parents=True, exist_ok=True)
    eyes.owned(d.name, film['key'])                     # whose copy this is: it goes when its source does
    opts = json.dumps({'copy_video': kind == 'c', 'parent': os.getpid()})
    # how to open it goes in the program's environment, never on its command line (every user of the
    # machine can read that): a film's name and folder are the person's, and a device's door may hold a login
    pm = _start([FROM_ENV, str(d), opts], where)
    if pm is None:
        with _lock:
            _failed[d.name] = 'The copy could not be started. See user/logs/movie-night-convert.log.'
        _wipe(d)
        return status(film, kind)
    with _lock:
        _job = {'dir': d, 'pm': pm, 'began': time.time(), 'film': film['name']}
    logger.info(f"[MOVIE] making a copy of {film['name']} a browser can play ({'sound only' if kind == 'c' else 'picture and sound'})")
    return status(film, kind)


def _end_orphan(d):
    """A convert.py from before a restart or a reload may still be writing
    this folder (its number is in pid.json): it is ended before the folder is
    used again. Only a process whose own command line names this folder."""
    pid = _read(d / 'pid.json').get('pid')
    if not pid:
        return
    try:
        import psutil
        p = psutil.Process(int(pid))
        if str(d) in ' '.join(p.cmdline()):
            p.terminate()
            p.wait(8)
            logger.info(f"[MOVIE] a copy program left from before ({pid}) was ended")
    except Exception:
        pass


def _start(args, source=None):
    """convert.py as a program of its own, by the app's process manager (its
    log: user/logs/movie-night-convert.log). The started manager, or None.
    `source` (a film on a device: how to open it, maybe with a login) goes to
    the program in its environment, never on its command line, which every
    user of the machine can read."""
    import os
    from core.paths import PROJECT_ROOT
    from core.process_manager import ProcessManager
    script = Path(__file__).absolute().parent / 'convert.py'
    env = (lambda: {**os.environ, SOURCE_ENV: json.dumps(source)}) if source else None
    pm = ProcessManager(script_path=script, log_name='movie-night-convert', base_dir=PROJECT_ROOT,
                        command_args=[sys.executable, str(script), *args], env_callback=env)
    return pm if pm.start() else None


def _touch(d):
    try:
        (d / 'used').write_text(str(int(time.time())), encoding='utf-8')
    except OSError:
        pass


def _size(d):
    total = 0
    try:
        for f in d.iterdir():
            total += f.stat().st_size
    except OSError:
        pass
    return total


def _evict(cap_gb, keep=None):
    """Finished copies over the cap go, the one played longest ago first."""
    try:
        cap = max(1.0, float(cap_gb or 20)) * 1024 ** 3
    except (TypeError, ValueError):
        cap = 20 * 1024 ** 3
    try:
        dirs = [d for d in root().iterdir() if d.is_dir() and d != keep and re.fullmatch(r'[0-9a-f]{24}', d.name)]
    except OSError:
        return
    with _lock:
        busy = _job['dir'] if _job else None

    def used(d):
        try:
            return (d / 'used').stat().st_mtime
        except OSError:
            return 0.0
    # what was never finished goes before any whole copy, then the copy played longest ago
    sized = sorted(((bool(_done(d)), used(d), _size(d), d) for d in dirs if d != busy), key=lambda x: x[:2])
    sized = [x[1:] for x in sized]
    total = sum(s for _, s, _ in sized)
    for _, size, d in sized:
        if total <= cap:
            break
        _wipe(d)
        total -= size
        logger.info(f"[MOVIE] an old copy was removed to stay under the cap ({size / 1024 ** 3:.1f} GB)")


def file(film, kind, name):
    """The path of one file of a copy (its playlist, one of its pieces), or
    None: no such copy, or a name that is not one of a copy's."""
    if kind not in KINDS or not _NAME.fullmatch(str(name or '')):
        return None
    return file_in(folder(film, kind), name)


def file_in(d, name):
    """The same, of a copy's folder already known (no look at the film: a
    piece of a copy on this disk is served whether or not the film's NAS
    answers right now)."""
    if not d or not _NAME.fullmatch(str(name or '')):
        return None
    p = Path(d) / name
    return p if p.parent.parent == root() and p.is_file() else None


def forget_source(names, keys=()):
    """A source was taken off the shelf: the copies of its films go (a copy
    is the one large thing kept, and nothing will play it again). `names` =
    what eyes.forget_source found to be that source's; `keys` = its films'
    keys as last listed, for copies made before owners were noted. One being
    made is ended first. Under want()'s own lock."""
    names = set(names) | {hashlib.sha1(f'{k}|{kind}'.encode('utf-8')).hexdigest()[:24] for k in keys for kind in KINDS}
    gone = 0
    with _asking:
        for n in names:
            d = root() / n
            if not re.fullmatch(r'[0-9a-f]{24}', n) or not d.is_dir():
                continue
            with _lock:
                job = _job if _job and _job['dir'] == d else None
            if job:
                _end(job)
            _end_orphan(d)
            _wipe(d)
            with _lock:
                _failed.pop(n, None)
            gone += 1
    if gone:
        logger.info(f"[MOVIE] a source was removed: {gone} copy(ies) of its films removed with it")
    return gone


def stop_all():
    """The plugin is going: the copy being made is ended (an unfinished one is
    removed, a whole one is kept)."""
    with _lock:
        job = _job
    if job:
        _end(job)
