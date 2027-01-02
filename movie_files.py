# movie_files.py — what Movie Night knows about a film file by its name alone:
# which files are films, the id a film has in the browser, its title, and the
# subtitle file beside it, and the two kinds of place a film is read from (a
# folder here, a folder of a device). Where the films are is sources.py; what is inside a
# file (codecs, frames, subtitle tracks) is eyes.py. Nothing here writes.
import base64
import os
import re
from pathlib import Path

VIDEO_TYPES = {
    '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm',
    '.mkv': 'video/x-matroska', '.mov': 'video/quicktime', '.avi': 'video/x-msvideo',
    '.mpg': 'video/mpeg', '.mpeg': 'video/mpeg', '.ts': 'video/mp2t', '.wmv': 'video/x-ms-wmv',
}
SUB_EXTS = ('.srt', '.vtt', '.ass', '.ssa')
MAX_DEPTH = 5
MAX_FILES = 5000
MAX_FOLDERS = 20000         # folders one scan opens at most: a source that is a whole disk ends, it does not hang
MAX_SUB_BYTES = 4 * 1024 * 1024
MAX_CUES = 20000            # a three-hour film has some 2,500 lines
MAX_LINE = 2000             # chars of one line of a subtitle file that are looked at
# Folders a NAS or a Windows disk keeps for itself: a recycle bin puts deleted films back on the
# shelf, a snapshot folder lists every film once per snapshot. By whole name, any case: a film
# may well start with # or $ ("#Alive", "$9.99").
SKIP_FOLDERS = frozenset(('#recycle', '#snapshot', '@eadir', '@recycle', '@recently-snapshot', '@tmp', '$recycle.bin',
                          'system volume information', 'lost+found', 'recycler', 'recycle.bin', 'network trash folder'))


# Windows' own folders: a person who adds C:\ (or their whole user folder) wants their films, not every
# clip a program keeps, and these would use up the walk before their films are reached.
SKIP_ON_WINDOWS = frozenset(('windows', 'program files', 'program files (x86)', 'programdata', 'appdata',
                             '$windows.~bt', '$windows.~ws', 'msocache', 'perflogs', 'recovery'))


def skipped(name, is_dir=True):
    """A name the shelf and the picker pass over: hidden, or (a folder) one a
    NAS or Windows keeps for itself."""
    low = name.lower()
    return name.startswith('.') or (is_dir and (low in SKIP_FOLDERS or (os.name == 'nt' and low in SKIP_ON_WINDOWS)))


def _own(entry):
    """False for what Windows marks hidden or system, and for a junction (a
    folder that is really somewhere else: its films would be listed and then
    refused as outside the source). Elsewhere everything is the person's."""
    if os.name != 'nt':
        return True
    try:
        attrs = entry.stat(follow_symlinks=False).st_file_attributes
    except (OSError, AttributeError):
        return True
    return not attrs & (0x2 | 0x4 | 0x400)             # HIDDEN, SYSTEM, REPARSE_POINT
_SID = re.compile(r'[a-z0-9]{1,24}')


def readable(folder):
    """Sapphire's own user can list it (a folder copied in as root, a share
    not mounted yet: a folder, and nothing in it to see)."""
    try:
        with os.scandir(folder) as it:
            next(it, None)
        return True
    except OSError:
        return False


# ── ids ──────────────────────────────────────────────────────────────────────

def make_id(sid, rel):
    raw = f'{sid}/{rel}'.encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def parse_id(vid):
    """(source id, rel) or None. rel is a clean relative path: no '..' or
    '.', no empty part, no backslash, no NUL."""
    s = str(vid or '')
    if not s or len(s) > 2000 or not re.fullmatch(r'[A-Za-z0-9_-]+', s):
        return None
    try:
        raw = base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)).decode('utf-8')
    except Exception:
        return None
    root, _, rel = raw.partition('/')
    if not _SID.fullmatch(root) or not rel or '\\' in rel or '\x00' in rel:
        return None
    if any(part in ('', '.', '..') for part in rel.split('/')):
        return None
    return root, rel


def media_type(path):
    return VIDEO_TYPES.get(Path(str(path)).suffix.lower(), 'application/octet-stream')


