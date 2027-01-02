# sources.py — where the films are. A source is a place Sapphire reads films
# from, added by the person from the shelf:
#
#   folder   a folder on the Sapphire machine, picked by clicking through her
#            folders (browse())
#   device   a folder of a device that has files (a share on a NAS, added
#            under Devices): read over the network through the device's door
#            (core/devices/files.py), nothing mounted
#
# A film's id names its source and its path under it, and resolves back only
# to a video file still inside that source. Films are read in place: nothing
# here writes anything but the list of sources itself (the plugin's own state
# file). A device's login never comes here: it stays with the device.
import os
import re
import secrets
import threading
import time
from pathlib import Path

import movie_files as films

PLUGIN = 'game-movie-night'
GAME = 'movie-night'
STATE_KEY = 'sources'
KINDS = ('folder', 'device')
# What a source HOLDS. The shelf's tabs are these, not the folders' own names: three folders called Movies,
# films and movies were three tabs for one thing (Krem, 2026-12-31). A source has one; the person picks it when
# they add the folder (guessed from its name) and can change it on the shelf.
CATEGORIES = (('movies', 'Movies'), ('tv', 'TV'), ('sports', 'Sports'), ('home', 'Home videos'),
              ('ambient', 'Ambient'), ('other', 'Other'))
_GUESS = (
    ('tv', {'tv', 'tvshows', 'television', 'show', 'shows', 'series', 'episodes', 'anime', 'cartoons'}),
    ('sports', {'sport', 'sports', 'nfl', 'nba', 'mlb', 'nhl', 'f1', 'ufc', 'football', 'soccer', 'hockey',
                'baseball', 'basketball', 'boxing', 'racing', 'matches'}),
    ('home', {'home', 'homevideos', 'family', 'personal', 'camcorder', 'holidays', 'vacation', 'vacations'}),
    ('ambient', {'ambient', 'ambience', 'fireplace', 'fireplaces', 'scenery', 'background', 'backgrounds',
                 'aquarium', 'relax', 'relaxing'}),
)


def category_of(name):
    """The category a folder called `name` most likely holds: by the words of its own name, Movies when
    none of them says."""
    words = set(re.split(r'[^a-z0-9]+', str(name or '').lower()))
    for cat, known in _GUESS:
        if words & known:
            return cat
    return 'movies'


def _category(given, name):
    given = str(given or '').strip().lower()
    return given if given in dict(CATEGORIES) else category_of(name)
SCAN_TTL = 20.0                               # a folder's scan is reused this long
DEVICE_TTL = 60.0                             # a device's: every folder of it is a question over the network
DOWN_TTL = 20.0                               # a device that did not answer is not asked again for this long
FILM_TTL = 30.0                               # a film on a device, once found, is not looked up again for this long
MAX_SOURCES = 24
MAX_BROWSE = 800

DOOR_TTL = 30.0                               # a device's door is asked of core again after this long (its login may have changed)
FIRST_WAIT = 6.0                              # the first walk of a device is waited for this long; then the shelf says "being read"

_lock = threading.Lock()
_walks = {}                                   # source id -> its lock: one walk of a folder at a time, a second asker waits for its result
_busy = {}                                    # source id -> the thread walking that device now
_scans = {}                                   # source id -> (expires, where, entries, why it could not be read)
_going = {}                                   # source id -> (label, entries, opened, track) of a walk going on now: progress()
_films = {}                                   # film id -> (expires, film): films on devices
_doors = {}                                   # device id -> (expires, door)


def _store():
    from core.plugin_loader import plugin_loader
    return plugin_loader.get_plugin_state(PLUGIN)


