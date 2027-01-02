# shelf.py - the shelf in words, for her (tools/library_tools.py): what there
# is, what a word or two finds, and the ONE film a title means.
#
# The board shows a person the shelf; this says the same shelf to her. A file
# of a TV source that says where it sits in a show is an episode of that show
# (one line per show, as on the board: movie-night.js isEp/showKey), anything
# else is a film of its own. She names a film by its title, never by an id or
# a path: what comes back from here is titles, and `pick` takes one back.
#
# A library can hold thousands: every answer is CAPPED (LIST_MAX, FIND_MAX,
# PICK_MAX lines) and says how many there were, so a list never fills her
# context. Nothing here reads a file: it goes by sources.scan().
import re

import sources

LIST_MAX = 30               # lines of "what is on the shelf"
FIND_MAX = 25               # lines of a search
PICK_MAX = 8                # titles offered back when a title means several
QUERY_MAX = 120             # chars of a title that are looked at

_EP = (re.compile(r'\bs(\d{1,2})\s*e(\d{1,3})\b'), re.compile(r'\bseason\s+(\d{1,2})\s+episode\s+(\d{1,3})\b'),
       re.compile(r'\b(\d{1,2})x(\d{1,3})\b'))
_YEAR = re.compile(r'\s(19|20)\d\d$')
INSIDE = 4                  # _rank: the words are only inside other words. Given when nothing names it better


def _norm(text):
    return ' '.join(re.sub(r'[\W_]+', ' ', str(text or '').lower()).split())


def _asked(title):
    """(words, (season, episode) or None) of a title as she said it."""
    q, ep = _norm(str(title or '')[:QUERY_MAX]), None
    for rx in _EP:
        m = rx.search(q)
        if m:
            ep, q = (int(m.group(1)), int(m.group(2))), q[:m.start()] + ' ' + q[m.end():]
            break
    return q.split(), ep


def _ep_order(f):
    ep = f['ep']
    return (ep['season'] == 0, ep['season'], ep['episode'] is None, ep['episode'] or 0, f['name'].lower())


def _shelf(kind=''):
    """(films, shows): films = entries that stand alone, shows = {key: {name,
    eps}} with each show's episodes in the order they are watched."""
    srcs = {s['id']: s for s in sources.listed()}
    films, shows = [], {}
    for f in sources.scan():
        src = srcs.get(f['source']) or {}
        if kind and src.get('category') != kind:
            continue
        ep = f.get('ep')
        if not ep or src.get('category') != 'tv':
            films.append(f)
            continue
        name = ep.get('show') or src.get('label') or 'Show'
        key = 'n:' + re.sub(r'[^a-z0-9]+', '', ep['show'].lower()) if ep.get('show') else 's:' + f['source']
        shows.setdefault(key, {'name': name, 'eps': []})['eps'].append(f)
    for s in shows.values():
        s['eps'].sort(key=_ep_order)
    return films, shows


def _n(n, word):
    return f'{n:,} {word}' + ('' if n == 1 else 's')


def _mark(f):
    ep = f['ep']
    return '' if ep['episode'] is None else f"S{ep['season']:02d}E{ep['episode']:02d}"


def _show_line(s):
    seasons = len({e['ep']['season'] for e in s['eps'] if e['ep']['season']})
    return f"{s['name']} (TV show: {_n(seasons, 'season') + ', ' if seasons > 1 else ''}{_n(len(s['eps']), 'episode')})"


def _ep_line(s, f):
    mark, title = _mark(f), f['ep'].get('title') or ''
    return ' '.join(x for x in (s['name'], mark) if x) + (f': {title}' if title and title != mark else '')


def _rank(words, title, more=''):
    """How well the words name this title: 0 = it is the title (with or
    without its year), 1 = whole words of the title, 2 = whole words of the
    title and the file's own name, 3 = how words of them begin ("trum"),
    4 = somewhere inside words ("her" in "There"), None = not at all."""
    t = _norm(title)
    q, tw = ' '.join(words), t.split()
    if q == t or q == _YEAR.sub('', t):
        return 0
    if all(w in tw for w in words):
        return 1
    hay = f'{t} {_norm(more)}'
    hw = hay.split()
    if all(w in hw for w in words):
        return 2
    if all(any(h.startswith(w) for h in hw) for w in words):
        return 3
    return INSIDE if all(w in hay for w in words) else None