_YEAR = re.compile(r'(?<!\w)[\(\[]?((?:19|20)\d{2})[\)\]]?(?=\s|$)')


def title_of(name):
    """'The.Thing.1982.1080p.BluRay.mkv' -> 'The Thing (1982)'. The year is
    a bracketed one if there is one, else the last one that has a title
    before it ('Blade Runner 2049 (2017)', '2001 A Space Odyssey 1968'). A
    name with no year comes back as itself, dots and underscores as spaces,
    no extension."""
    stem = Path(str(name)).stem
    s = re.sub(r'[._]+', ' ', stem).strip()
    hits = [m for m in _YEAR.finditer(s) if s[:m.start()].strip()]
    if hits:
        wrapped = [m for m in hits if m.group(0)[0] in '([']
        m = (wrapped or hits)[-1]
        return f"{s[:m.start()].strip()} ({m.group(1)})"
    return s or stem


# ── an episode of a show ─────────────────────────────────────────────────────
# The shelf groups a TV source by show and season, and knows which episode comes next. What says it is the
# file's own name ('Show.S01E02.Title.mkv', '1x02 Title.mkv') and the folders it sits in ('Show/Season 1/').

_EP = re.compile(r'(?<![a-z0-9])s(\d{1,2})[ ._-]?e(\d{1,3})(?:[ ._-]?e\d{1,3})*(?!\d)|(?<![a-z0-9])(\d{1,2})x(\d{2,3})(?!\d)', re.I)
_SEASON_DIR = re.compile(r'^(?:season|series|staffel|s)[ ._-]*0*(\d{1,2})$', re.I)
_SPECIALS = ('specials', 'extras', 'featurettes', 'bonus')
_RELEASE = re.compile(r'(?<![a-z0-9])(2160p|1080p|1080i|720p|576p|480p|web|webrip|web-dl|webdl|bluray|blu-ray|brrip|bdrip|'
                      r'dvdrip|dvd|hdtv|pdtv|x264|x265|h264|h265|h 264|h 265|hevc|avc|10bit|aac|ac3|dts|proper|repack|'
                      r'remux|uhd|hdr|amzn|nf)(?![a-z0-9]).*$', re.I)


def _spaced(text):
    return re.sub(r'\s+', ' ', re.sub(r'[._]+', ' ', str(text or ''))).strip(' -')


def episode_of(name, folder=''):
    """Where a file sits in a show: {'show', 'season', 'episode', 'title'}, or None when neither its name nor
    its folders say it is an episode. `folder` is its folder inside the source, '/' between the parts.
    show: what the file's own name says before 'S01E02', else the folder it is under (not a 'Season 1'
    folder); '' = the source itself is the show. season 0 = specials. episode None = not numbered: such a
    file is one of the show (it sits in its folder) and is put in order by its name."""
    stem = _spaced(Path(str(name)).stem)
    parts = [p.strip() for p in str(folder or '').split('/') if p.strip()]
    season_dir = next((int(m.group(1)) for m in map(_SEASON_DIR.match, parts) if m), None)
    special = any(p.lower() in _SPECIALS for p in parts)
    top = parts[0] if parts and not _SEASON_DIR.match(parts[0]) and parts[0].lower() not in _SPECIALS else ''
    m = _EP.search(stem)
    if not m and not top and season_dir is None and not special:
        return None
    said = _spaced(stem[:m.start()]) if m else ''
    season = int(m.group(1) or m.group(3)) if m else (0 if special else season_dir if season_dir is not None else 1)
    return {'show': said or _spaced(top), 'season': season,
            'episode': int(m.group(2) or m.group(4)) if m else None,
            'title': _spaced(_RELEASE.sub('', stem[m.end():])) if m else stem}


def shown_title(name, folder=''):
    """What a file is called on the shelf and to her: a film by title_of; an episode as its show, its number
    and its own title, 'Some Show S01E02 The Long Night', with the release's words taken off."""
    ep = episode_of(name, folder)
    if not ep or ep['episode'] is None:
        return title_of(name)
    return ' '.join(x for x in (ep['show'], f"S{ep['season']:02d}E{ep['episode']:02d}", ep['title']) if x)


# ── the shelf ────────────────────────────────────────────────────────────────