def _old_folders():
    """The two folders of 0.2 (the gear's movies_dir and tv_dir), as sources
    with the ids their films already had: a film half watched still continues."""
    try:
        import gameroom_core as gc
        old = gc.store.get(f'gamecfg:{GAME}')
    except Exception:
        old = None
    out = []
    for sid, label in (('movies', 'Movies'), ('tv', 'TV')):
        raw = str((old or {}).get(f'{sid}_dir') or '').strip() if isinstance(old, dict) else ''
        if raw:
            out.append({'id': sid, 'kind': 'folder', 'label': label, 'path': os.path.expanduser(raw)})
    return out


def listed():
    """The saved sources, [{id, kind, label, path}] (a device's also has
    `device`). The first read on an install that had 0.2's two folders takes
    those over, once."""
    store = _store()
    got = store.get(STATE_KEY)
    if got is None:
        got = _old_folders()
        store.save(STATE_KEY, got)
    # (a source saved before there were categories is read as what its name says, until the person says)
    return [dict(s, category=_category(s.get('category'), s.get('label')))
            for s in got if isinstance(s, dict) and s.get('id') and s.get('kind') in KINDS]


def set_category(sid, category):
    """What a source holds, said by the person. The source; ValueError says why not."""
    category = str(category or '').strip().lower()
    if category not in dict(CATEGORIES):
        raise ValueError('That is not one of the shelf\'s categories.')
    have = listed()
    src = next((s for s in have if s['id'] == sid), None)
    if not src:
        raise ValueError('No such source.')
    src['category'] = category
    _store().save(STATE_KEY, have)
    return src


# ── devices ──────────────────────────────────────────────────────────────────

def _door(device_id):
    """A device's files. OSError, in words, when there is no such door."""
    with _lock:
        hit = _doors.get(device_id)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        from core.devices import files
        from core.devices.engine import DeviceError
    except ImportError:
        raise OSError('This Sapphire is too old to read network shares. Update it.')
    try:
        door = files.door(device_id)
    except DeviceError as e:
        raise OSError(str(e))
    except Exception as e:                            # a core half updated (the door without the engine's side of it): words, not a 500
        raise OSError(f'This Sapphire could not open the device ({type(e).__name__}). Update it.')
    with _lock:
        _doors[device_id] = (time.time() + DOOR_TTL, door)
    return door


def devices():
    """The devices films can be added from: {ready, devices: [{id, label}]}.
    ready = this Sapphire has the door at all."""
    try:
        from core.devices import files
    except ImportError:
        return {'ready': False, 'devices': []}
    return {'ready': True, 'devices': [{'id': d.id, 'label': d.label} for d in files.doors(online=False)]}


def place(src):
    """The place a source's films are read from (movie_files.Local or Under)."""
    if src['kind'] == 'device':
        device = src['device']
        _door(device)                                 # no such device is said now, not at the first read
        return films.Under(lambda: _door(device), src.get('path') or '')
    return films.Local(src['path'])


def _where(src):
    return f"{src.get('device', '')}:{src.get('path', '')}"


def state_of(src):
    """(state, why). folder: 'ok', 'missing', 'unreadable'. device: 'ok',
    'reading' (its first walk is still going), or 'offline' with the device's
    own words, as the last walk found it."""
    if src['kind'] == 'device':
        with _lock:
            hit = _scans.get(src['id'])
            walking = src['id'] in _busy
        if not hit or hit[1] != _where(src):
            return ('reading', '') if walking else ('ok', '')
        return ('offline', hit[3]) if hit[3] else ('ok', '')
    p = Path(str(src.get('path') or ''))
    if not p.is_absolute() or not p.is_dir():
        return 'missing', ''
    return ('ok', '') if films.readable(p) else ('unreadable', '')


def _room(have, clash):
    if clash:
        raise ValueError('That folder is already on the shelf.')
    if len(have) >= MAX_SOURCES:
        raise ValueError('That is as many sources as the shelf holds. Remove one first.')