def _found(title, kind=''):
    """Everything the words find, best first: [(rank, line, what)], what =
    ('film', entry), ('show', show) or ('ep', entry, show). The same film
    in two folders is one line."""
    words, ep = _asked(title)
    if not words and not ep:
        return []
    films, shows = _shelf(kind)
    out, seen = [], set()
    for f in films:
        if ep:                                          # an episode in a folder not marked TV stands alone: its number still finds it
            fe = f.get('ep') or {}
            if (fe.get('season'), fe.get('episode')) != ep:
                continue
        r = _rank(words, f['title'], f"{f['name']} {f.get('folder') or ''}") if words else 0
        if r is not None and _norm(f['title']) not in seen:
            seen.add(_norm(f['title']))
            out.append((r, f['title'], ('film', f)))
    for s in shows.values():
        named = _rank(words, s['name']) if words else 0
        if named is not None and not ep:
            out.append((named, _show_line(s), ('show', s)))
            continue
        for f in s['eps']:
            if ep and (f['ep']['season'], f['ep']['episode']) != ep:
                continue
            r = named if named is not None else _rank(words, f"{s['name']} {f['ep'].get('title') or ''}", f['name'])
            if r is not None:
                out.append((r, _ep_line(s, f), ('ep', f, s)))
    out.sort(key=lambda x: (x[0], x[1].lower()))
    if out and out[0][0] < INSIDE:
        out = [g for g in out if g[0] < INSIDE]        # "her" is Her, not every There and Brotherhood
    return out


def overview(kind=''):
    """What is on the shelf, in words: how much of each kind, then the titles
    (all of them when they are few, the newest when they are many)."""
    films, shows = _shelf(kind)
    label = dict(sources.CATEGORIES)
    if not films and not shows:
        if kind:
            return f'Nothing on the shelf is marked {label.get(kind, kind)}.'
        return ('The shelf is empty: your person adds a folder of films from Movie Night '
                '(+ Folder, or + NAS for a network share).')
    cat_of = {s['id']: s['category'] for s in sources.listed()}
    counts, once = [], {}
    for f in films:                                     # the same film in two folders is one title, in the counts too
        once.setdefault(_norm(f['title']), f)
    films = list(once.values())
    for cid, name in sources.CATEGORIES:
        n = sum(1 for f in films if cat_of.get(f['source']) == cid)
        if cid == 'tv' and shows:
            eps = sum(len(s['eps']) for s in shows.values())
            counts.append(f"{name} {_n(len(shows), 'show')} ({_n(eps, 'episode')})" + (f' and {_n(n, "other video")}' if n else ''))
        elif n:
            counts.append(f'{name} {n:,}')
    rows = [(f['mtime'], f['title']) for f in films]
    rows += [(max(e['mtime'] for e in s['eps']), _show_line(s)) for s in shows.values()]
    total = len(rows)
    if total > LIST_MAX:
        rows = sorted(rows, key=lambda r: -r[0])[:LIST_MAX]
        note = (f'The {LIST_MAX} newest of {total:,} titles. To find another: action "search" with a word or two of its title.')
    else:
        rows.sort(key=lambda r: r[1].lower())
        note = 'To put one on: action "play" with its title.'
    return 'On the shelf: ' + ' · '.join(counts) + '.\n' + '\n'.join(f'- {line}' for _m, line in rows) + '\n' + note


def find(title, kind=''):
    got = _found(title, kind)
    if not got:
        return (f'Nothing on the shelf matches "{str(title)[:QUERY_MAX]}". Try one word of the title, '
                'or action "list" to see what there is.')
    lines = '\n'.join(f'- {line}' for _r, line, _w in got[:FIND_MAX])
    more = f'\n{FIND_MAX} of {len(got):,} shown: add a word to narrow it.' if len(got) > FIND_MAX else ''
    return (f'Found {len(got):,}:\n{lines}{more}\nTo put one on: action "play" with its title '
            '(an episode: the show and S01E03).')


def pick(title, watching=None):
    """The one film a title means: (entry, what it is called) or (None, words
    for her saying why not). A show with no episode named goes on where its
    person is in it (`watching`: the session's {id, done}), else at its first."""
    got = _found(title)
    if not got:
        return None, find(title)
    best = [g for g in got if g[0] == got[0][0]]
    kinds = {g[2][0] for g in best}
    if len(best) == 1 or (kinds == {'film'} and len({_norm(g[1]) for g in best}) == 1):
        what = best[0][2]
        if what[0] == 'film':
            return what[1], what[1]['title']
        if what[0] == 'ep':
            return what[1], _ep_line(what[2], what[1])
        eps = what[1]['eps']
        at = next((i for i, e in enumerate(eps) if watching and e['id'] == watching.get('id')), None)
        if at is not None and watching.get('done'):
            at = at + 1 if at + 1 < len(eps) else None      # its last episode was watched: from the top again
        f = eps[at or 0]
        return f, _ep_line(what[1], f)
    lines = '\n'.join(f'- {line}' for _r, line, _w in best[:PICK_MAX])
    more = f'\n(and {len(best) - PICK_MAX:,} more)' if len(best) > PICK_MAX else ''
    return None, f'"{str(title)[:QUERY_MAX]}" could be several:\n{lines}{more}\nSay its title as it is written here.'