class Local:
    """A folder on the Sapphire machine as a place films are read from. The
    same four calls a device's door has (core/devices/files.py), so a film on
    a disk here and one on a NAS are read by one code. Paths are relative to
    the folder, '/' between their parts. Nothing leaves the folder: a symlink
    that points out of it is not listed and not opened."""

    def __init__(self, base):
        self.base = Path(base)

    def _inside(self, rel):
        p = self.base / rel if rel else self.base
        try:
            if not p.resolve().is_relative_to(self.base.resolve()):
                raise FileNotFoundError('That is outside the folder.')
        except RuntimeError:
            raise FileNotFoundError('That is outside the folder.')
        return p

    def local(self, rel):
        """The file's own path on this machine (a device's file has none)."""
        return self._inside(rel)

    def list(self, rel=''):
        out = []
        for f in os.scandir(self.base / rel if rel else self.base):
            try:
                if not _own(f):
                    continue
                if f.is_dir(follow_symlinks=False):
                    out.append({'name': f.name, 'dir': True, 'size': 0, 'mtime': 0})
                elif f.is_file():
                    if f.is_symlink() and not Path(f.path).resolve().is_relative_to(self.base.resolve()):
                        continue                      # open() would refuse it: not listed, so not a film that won't load
                    st = f.stat()
                    out.append({'name': f.name, 'dir': False, 'size': st.st_size, 'mtime': int(st.st_mtime)})
            except (OSError, RuntimeError):
                continue
        return out

    def stat(self, rel):
        import stat as kinds
        p = self._inside(rel)
        st = p.stat()
        if not (kinds.S_ISREG(st.st_mode) or kinds.S_ISDIR(st.st_mode)):
            raise FileNotFoundError('That is not a file.')        # a device (Windows' CON.mkv, a pipe): never opened as a film
        return {'dir': kinds.S_ISDIR(st.st_mode), 'size': st.st_size, 'mtime': int(st.st_mtime)}

    def open(self, rel):
        return open(self._inside(rel), 'rb')

    def reopen(self, rel):
        return {'path': str(self._inside(rel))}


class Under:
    """A folder of a device (a share on a NAS) as a place films are read
    from: the device's door, with every path counted from that folder.
    `door` is the door, or a call that gives it: a film kept for a whole
    evening then reads through the device as it is NOW (a login changed
    under Devices), not as it was when the film was opened."""

    def __init__(self, door, folder=''):
        self._door, self.folder = door, str(folder or '').strip('/')

    @property
    def door(self):
        return self._door() if callable(self._door) else self._door

    def _at(self, rel):
        return '/'.join(p for p in (self.folder, str(rel or '').strip('/')) if p)

    def local(self, rel):
        return None

    def list(self, rel=''):
        return self.door.list(self._at(rel))

    def stat(self, rel):
        return self.door.stat(self._at(rel))

    def open(self, rel):
        return self.door.open(self._at(rel))

    def reopen(self, rel):
        return self.door.reopen(self._at(rel))


def walk(fs, folder, root, depth, out, opened=None, track=None):
    """Every video under `folder` of the place `fs` (a Local, an Under),
    MAX_DEPTH folders deep, hidden names skipped, symlinked folders not
    followed. `root` is the source's id. `opened` counts the folders of this
    whole walk. The top folder that cannot be listed raises (OSError, in
    words for a device); one further down is skipped. `track` (a walk the
    shelf shows a bar for): one [done, of] per level from the top, the
    sub-folders of the folder being walked at that level."""
    opened = [0] if opened is None else opened
    opened[0] += 1
    if opened[0] > MAX_FOLDERS:
        return
    try:
        items = fs.list(folder)
    except (OSError, ValueError):
        if depth == 0:
            raise
        return
    subs = [f['name'] for f in items if f['name'].lower().endswith(SUB_EXTS)]
    tracked = track is not None and depth < len(track)
    if tracked:
        track[depth] = [0, sum(1 for f in items if f['dir'] and not skipped(f['name'], True))]
    for f in sorted(items, key=lambda f: f['name'].lower()):
        if len(out) >= MAX_FILES:
            return
        name = f['name']
        if skipped(name, f['dir']):
            continue
        rel = f'{folder}/{name}' if folder else name
        try:
            rel.encode('utf-8')                       # a name the disk holds in another charset can't be an id: skipped, not a dead shelf
        except UnicodeEncodeError:
            continue
        if f['dir']:
            if depth < MAX_DEPTH:
                walk(fs, rel, root, depth + 1, out, opened, track)
            if tracked:
                track[depth][0] += 1
                track[depth + 1:] = [[0, 0] for _ in track[depth + 1:]]
            continue
        ext = Path(name).suffix.lower()
        if ext not in VIDEO_TYPES:
            continue
        stem = Path(name).stem
        out.append({
            'id': make_id(root, rel), 'source': root, 'name': name, 'title': shown_title(name, folder),
            'folder': folder, 'ep': episode_of(name, folder),
            'size': f['size'], 'mtime': f['mtime'], 'ext': ext,
            # True = a subtitle file beside it; None = not known yet (a track inside the file is found when it is opened)
            'subs': True if any(_sub_rank(stem, s) is not None for s in subs) else None,
        })