def add_folder(path, label='', category=''):
    """Add a folder as a source. Returns the source; ValueError says why not,
    in words for the person."""
    raw = str(path or '').strip()
    p = Path(os.path.expanduser(raw)) if raw else None
    if not p or not p.is_absolute():
        raise ValueError('Pick a folder first.')
    if not p.is_dir():
        raise ValueError(f'{p} is not a folder Sapphire can see.')
    if not films.readable(p):
        raise ValueError(f"Sapphire's own user may not read {p}.")
    if os.name != 'nt' and p.parent == p:
        raise ValueError('That is the whole machine. Pick the folder the films are in.')
    have = listed()
    _room(have, any(s['kind'] == 'folder' and Path(s['path']) == p for s in have))
    src = {'id': 'f' + secrets.token_hex(4), 'kind': 'folder',
           'label': (str(label or '').strip() or p.name or str(p))[:60], 'path': str(p)}
    src['category'] = _category(category, src['label'])
    _store().save(STATE_KEY, have + [src])
    return src


def add_device(device_id, path='', label='', category=''):
    """Add a folder of a device as a source. ValueError says why not."""
    path = str(path or '').strip('/')
    try:
        door = _door(device_id)
        seen = door.list(path)
    except (OSError, ValueError) as e:
        raise ValueError(str(e))
    if not path and not _videos(seen):
        raise ValueError('That is the whole device. Pick the folder the films are in.')
    have = listed()
    _room(have, any(s['kind'] == 'device' and s.get('device') == door.id and s.get('path', '') == path for s in have))
    src = {'id': 'n' + secrets.token_hex(4), 'kind': 'device', 'device': door.id,
           'label': (str(label or '').strip() or path.rpartition('/')[2] or door.label)[:60], 'path': path}
    src['category'] = _category(category, src['label'])
    _store().save(STATE_KEY, have + [src])
    return src


def film_keys(sid):
    """The keys of a source's films as it was last listed; a folder on this
    machine not listed since the start is walked now (cheap), a device is not
    asked (it may be why the source is being removed). For what was kept for
    them before eyes.owned noted whose it was."""
    with _lock:
        hit = _scans.get(sid)
    entries = hit[2] if hit else None
    if entries is None:
        src = next((s for s in listed() if s['id'] == sid), None)
        entries = _scan_one(src)[0] if src and src['kind'] != 'device' else []
    return [f"{e['id']}:{e['size']}:{e['mtime']}" for e in entries]


def remove(sid):
    """Take a source off the shelf. Its films are not touched."""
    have = listed()
    left = [s for s in have if s['id'] != sid]
    if len(left) == len(have):
        return False
    _store().save(STATE_KEY, left)
    with _lock:
        _scans.pop(sid, None)
        _films.clear()
        _doors.clear()
    return True


def _scan_one(src):
    """(entries, why) of one source, walked now. While it walks, progress()
    says how far it is."""
    entries, opened, track = [], [0], [[0, 0], [0, 0]]
    with _lock:
        _going[src['id']] = (src.get('label', ''), entries, opened, track)
    try:
        films.walk(place(src), '', src['id'], 0, entries, opened, track)
    except (OSError, ValueError) as e:
        return [], (str(e) or 'It did not answer.') if src['kind'] == 'device' else ''
    finally:
        with _lock:
            _going.pop(src['id'], None)
    entries.sort(key=lambda e: (e['title'].lower(), e['name'].lower()))
    return entries, ''


def progress():
    """The walks going on now, for the shelf's bar: {source id: {label,
    videos, folders, part}}. Counts and the source's own label, never a
    file's name. part: how far through the folders of its top two levels,
    0 to 1, or None while that is not known (the top has not answered yet,
    or holds no folders)."""
    with _lock:
        going = dict(_going)
    out = {}
    for sid, (label, entries, opened, track) in going.items():
        (d0, n0), (d1, n1) = track[0], track[1]
        part = round(min(1.0, (d0 + (d1 / n1 if n1 else 0)) / n0), 3) if n0 else None
        out[sid] = {'label': label, 'videos': len(entries), 'folders': opened[0], 'part': part}
    return out