# ── subtitles ────────────────────────────────────────────────────────────────

_LANGS = frozenset("""en eng english es spa spanish fr fre fra french de ger deu german it ita italian
pt por portuguese ru rus russian ja jpn japanese ko kor korean zh chi zho chinese nl dut nld dutch sv swe swedish
no nor norwegian da dan danish fi fin finnish pl pol polish tr tur turkish ar ara arabic he heb hebrew hin hindi
cs cze ces czech el gre ell greek hu hun hungarian ro rum ron romanian th tha thai vi vie id ind uk ukr bg bul
hr hrv sr srp sk slo slk sl slv bulgarian croatian serbian slovak slovenian slovene vietnamese indonesian ukrainian
malay may msa estonian est latvian lav lithuanian lit icelandic ice isl persian farsi fas per bengali ben tamil tam
telugu tel catalan cat basque baq eus galician glg brazilian latin castilian cantonese mandarin filipino tagalog
fil tgl urdu urd malayalam mal kannada kan hindi bokmal nob albanian macedonian""".split())
_ENGLISH = ('en', 'eng', 'english')
_FLAGS = ('forced', 'sdh', 'hi', 'cc', 'default')
_REGION = re.compile(r'([a-z]{2,3})-[a-z0-9]{2,4}')


def _sub_rank(stem, name):
    """How well a subtitle file's name fits a video's stem, None when it is
    not this video's. `<stem>.srt`, or `<stem>.<tags>.srt` where every tag
    is a language (en, eng, pt-br) or a flag (forced, sdh): `Alien.srt` and
    `Alien.en.sdh.srt` are Alien's, `Alien.Resurrection.srt` is another
    film's. Lower is better: the full track before a forced one (foreign
    lines only), English or untagged before the rest, plainer names first."""
    low = name.lower()
    ext = next((e for e in SUB_EXTS if low.endswith(e)), None)
    if not ext or not low.startswith(stem.lower()):
        return None
    mid = low[len(stem):-len(ext)]
    if mid and not mid.startswith('.'):
        return None
    tags = [t for t in mid.split('.') if t]
    langs = []
    for t in tags:
        m = _REGION.fullmatch(t)
        lang = m.group(1) if m else t
        if lang in _LANGS:
            langs.append(lang)
        elif t not in _FLAGS:
            return None
    english = not langs or any(l in _ENGLISH for l in langs)
    return ('forced' in tags, not english, len(tags), low)


SUB_FOLDERS = ('subs', 'subtitles', 'sub')        # a release's own folder of subtitle files, beside the film
_WORD = re.compile(r'[a-z]+')


def _free_rank(name):
    """A subtitle file with a name of its own (`2_English.srt`, `English
    [SDH].srt`, `eng.srt`: what a release's Subs folder holds), None when it
    is no subtitle file. Lower is better: the full track before a forced one;
    a file that SAYS English, then one that names no language this knows,
    then another language; then the folder's own order. (No language known
    used to tie with English: `1_Bulgarian.srt` came before `2_English.srt`
    by its name alone.)"""
    low = name.lower()
    ext = next((e for e in SUB_EXTS if low.endswith(e)), None)
    if not ext:
        return None
    words = _WORD.findall(low[:-len(ext)])
    langs = [w for w in words if w in _LANGS and (len(w) > 2 or len(words) == 1)]     # `2_fr.srt` is French; the "it" in a title is not Italian
    tongue = 0 if any(l in _ENGLISH for l in langs) else (2 if langs else 1)
    return ('forced' in words, tongue, low)