def _kept(sid, where, fresh=True):
    with _lock:
        hit = _scans.get(sid)
    return hit if hit and hit[1] == where and (not fresh or hit[0] > time.time()) else None


def _walk_device(src):
    """Walk a device's folder on a thread of its own, unless one is at it
    already. The walk is a question over the network per folder, and a NAS
    that is stuck answers none of them: no request waits for it. Returns the
    thread when this call started it."""
    sid, where = src['id'], _where(src)

    def run():
        try:
            entries, why = _scan_one(src)
            with _lock:
                _scans[sid] = (time.time() + (DOWN_TTL if why else DEVICE_TTL), where, entries, why)
        finally:
            with _lock:
                _busy.pop(sid, None)
    with _lock:
        if sid in _busy:
            return None
        th = _busy[sid] = threading.Thread(target=run, daemon=True, name='movie-walk')
    th.start()
    return th


def scan():
    """Every video in every source that is there, A to Z within a source.
    A folder here is walked now (each source under its own lock). A device is
    never walked by the asker: what its last walk found is given, and a walk
    that is due runs behind it. Only its very first walk is waited for, and
    not for long (state_of says 'reading' meanwhile)."""
    out = []
    for src in listed():
        sid, where = src['id'], _where(src)
        if src['kind'] == 'device':
            if not _kept(sid, where):
                started = _walk_device(src)
                if started and not _kept(sid, where, fresh=False):
                    started.join(FIRST_WAIT)
            hit = _kept(sid, where, fresh=False)
            out.extend(hit[2] if hit else [])
            continue
        if state_of(src)[0] != 'ok':
            continue
        hit = _kept(sid, where)
        if not hit:
            with _lock:
                mine = _walks.setdefault(sid, threading.Lock())
            with mine:
                hit = _kept(sid, where)               # walked while we waited
                if not hit:
                    entries, _why = _scan_one(src)
                    hit = (time.time() + SCAN_TTL, where, entries, '')
                    with _lock:
                        _scans[sid] = hit
        out.extend(hit[2])
    return out[:films.MAX_FILES]


def forget_scans():
    with _lock:
        _scans.clear()
        _films.clear()
        _doors.clear()


def resolve(vid):
    """The film an id names, or None: a bad id, a source that is gone, a path
    that left its source (through a symlink too), not a video, gone, a device
    that does not answer.

    {id, source, rel, name, title, key, fs, path, src}: `fs` is the place it
    is read from and `rel` its path there; `path` is its own path on this
    machine, None for a film on a device; `src` is what eyes.py opens (that
    path, or a call that gives the file to read). `key` changes when the file
    does (its size or its date): what was read from the old file is not the
    new one's."""
    parsed = films.parse_id(vid)
    if not parsed:
        return None
    sid, rel = parsed
    src = next((s for s in listed() if s['id'] == sid), None)
    name = rel.rpartition('/')[2]
    if not src or Path(name).suffix.lower() not in films.VIDEO_TYPES:
        return None
    device = src['kind'] == 'device'
    if device:
        with _lock:
            hit = _films.get(vid)
        if hit and hit[0] > time.time() and hit[1]['where'] == _where(src):
            return hit[1]
    try:
        fs = place(src)
        path = fs.local(rel)
        st = fs.stat(rel)
    except (OSError, ValueError, RuntimeError):
        return None
    if st['dir']:
        return None
    film = {'id': vid, 'source': sid, 'rel': rel, 'name': name, 'title': films.shown_title(name, rel.rpartition('/')[0]),
            'key': f"{vid}:{st['size']}:{st['mtime']}", 'size': st['size'], 'where': _where(src),
            'fs': fs, 'path': path, 'src': path or (lambda: fs.open(rel))}
    if device:
        with _lock:
            if len(_films) > 500:
                _films.clear()
            _films[vid] = (time.time() + FILM_TTL, film)
    return film