_ASIDE = re.compile(r'(^|[^a-z])(sample|trailer|teaser|featurette|extras?)([^a-z]|$)')


def _aside(name):
    """A sample or a trailer shipped beside a film: not a second film."""
    return bool(_ASIDE.search(Path(name).stem.lower()))


def sub_beside(fs, rel):
    """The subtitle file for the video `rel` of the place `fs`: its own rel,
    or None. Beside the film with the film's name (_sub_rank) first. Else in
    a subtitles folder beside it (Subs, Subtitles: how a release ships them):
    `Subs/<the film's name>/...` (a season's folder), a file there with the
    film's name, or, when the film is the only video in its folder, the best
    file there by its own name (`2_English.srt`). A folder of several films
    with one Subs folder says nothing about whose a loose file is."""
    folder, _, name = str(rel).rpartition('/')
    stem = Path(name).stem
    at = (lambda n: f'{folder}/{n}' if folder else n)
    try:
        here = fs.list(folder)
    except (OSError, ValueError):
        return None
    found = [(rank, f['name']) for f in here if not f['dir'] for rank in [_sub_rank(stem, f['name'])] if rank is not None]
    if found:
        return at(min(found)[1])
    # the only FILM in its folder: a sample or a trailer beside it is not another one
    alone = sum(1 for f in here if not f['dir'] and Path(f['name']).suffix.lower() in VIDEO_TYPES
                and (f['name'] == name or not _aside(f['name']))) == 1
    for sub in sorted(f['name'] for f in here if f['dir'] and f['name'].lower() in SUB_FOLDERS):
        try:
            inside = fs.list(at(sub))
        except (OSError, ValueError):
            continue
        own = next((f['name'] for f in inside if f['dir'] and f['name'].lower() == stem.lower()), None)
        if own:
            try:
                best = [(r, f['name']) for f in fs.list(at(f'{sub}/{own}')) if not f['dir'] for r in [_free_rank(f['name'])] if r is not None]
            except (OSError, ValueError):
                best = []
            if best:
                return at(f'{sub}/{own}/{min(best)[1]}')
        named = [(r, f['name']) for f in inside if not f['dir'] for r in [_sub_rank(stem, f['name'])] if r is not None]
        if named:
            return at(f'{sub}/{min(named)[1]}')
        if alone:
            loose = [(r, f['name']) for f in inside if not f['dir'] for r in [_free_rank(f['name'])] if r is not None]
            if loose:
                return at(f'{sub}/{min(loose)[1]}')
    return None

def sub_path(video):
    """The subtitle file beside a video on this machine, or None."""
    video = Path(video)
    rel = sub_beside(Local(video.parent), video.name)
    return video.parent / rel if rel else None


def read_text(path):
    return decode(Path(path).read_bytes())


def read_sub(fs, rel):
    """The text of the subtitle file `rel` of the place `fs`."""
    with fs.open(rel) as f:
        return decode(f.read(MAX_SUB_BYTES))


def decode(data):
    """UTF-16 by its BOM (what "Unicode" means in Notepad and Subtitle Edit;
    cp1252 would read it without complaint, as nothing), else utf-8 (BOM
    allowed), then cp1252, then latin-1: most .srt files in the wild are one
    of these."""
    data = bytes(data)[:MAX_SUB_BYTES]
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', errors='replace')
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


_T = r'(?:\d+:)?\d\d:\d\d[,.]\d{1,3}'
_ARROW = re.compile(rf'({_T})\s*-->\s*({_T})')
_TIME = re.compile(r'(?:(\d+):)?(\d\d):(\d\d)[,.](\d{1,3})')
_TAGS = re.compile(r'<[^>]{1,120}>|\{\\[^}]{0,600}\}')      # an ASS override block runs long: {\fad(..)\pos(..)\c&H..&...}


def _secs(t):
    m = _TIME.fullmatch(t.strip())
    if not m:
        return None
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, '0')) / 1000.0


def parse_subs(text):
    """SRT or WebVTT text -> [{'start', 'end', 'text'}] in time order, tags
    and ASS overrides stripped, a cue's lines joined with a space. A cue
    starts at every timing line and ends at a blank one, so a file with no
    blank line between two cues is still two cues."""
    cues, cur = [], None

    def close(c):
        if not c:
            return
        body = re.sub(r'\s+', ' ', _TAGS.sub('', ' '.join(c['lines']))).strip()
        if c['start'] is not None and c['end'] is not None and body:
            cues.append({'start': c['start'], 'end': max(c['end'], c['start']), 'text': body})

    for line in str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        if len(cues) >= MAX_CUES:
            break
        line = line[:MAX_LINE]
        # asked only of a line with an arrow in it, and a short one: on a megabyte of digits with no
        # line break the pattern tried every digit as the start of a time (minutes of processor for one file)
        m = _ARROW.search(line[:200]) if '-->' in line else None
        if m:
            if cur and cur['lines'] and cur['lines'][-1].isdigit():
                cur['lines'].pop()                    # no blank line before it: that number was this cue's counter
            close(cur)
            cur = {'start': _secs(m.group(1)), 'end': _secs(m.group(2)), 'lines': []}
        elif cur is not None:
            if line.strip():
                cur['lines'].append(line.strip())
            else:
                close(cur)
                cur = None
    close(cur)
    cues.sort(key=lambda c: c['start'])
    return cues


_ASS_TIME = re.compile(r'(\d+):(\d\d):(\d\d)[.,](\d{1,3})')


def parse_ass(text):
    """ASS / SSA text (what Aegisub and most fan subtitles are) -> the same
    cues. The Dialogue lines of [Events], by the section's own Format line
    (Start, End, Text); override tags and drawing commands stripped, \\N a
    space."""
    cues, cols = [], None
    for line in str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        if len(cues) >= MAX_CUES:
            break
        line = line[:MAX_LINE * 2]
        head, _, rest = line.partition(':')
        kind = head.strip().lower()
        if kind == 'format':
            names = [c.strip().lower() for c in rest.split(',')]
            if 'text' in names and 'start' in names:
                cols = names
        elif kind == 'dialogue' and cols:
            parts = rest.split(',', len(cols) - 1)
            if len(parts) < len(cols):
                continue
            row = dict(zip(cols, parts))

            def secs(stamp):
                m = _ASS_TIME.search((stamp or '')[:40])
                return None if not m else (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                                           + int(m.group(4).ljust(3, '0')[:3]) / 1000.0)
            a, b = secs(row.get('start')), secs(row.get('end'))
            body = row.get('text', '')
            if '\\p1' in body or '\\p2' in body:
                continue                              # a drawing, not words
            body = re.sub(r'\s+', ' ', _TAGS.sub('', body.replace('\\N', ' ').replace('\\n', ' ').replace('\\h', ' '))).strip()
            if a is not None and b is not None and body:
                cues.append({'start': a, 'end': max(a, b), 'text': body})
    cues.sort(key=lambda c: c['start'])
    return cues


def parse_any(name, text):
    """The cues of a subtitle file by what it IS: ASS/SSA by its name or its
    [Events] section, else SRT / WebVTT (and those are tried for a file that
    was misnamed)."""
    looks_ass = str(name or '').lower().endswith(('.ass', '.ssa')) or '[events]' in str(text or '')[:20000].lower()
    return (parse_ass(text) or parse_subs(text)) if looks_ass else (parse_subs(text) or parse_ass(text))


def _stamp(sec):
    ms = int(round(sec * 1000))
    h, r = divmod(ms, 3600000)
    m, r = divmod(r, 60000)
    s, ms = divmod(r, 1000)
    return f'{h:02d}:{m:02d}:{s:02d}.{ms:03d}'


def to_vtt(cues):
    out = ['WEBVTT', '']
    for c in cues:
        out.append(f"{_stamp(c['start'])} --> {_stamp(c['end'])}")
        out.append(c['text'].replace('-->', '\u2192').replace('&', '&amp;').replace('<', '&lt;'))
        out.append('')
    return '\n'.join(out)