def why_not(vid):
    """Why resolve() found no film, in words for the person: a device that
    does not answer says so itself; anything else is 'No such film.'"""
    parsed = films.parse_id(vid)
    src = next((s for s in listed() if parsed and s['id'] == parsed[0]), None)
    if src and src['kind'] == 'device':
        try:
            place(src).stat(parsed[1])
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            return str(e) or 'The device did not answer.'
    return 'No such film.'


# ── picking a folder ─────────────────────────────────────────────────────────

def _starts():
    """Where the picker opens: the places films usually are."""
    if os.name == 'nt':
        return _drives()
    out = [str(Path.home())]
    for p in ('/mnt', '/media', '/srv', '/data', '/'):
        if os.path.isdir(p) and p not in out:
            out.append(p)
    return out


def _drives():
    """The drives Windows has, as Windows lists them. Not by asking each of
    the 26 letters whether it is a folder: an empty card reader or a network
    drive that is away holds that question for seconds, each."""
    try:
        return sorted(os.listdrives())                  # Python 3.12
    except AttributeError:
        pass
    try:
        import psutil
        found = sorted({p.mountpoint for p in psutil.disk_partitions(all=False) if p.mountpoint})
        if found:
            return found
    except Exception:
        pass
    import string
    return [f'{d}:\\' for d in string.ascii_uppercase if os.path.isdir(f'{d}:\\')]


def _videos(items):
    return sum(1 for f in items if not f['dir'] and Path(f['name']).suffix.lower() in films.VIDEO_TYPES)


def browse(path='', device=''):
    """One folder for the picker: its sub-folders by name and how many video
    files sit right in it. Of the Sapphire machine (no path = the starting
    places), or of a device (no path = its top: the shares of a NAS).
    Folders only, and a count: no file of the person's is named."""
    raw = str(path or '').strip()
    if device:
        raw = raw.strip('/')
        try:
            door = _door(device)
            items = door.list(raw)
        except (OSError, ValueError) as e:
            raise ValueError(str(e))
        dirs = sorted(({'name': f['name'], 'path': f"{raw}/{f['name']}" if raw else f['name']}
                       for f in items if f['dir'] and not films.skipped(f['name'])), key=lambda d: d['name'].lower())
        videos = _videos(items)
        return {'device': door.id, 'label': door.label, 'path': raw, 'parent': raw.rpartition('/')[0], 'videos': videos,
                'category': category_of(raw.rpartition('/')[2]),
                'dirs': dirs[:MAX_BROWSE], 'more': max(0, len(dirs) - MAX_BROWSE), 'addable': bool(raw) or videos > 0}
    if not raw:
        return {'path': '', 'parent': '', 'videos': 0, 'addable': False,
                'dirs': [{'name': p, 'path': p} for p in _starts()]}
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute() or not p.is_dir():
        raise ValueError(f'{raw} is not a folder Sapphire can see.')
    dirs, videos = [], 0
    try:
        with os.scandir(p) as it:
            for f in it:
                if f.name.startswith('.') or not films._own(f):      # what Windows marks hidden is not counted either
                    continue
                try:
                    if f.is_dir():
                        if films.skipped(f.name):
                            continue
                        dirs.append({'name': f.name, 'path': f.path})
                    elif Path(f.name).suffix.lower() in films.VIDEO_TYPES:
                        videos += 1
                except OSError:
                    continue
    except OSError:
        raise ValueError(f"Sapphire's own user may not read {p}.")
    dirs.sort(key=lambda d: d['name'].lower())
    parent = str(p.parent) if p.parent != p else ''
    return {'path': str(p), 'parent': parent, 'videos': videos, 'addable': True, 'category': category_of(p.name),
            'dirs': dirs[:MAX_BROWSE], 'more': max(0, len(dirs) - MAX_BROWSE)}
