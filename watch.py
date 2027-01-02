# watch.py — the film as the SERVER knows it, and her part in it.
#
# The board plays the film and tells this module where it is (beat(): every
# few seconds while a film is on the stage). Everything she gets is made
# here, from the file itself:
#
#   her own turns    Her clock is the room's own timer (core/cadence.py: the
#                    min and max gap in the sidebar's Cadence). This module
#                    HOLDS it while no film is going by (paused, the shelf,
#                    the person talking, a stall) and lets it run while one
#                    is. When it runs out core ASKS showing(): one sheet of
#                    frames spread over the stretch since her last line,
#                    with the dialogue of that stretch, made at that moment
#                    (core/perception.py source). A closed tab is silence:
#                    the room's clock is gone with it.
#   a typed turn     ghost(): the film, where it is, and the lines since her
#                    last line ride the ghost rail of every turn a person
#                    sends on the session.
#   a spoken turn    look(): the same sheet, for the board to send with the
#                    person's words.
#
# What became of a showing is TOLD by core (the showing's `done`): only a turn
# that ran has read the film up to there. There is no clock in this module.
# Nothing is kept on disk here: a restart forgets what she had read, and she
# picks up from the last minute and a half.
import base64
import logging
import threading
import time

import ears
import eyes
import movie_files as films
import sources

logger = logging.getLogger(__name__)

GAME = 'movie-night'
PLUGIN = 'game-movie-night'
HEAD = 'Movie Night: watching "'    # how a cue of ours is known (the ghost says nothing on those turns)
WINDOW_S = 90               # the dialogue she gets when there is no "since her last line" (the first turn, a jump back)
SPAN_S = 900                # the furthest back one showing reaches
JUMP_BACK_S = 5             # a move back by more than this is the person's, not a player's stutter
TEXT_CAP = 3800             # core/perception.py MAX_TEXT is 4000
GHOST_CAP = 1600            # the lines a typed turn carries
BEAT_STALE_S = 20           # a film whose board has not been heard from for this long is not "playing"
STALL_S = 4                 # a film whose place stands still for a beat this long is not going by
HOLDER = 'movie-night'      # our name on the hold of her clock (core/cadence.py: a lease per holder)
CREDIT_TRIES = 2            # the credits' line is asked for this many times when her turn on it fails
SUBS_RETRY_S = 90           # subtitles that could not be read (a NAS in a bad moment) are tried again after this long
IDLE_S = 12 * 3600          # a session not heard from for this long is forgotten
MAX_SHEET_BYTES = 1_000_000 # core/perception.py drops a frame over 1.5M base64 chars, without a word
STILL_QUALITY = 88          # the one whole frame of a paused film (look): eyes.sheet steps it down when the file would be too big

_lock = threading.Lock()
_watch = {}                 # (person, chat) -> what is on that session's screen
_cues = {}                  # film key -> {'cues': [...] | None, 'state': 'given'|'inside'|'file'|'reading'|'unread'|'pictures'|'none', 'by': whose finding}


def _now():
    return time.time()


def _key(chat):
    try:
        from core import acting
        return acting.key(chat, 'the film on a session (movie night)')
    except Exception:
        return (None, chat)


def _cfg():
    try:
        import gameroom_core as gc
        return gc.game_settings(GAME) or {}
    except Exception:
        return {}


# ── the subtitles of a film ──────────────────────────────────────────────────

def cues_of(film, info=None):
    """(cues | None, state) for a film, from what is WRITTEN for it. In order:
    'given' = a subtitle file a person gave for this one film (their choice
    wins); 'inside' = a text track in the file, read once on a thread of its
    own and kept for next time ('reading' until it is in; a file beside the
    film stands in meanwhile); 'file' = a subtitle file beside it; 'pictures'
    = only picture subtitles (a Blu-ray's own), which she cannot read; 'none'.
    The last two are where her ears come in: said_of(). 'unread' = what is
    written could not be READ just now (a NAS in a bad moment): tried again
    in a while, and NOT a film for her ears meanwhile (it has subtitles; a
    passing read error used to start two hours of speech-to-text).

    One finder owns an entry (`by`): a track read that ends after the person
    gave their own file, or took one back (forget_cues), keeps nothing."""
    key = film['key']
    by = object()
    with _lock:
        hit = _cues.get(key)
        if hit and not (hit.get('again') and _now() >= hit['again']):
            return hit['cues'], hit['state']
        # ours to find: a second caller waits on this, it does not start again
        waiting = 'unread' if hit and hit['state'] == 'unread' else 'reading'
        _cues[key] = {'cues': None, 'state': waiting, 'by': by}
    src = film['src']

    def later(what, e):
        """It could not be READ (a NAS in a bad moment, a disk error): that is not "this film has none".
        She goes without for now and it is tried again, not kept as 'none' until Sapphire restarts."""
        logger.info(f"[MOVIE] {what} of {film['name']} could not be read (tried again in a while): {e}")
        return _keep(key, None, 'unread', by, again=_now() + SUBS_RETRY_S)

    def read(index, beside):
        try:
            got = eyes.embedded_cues(src, index)
            if got:
                eyes.keep_cues(key, got)
                _keep(key, got, 'inside', by)
            elif not beside:
                _keep(key, None, 'none', by)
            logger.info(f"[MOVIE] {film['name']}: {len(got)} subtitle lines read from inside the file")
        except Exception as e:
            if not beside:
                later('the subtitles inside', e)
            else:                                       # the file beside it stands in, and the track is tried again
                _keep(key, beside, 'file', by, again=_now() + SUBS_RETRY_S * 4)

    try:
        given = eyes.given_kept(key)
        if given:
            return _keep(key, given['cues'], 'given', by)
        kept = eyes.cached_cues(key)
        if kept:
            return _keep(key, kept, 'inside', by)
        try:
            sp = films.sub_beside(film['fs'], film['rel'])
            beside = films.parse_any(sp, films.read_sub(film['fs'], sp)) if sp else []   # a link out of the source is refused by the place itself
        except Exception as e:
            return later('the subtitle file', e)
        try:
            info = info or eyes.probe(src)
        except Exception as e:
            return _keep(key, beside, 'file', by) if beside else later('the tracks', e)
        index = eyes.pick_sub(info)
        if index is None:
            return (_keep(key, beside, 'file', by) if beside
                    else _keep(key, None, 'pictures' if info.get('subs') else 'none', by))
        out = _keep(key, beside, 'file', by) if beside else _keep(key, None, waiting, by)
        threading.Thread(target=read, args=(index, beside), daemon=True, name='movie-subs').start()
        return out
    except Exception as e:                              # anything else: never an entry left 'reading' for good
        return later('the subtitles', e)


def forget_cues(key):
    """A person gave or took back a subtitle file for this film: find its words again."""
    with _lock:
        _cues.pop(key, None)


def forget_source(sid):
    """A source was taken off the shelf: nothing of its films is held here either."""
    with _lock:
        for key in [k for k in _cues if eyes.source_of(k) == sid]:
            _cues.pop(key, None)
    ears.forget_source(sid)


def _private(chat):
    """The session's own settings, read as core's voice lanes read them: a chat
    whose settings cannot be read is treated as private."""
    try:
        from core.api_fastapi import get_system
        return get_system().llm_chat.session_manager.get_settings_for(chat) or {'private_chat': True}
    except Exception:
        return {'private_chat': True}


def _label(chat):
    """How a session is named in a log line: a private one is not named."""
    return 'a private session' if _private(chat).get('private_chat') else f"'{chat}'"


_may = {}                   # chat key -> (asked at, '' or why she cannot listen for this session)


def cannot_listen(chat):
    """'' when a film on this session may be HEARD (ears.py), else why not. Asked on every beat: kept 10 s."""
    k = _key(chat)
    hit = _may.get(k)
    if hit and _now() - hit[0] < 10:
        return hit[1]
    why = ears.can_listen(_private(chat), _cfg())
    if len(_may) > 64:
        _may.clear()
    _may[k] = (_now(), why)
    return why


def _gate(chat):
    """For ears.py: asked the moment before a stretch of the film's sound is
    handed to the engine, with nothing remembered (a session made private a
    minute ago, an engine switched to a cloud one)."""
    return lambda: ears.can_listen(_private(chat), _cfg())


def said_of(chat, film, info=None):
    """(cues | None, state) for a film ON A SESSION: what is written for it
    (cues_of), and when nothing she can read is, what her ears have made out
    of its sound so far ('heard'), if this session may listen."""
    cues, state = cues_of(film, info)
    if state in ('none', 'pictures') and chat and not cannot_listen(chat):
        return ears.heard(film['key']), 'heard'
    return cues, state

def _keep(key, cues, state, by=None, again=None):
    """`by`: the finder this answer comes from. Kept only while the entry is
    still that finder's: the person's own file is never written over by a read
    that began before they gave it."""
    with _lock:
        now = _cues.get(key)
        if by is not None and (now is None or now.get('by') is not by):
            return (now['cues'], now['state']) if now else (cues, state)
        if len(_cues) > 40:
            for old in [k for k, v in _cues.items() if v['state'] != 'reading' and k != key][:20]:
                _cues.pop(old, None)
        _cues[key] = {'cues': cues, 'state': state, 'by': by}
        if again:
            _cues[key]['again'] = again
    return cues, state


_BLIND = {
    'heard': 'No subtitles for this one: you are following it by ear (speech-to-text on its sound). Nothing made out in this stretch.',
    'reading': 'The subtitles inside the file are still being read: no dialogue yet.',
    'unread': "This film's subtitles could not be read just now: no dialogue for this stretch, go by the picture.",
    'pictures': "This film's subtitles are pictures, not words, so there is no dialogue to read: go by the picture.",
    'none': 'No subtitles for this one: you are watching blind, go by the picture.',
}


def _span(sec):
    return f'{max(1, round(sec))} seconds' if sec < 120 else f'{round(sec / 60)} minutes'


_BY_EAR = 'You are following this film by ear (speech-to-text on its sound: it has no subtitles you can read)'


def _ear_words(ear):
    """By ear, and this stretch is not (all) heard: what is true of it. '' = it is heard."""
    if not ear:
        return ''
    if ear == 'behind':
        return 'this stretch is still being listened to: no words for it yet'
    return f'its sound could not be heard just now ({ear}): go by the picture'


def _ear_of(film, state, t, mark, floor):
    """For a film followed by ear: is the stretch she is about to be told of heard? (ears.unheard)"""
    if state != 'heard':
        return ''
    try:
        return ears.unheard(film['key'], _from(t, mark, floor), t)
    except Exception:
        return ''


def dialogue(cues, state, t, mark, floor, room, ear=''):
    """The lines for film time `t`: everything since her last line when she
    has read up to somewhere behind it, else the last WINDOW_S seconds. A
    time stamp once a minute. Too much for `room` chars: the oldest lines go,
    and it says so. `ear` (a film followed by ear): what ears.unheard says of
    this stretch. She is told which it is: nothing was said, it is not heard
    yet, or it could not be heard. ("Nothing made out" for all three read to
    her as having no captions at all, when she had been shown every line at
    her last turn.)"""
    lo = _from(t, mark, floor)
    whole = 0 <= mark <= t and lo == mark
    if not cues:
        if state == 'heard' and ear:
            return f'{_BY_EAR}, and {_ear_words(ear)}.'
        return _BLIND.get(state, _BLIND['none'])
    lines = [c for c in cues if c['start'] <= t and (c['start'] > lo if whole else c['end'] >= lo)]
    if not lines:
        none = 'No dialogue since your last line.' if whole else f'No dialogue in the last {_span(t - lo)}.'
        if state != 'heard':
            return none
        return f'{_BY_EAR}, and {_ear_words(ear)}.' if ear else f'{none} ({_BY_EAR}.)'
    size = sum(len(c['text']) + 1 for c in lines) + int((t - lines[0]['start']) / 60 + 2) * 10
    cut = False
    while len(lines) > 1 and size > room:
        size -= len(lines[0]['text']) + 1
        lines = lines[1:]
        cut = True
    out, stamp = [], float('-inf')
    for c in lines:
        if c['start'] - stamp >= 60:
            out.append(f"[{eyes.clock(c['start'])}]")
            stamp = c['start']
        out.append(c['text'])
    head = ('The dialogue since your last line:' if whole and not cut
            else f"The last {_span(t - lines[0]['start'])} of dialogue:")
    if state == 'heard':
        head = head[:-1] + ' (heard by ear, not read: names and odd words may be off, and who says what is not marked):'
    tail = f'\n(The newest seconds: {_ear_words(ear)}.)' if state == 'heard' and ear else ''
    return ('(More was said than fits here: the earliest lines are left out.)\n' if cut else '') + head + '\n' + '\n'.join(out) + tail


def _from(t, mark, floor):
    """Where a showing at film time `t` starts: her last line when she has read
    up to a point behind us (SPAN_S at most), else WINDOW_S back; and never
    behind a landing (`floor`), whatever she has read. A floor ahead of the
    film (a jump ahead that was taken back) is no floor."""
    floor = floor if floor <= t else -1.0
    return max(0.0, max(mark, floor, t - SPAN_S) if 0 <= mark <= t else max(t - WINDOW_S, floor))


# ── what is on a session's screen ────────────────────────────────────────────

def _state_word(w, now=None):
    if w.get('ended'):
        return 'the credits are rolling'
    if w.get('paused'):
        return 'paused'
    if now is not None and now - (w.get('wall') or 0) > BEAT_STALE_S:
        return 'not playing right now'
    return 'playing'


def _head(w, now=None):
    t, d = w.get('t') or 0, w.get('dur') or 0
    head = f'{HEAD}{w["film"]["title"]}" · {eyes.clock(t)}{" of " + eyes.clock(d) if d else ""} · {_state_word(w, now)}'
    jump = w.get('jump')
    hers = w.get('jump_by') == 'her'                    # she moved the film herself (control): not "your person"
    who = 'You' if hers else 'Your person'
    if jump and jump[1] < 5 < jump[0]:
        head += f'\n({who} started the film again from the beginning; it was at {eyes.clock(jump[0])}.)'
    elif jump and abs(jump[1] - jump[0]) < 15:
        head += (f'\n({who} moved around in the film and {"are" if hers else "is"} back near where it was. '
                 f'What you are shown now is the film from {eyes.clock(jump[1])} on.)')
    elif jump:
        way = 'ahead' if jump[1] > jump[0] else 'back'
        head += (f'\n({who} skipped {way}, from {eyes.clock(jump[0])} to {eyes.clock(jump[1])}. '
                 f'What you are shown now is the film from {eyes.clock(jump[1])} on.)')
    return head


def _sheet_times(w, n):
    """`n` moments spread over the stretch since her last line, the last one now."""
    t = max(0.0, float(w.get('t') or 0))
    lo = _from(t, w.get('mark', -1.0), w.get('floor', -1.0))
    n = max(1, min(int(n), int((t - lo) / 2) or 1))     # a short stretch gets fewer cells, not six of one second
    return [lo + (t - lo) * (i + 1) / n for i in range(n)]


def _frames(w, n, cell_w=None):
    """([the sheet], the film times of its cells): `n` frames of the stretch since her last line, each
    `cell_w` px wide. Both are the room's (Cadence: "frames/turn", "frame size"); 0 frames = no picture."""
    try:
        n = int(n or 0)
        cell_w = max(160, min(int(cell_w or eyes.CELL_W), 1280))
    except (TypeError, ValueError):
        n, cell_w = 0, eyes.CELL_W
    if n <= 0:
        return [], []
    jpg, got = eyes.sheet_safely(w['film']['src'], _sheet_times(w, n), cell_w=cell_w)
    if not jpg or len(jpg) > MAX_SHEET_BYTES:
        return [], []
    return [{'data': base64.b64encode(jpg).decode('ascii'), 'media_type': 'image/jpeg'}], got


def _scene(w, got, chat=None):
    """The words she is shown with a sheet whose cells are at film times `got`."""
    head = _head(w)
    pic = ''
    if got:
        pic = (f'\n[The picture: {len(got)} frame{"s" if len(got) != 1 else ""} of the film, in order left to right '
               f'then down, from {eyes.clock(got[0])} to {eyes.clock(got[-1])}; each has its film time on it.]')
    cues, state = said_of(chat, w['film'])
    tail = ''
    if w.get('ended') and w.get('beside'):
        try:                                            # beside her own chat: the film's record can be folded by her
            from core import activity
            tail = '\n(' + activity.end_ask(PLUGIN) + ')'
        except Exception:
            tail = ''
    said = dialogue(cues, state, w.get('t') or 0, w.get('mark', -1.0), w.get('floor', -1.0),
                    TEXT_CAP - len(head) - len(pic) - len(tail) - 120,
                    ear=_ear_of(w['film'], state, w.get('t') or 0, w.get('mark', -1.0), w.get('floor', -1.0)))
    return (head + pic + '\n' + said)[:TEXT_CAP - len(tail)] + tail


# ── her hand on the player ───────────────────────────────────────────────────
# The player is the board (a browser tab): the server only hears where the film
# is. So what she asks (tools/movie_tools.py) is put down for the board, said
# to it at once over the app's event bus, and handed to it again on its next
# beat in case that word was missed. The board does it and says so on a beat
# (`did`). A thing asked is one the board has never done twice: each has a
# number, and the board keeps the highest it did.

DO_KEEP_S = 15              # a thing asked and not done by then is no longer asked
DO_WAIT_S = 4.0             # how long she waits to hear that the player did it
HER_SEEK_S = 20             # a jump this soon after she asked for one is hers, not her person's
ACTIONS = ('status', 'play', 'pause', 'seek', 'volume')


def _did(w, did, now):
    """Under _lock. The board says it did everything up to number `did`."""
    try:
        did = int(did or 0)
    except (TypeError, ValueError):
        did = 0
    keep = []
    for c in w.get('do') or []:
        if did and c['n'] <= did:
            c['done'] = True
        if now - c['at'] < DO_KEEP_S:
            keep.append(c)
    if 'do' in w:
        w['do'] = keep


def _place(to, t, dur):
    """Where `to` is in the film, in seconds, or None: '+30' and '-90' from
    where it is, '1:02:30' or '12:52' on the film's own clock, '754' seconds."""
    text = str(to if to is not None else '').strip().lower().replace(' ', '')
    if not text:
        return None
    rel = text[0] in '+-'
    body = text[1:] if rel else text
    try:
        if ':' in body:
            secs = 0.0
            parts = body.split(':')
            if not 2 <= len(parts) <= 3:
                return None
            for part in parts:
                secs = secs * 60 + float(part)
        else:
            secs = float(body[:-1] if body.endswith('s') else body)
    except ValueError:
        return None
    if secs != secs or secs < 0 or secs > 86400:
        return None
    there = t + (secs if text[0] == '+' else -secs) if rel else secs
    top = max(0.0, dur - 5) if dur else there
    return max(0.0, min(there, top))


_hands = {}                 # session key -> a player on THIS machine (cast.py: the film on a board's glass)


def hand(chat, fn, was=None):
    """A player that is not a browser page registers how it is told at once
    (`fn(cmd)`); None unregisters, with `was` only when that one is still it."""
    k = _key(chat)
    with _lock:
        if fn is None:
            if was is None or _hands.get(k) == was:
                _hands.pop(k, None)
        else:
            _hands[k] = fn


def take(chat, board):
    """The film of this session is `board`'s from now (the film was put on a
    board's glass, or taken back off it): its beats are the ones listened to,
    at once, and where IT says the film is is no skip of the person's. None =
    nobody's: the next board to beat has it."""
    with _lock:
        w = _watch.get(_key(chat))
        if w:
            w['board'], w['wall'] = board, None


# ── she puts a film on (tools/library_tools.py) ──────────────────────────────
# The film plays on a board, and the board is a page: she can only ASK for one.
# The ask goes out as a bus word (a board that is open takes it at once) and is
# kept for a while, for the board that is only now opening beside the chat: it
# is handed to that board on its beats until one says it has the film.
OPEN_TTL_S = 300.0          # how long a film she asked for waits for a board (the card in her reply opens one)
OPEN_WAIT_S = 4.0           # how long she waits to hear that a board has it
_asked = {}                 # session key -> {'action': 'open', 'id', 'n', 'at'}


def _asked_of(k, now, vid=''):
    """Under _lock. The film she asked this session's board for and no board has yet, or None."""
    a = _asked.get(k)
    if a and (now - a['at'] > OPEN_TTL_S or a['id'] == vid):
        _asked.pop(k, None)                             # too old to mean it still, or a board has it now
        return None
    return {key: a[key] for key in ('action', 'id', 'n')} if a else None


def _tell_page(chat, cmd):
    try:
        from core.event_bus import publish
        publish('movie_night_do', {'chat': chat, 'board': None, 'do': [cmd]}, ephemeral=True)
    except Exception as e:
        logger.info(f"[MOVIE] {_label(chat)}: the board was not told at once ({e}); its next beat will tell it")


def ask_page(chat, vid):
    """The page of this chat is asked to show this film: to play it, or (a film that is on a board's
    glass) to be its remote. Kept for a page that is only now opening."""
    now, k = _now(), _key(chat)
    with _lock:
        for old in [o for o, a in _asked.items() if now - a['at'] > OPEN_TTL_S]:
            _asked.pop(old, None)
        cmd = {'action': 'open', 'id': vid, 'n': max(int((_asked.get(k) or {}).get('n') or 0) + 1, int(time.time() * 1000))}
        _asked[k] = dict(cmd, at=now)
    _tell_page(chat, cmd)


def close_film(chat):
    """She puts the film away: the page of this chat goes back to its shelf. False = no film is on a page."""
    now, k = _now(), _key(chat)
    with _lock:
        _asked.pop(k, None)
        w = _watch.get(k)
        on = bool(w and w['vid'] and now - w['seen'] < BEAT_STALE_S)
    _tell_page(chat, {'action': 'shelf', 'n': int(time.time() * 1000)})     # (told either way: a remote of a film just taken off its board closes too)
    return on


def off(chat):
    """No board has a film of this chat any more, and no page said so (she took it off a board's glass
    with no page open): what the shelf's own beat does. Beside a plain chat the film's record and her
    clock end now, not when the silence is noticed."""
    return beat(chat, {'id': ''})


def open_film(chat, vid, wait=OPEN_WAIT_S, sleep=time.sleep):
    """She puts a film on. 'on' = a board of this chat has it (now, or within `wait`); 'asked' = none
    has yet: it starts when Movie Night opens on the chat's page."""
    now, k = _now(), _key(chat)
    with _lock:
        w = _watch.get(k)
        if w and w['vid'] == vid and now - w['seen'] < BEAT_STALE_S:
            return 'on'
    ask_page(chat, vid)
    end = time.monotonic() + max(0.0, wait)
    while time.monotonic() < end:
        with _lock:
            w = _watch.get(k)
            if w and w['vid'] == vid:
                return 'on'
        sleep(0.1)
    return 'asked'


def _publish(chat, board, cmd):
    with _lock:
        fn = _hands.get(_key(chat))
    if fn is not None and str(board or '').startswith('glass:'):
        try:
            fn(dict(cmd))
        except Exception as e:
            logger.info(f"[MOVIE] {_label(chat)}: the player on the board was not told at once ({e}); its next beat will tell it")
        return
    try:
        from core.event_bus import publish
        publish('movie_night_do', {'chat': chat, 'board': board, 'do': [cmd]}, ephemeral=True)
    except Exception as e:
        logger.info(f"[MOVIE] {_label(chat)}: the player was not told at once ({e}); its next beat will tell it")


def control(chat, action, to=None, level=None, wait=DO_WAIT_S, sleep=time.sleep, by='her'):
    """She works the player: (words for her, ok). 'status' only looks. `by`: 'her' (her tool), or
    'person' for their own hand on a remote (the room's page, a board's places): a skip of theirs
    is told to her as theirs."""
    action = str(action or '').strip().lower()
    if action not in ACTIONS:
        return f'There is no "{action}" on the player. It takes: {", ".join(ACTIONS)}.', False
    now, k = _now(), _key(chat)
    with _lock:
        w = _watch.get(k)
        if not (w and w['vid'] and w['film'] and now - w['seen'] < BEAT_STALE_S):
            return 'No film is on the screen right now, so there is nothing to work. Your person picks one from the shelf.', False
        title, t, dur, paused, ended, board = w['film']['title'], w['t'], w['dur'], w['paused'], w['ended'], w.get('board')
        where = f'"{title}" is at {eyes.clock(t)}{" of " + eyes.clock(dur) if dur else ""}, {_state_word(w)}'
        if action == 'status':
            return where + '.', True
        # (play and pause are always handed to the player, which knows whether there is anything to do: what a
        # board last SAID is up to a beat old, and a browser says "paused" to hold her clock while its person
        # talks with the film still running, so "pause it" was answered "it is already paused" and not done)
        cmd = {'action': action}
        if action == 'seek':
            there = _place(to, t, dur)
            if there is None:
                return ('Say where to go with `to`: "+30" or "-90" (seconds from where it is), '
                        '"1:02:30" or "12:52" (the film\'s own clock).'), False
            cmd['t'] = round(there, 1)
        if action == 'volume':
            try:
                cmd['level'] = max(0, min(100, int(round(float(level)))))
            except (TypeError, ValueError, OverflowError):
                return 'Say how loud with `level`, 0 to 100.', False
        w['don'] = cmd['n'] = max(int(w.get('don') or 0) + 1, int(time.time() * 1000))   # rising, over a restart of the app too
        cmd['at'] = now
        w.setdefault('do', []).append(cmd)
        if action == 'seek' and by == 'her':
            w['her_seek'] = now
    said = {key: cmd[key] for key in ('n', 'action', 't', 'level') if key in cmd}
    _publish(chat, board, said)
    end = time.monotonic() + max(0.0, wait)
    while not cmd.get('done') and time.monotonic() < end:
        sleep(0.1)
    did = {'play': 'Playing', 'pause': 'Paused',
           'seek': f'Moved to {eyes.clock(cmd.get("t", 0))}', 'volume': f'Volume set to {cmd.get("level")}'}[action]
    if not cmd.get('done'):
        return (f'Asked the player ({did.lower()}), and it has not answered yet. It may take a few seconds, '
                f'or its page may be closed. It was: {where}.'), True
    with _lock:
        w2 = _watch.get(k) or w
        now_at = f'{eyes.clock(w2["t"])}{" of " + eyes.clock(w2["dur"]) if w2["dur"] else ""}'
    if action == 'pause':
        return (f'{did} at {now_at}. While it is paused you are shown nothing new and your own lines stop: '
                f'play it again when your person is ready.'), True
    if action == 'seek':
        return f'{did} (it was at {eyes.clock(t)}). You are shown the film from there in a moment.', True
    return f'{did}. The film is at {now_at}.', True


def _fresh(vid=None, beside=False):
    now = _now()
    return {'vid': vid, 'film': None, 't': 0.0, 'dur': 0.0, 'paused': True, 'ended': False, 'wall': None, 'jump': None,
            'playing': False, 'mark': -1.0, 'floor': -1.0, 'credits': False, 'tries': 0, 'board': None,
            'seen': now, 'beside': bool(beside), 'live_at': now, 'talk': 0.0, 'rest': False}


def _clock(chat, flowing, again=False, credits=False):
    """Her clock is the room's timer (core/cadence.py), and this is all that is done to it. It is HELD
    while no film is going by: a lease renewed on every beat, so a board that died lets go by itself.
    `again`: a new film, or another place in it: a fresh gap from here. `credits`: the film ended, a
    moment that comes through a held clock. Returns (the clock as it is now, for the room's pill, or
    None when no room keeps it; whether the credits' moment was taken)."""
    try:
        from core import cadence
        st = cadence.hold(chat, not flowing, owner=HOLDER)
        if again:
            st = cadence.touch(chat) or st
        poked = cadence.poke(chat, force=True) if credits else None
        return (poked or st), bool(poked)
    except Exception as e:
        logger.info(f"[MOVIE] {_label(chat)}: her clock was not reached: {e}")
        return None, False


_heard = False              # is showing() registered with core as a source (listen). None: not to be tried again


def listen(on=True):
    """Core asks showing() what she sees at each of her own turns (core/perception.py source). On when
    the plugin loads (daemon.py) and again on a beat, off when it unloads. Off is for good: a beat that
    lands while this module is on its way out (a cast's own player still beats) does not put it back,
    where it would answer for every film of the module loaded after it."""
    global _heard
    try:
        from core import perception
        perception.source(showing if on else None, was=None if on else showing)
        if hasattr(perception, 'glancer'):              # (a core before it: the board's own Enter and Send still carry frames)
            perception.glancer(glance if on else None, was=None if on else glance)
        _heard = True if on else None
    except Exception as e:                              # a Sapphire from before 2026-12-31 has no source to register
        _heard = None                                   # (tried: said once, not on every beat)
        logger.warning(f"[MOVIE] her own lines are off: this Sapphire cannot ask a film what she sees ({e}). Update Sapphire.")


def _prune(now):
    """Under _lock. Sessions nobody has beaten for half a day are forgotten."""
    if len(_watch) > 30:
        for k in [k for k, w in _watch.items() if now - w.get('seen', now) > IDLE_S]:
            _watch.pop(k, None)


_gates = {}                 # chat key -> the lock a beat of that chat is handled under


def _gate_of(k):
    with _lock:
        if len(_gates) > 64:
            for old in [g for g, lock in _gates.items() if g != k and g not in _watch and not lock.locked()]:
                _gates.pop(old, None)
        return _gates.setdefault(k, threading.Lock())


def let_go():
    """The plugin is unloading (daemon.py stop): no clock of ours stays armed and no film stays "on"
    beside a chat. Left as they were, her clock came due within its lease with nothing to ask what she
    sees, and she spoke a "nothing new on the table" line into the chat."""
    _armed.clear()
    _asked.clear()
    try:
        from core import activity, cadence
        cadence.disarm_all(HOLDER)
        activity.end_all(PLUGIN)
    except Exception as e:
        logger.info(f"[MOVIE] unloading: a clock or a film's record was not let go ({e})")


def beat(chat, body):
    """The board's word on where the film is: {id, t, dur, paused, ended};
    no id = the shelf. Returns what the board shows: {ok, subs}, her clock
    as it is now (`clock`, when a room keeps one), what was asked of its
    player and not yet done, and `rest` when a film beside a chat is no
    longer kept with it. One beat of a chat at a time: a film's beat still
    being handled when the shelf's came put the closed film's record and
    her clock back on."""
    with _gate_of(_key(chat)):
        return _beat(chat, body)


def _beat(chat, body):
    body = body if isinstance(body, dict) else {}
    vid = str(body.get('id') or '')[:2000]
    board = str(body.get('board') or '')[:40]
    now = _now()
    k = _key(chat)
    if _heard is False:
        listen()
    if not _carried:
        carry_over()
    try:
        n = int(body.get('n') or 0)                     # the board's own count of its beats, rising
    except (TypeError, ValueError):
        n = 0
    new = False
    beside = _beside(chat)
    with _lock:
        _prune(now)
        w = _watch.get(k)
        # One board has the film. A second one on the same session (a phone opened to read the chat, a
        # second tab) is not listened to while the first still beats: its "I am on the shelf" would end
        # the film for her, and two places in one film would leave her clock held by one and run by the other.
        if (w and w['vid'] and board and w.get('board') and board != w['board']
                and now - w['seen'] < BEAT_STALE_S):
            return {'ok': True, 'other': True}
        if w and n and board and n < (w.get('ns') or {}).get(board, 0):
            # a beat handled after one the same board sent after it. It is not a skip back, and (the shelf's
            # beat overtaking the film's last one) it does not put a closed film back on for her.
            return {'ok': True, 'late': True}
        if w is None or w['vid'] != (vid or None):
            was = w
            marks = dict((w or {}).get('marks') or {})
            if w and w['vid']:
                marks[w['vid']] = w['mark']             # a way back to a film: she has read it up to there
            w = _watch[k] = _fresh(vid or None, beside)
            w['marks'] = marks
            w['mark'] = marks.get(vid, -1.0)
            new = bool(vid)
            if was:
                w['board'], w['ns'] = was.get('board'), dict(was.get('ns') or {})
                w['don'] = was.get('don')               # the count of things asked of the player goes on: its board keeps the highest it did
        w['seen'] = now
        if vid and board:
            if w.get('board') and board != w['board']:
                w['wall'] = None                        # another board took the film over (a reload, a second device):
            w['board'] = board                          # where IT starts is not a skip of the person's
        if n and board:
            # each board's own count: one number for the session let a phone's (larger) count stand
            # against the PC's beats, and the PC was "late" for the rest of the film
            ns = w.setdefault('ns', {})
            if board not in ns and len(ns) >= 8:
                ns.clear()
            ns[board] = n
        if body.get('own'):
            w['wall'] = None                            # the board moved the place itself (its player was rebuilt): no skip
        _did(w, body.get('did'), now)
        w['beside'] = beside
        asked = _asked_of(k, now, vid)                  # a film she asked for that this board does not have yet
    if not vid:
        out = {'ok': True}
        if asked:
            out['open'] = asked
        if beside:
            _put_away(chat)                             # beside a plain chat: the film's record and her clock end with it
            return out
        st, _poked = _clock(chat, False)                # the shelf: nothing is going by
        if st:
            out['clock'] = st
        return out
    if w['film'] is None:
        film = sources.resolve(vid)
        if not film:
            return ({'error': 'No such film.'}, 404)
        w['film'] = film
    try:
        t = max(0.0, float(body.get('t') or 0))
        dur = max(0.0, float(body.get('dur') or 0))
    except (TypeError, ValueError):
        return ({'error': 'where the film is must be a number of seconds'}, 400)
    ended, paused = bool(body.get('ended')), bool(body.get('paused'))
    playing = not paused and not ended
    flowing, jumped, credits = playing, False, False
    rest = False
    if beside:
        # A film is kept with the chat while it is being watched or talked over, not for as long as its
        # board is open: a tab left on a paused or finished film marked the whole next day as the film's.
        with _lock:
            if playing or new:
                w['live_at'] = now
            rest = not playing and now - max(w.get('live_at') or 0.0, w.get('talk') or 0.0) > REST_S
            rested, w['rest'] = w.get('rest'), rest
        if not rest:
            _keep_beside(chat, vid, w['film'], board)   # before her clock is touched: it is armed here
        elif not rested:
            _put_away(chat)
            logger.info(f"[MOVIE] {_label(chat)}: the film has rested for {int(REST_S // 60)} minutes: it is no longer "
                        f"kept with the chat (playing it takes it up again)")
    with _lock:
        if w['wall'] is not None:
            dt, moved = now - w['wall'], t - w['t']
            going = w['playing'] and playing
            if going and 0 <= dt <= 15 and 0 < moved <= dt * 2 + 1:
                flowing = dt < STALL_S or moved >= dt * 0.2      # the film went by (a crawl is a stall)
            elif moved > dt + 15 or moved < -JUMP_BACK_S:
                # The person moved to another place in the film (Krem, 2026-12-29). She is shown the film
                # from where it LANDED, pictures and lines both: nothing of what was skipped over, and
                # nothing of the stretch behind the landing that nobody watched. Her own clock starts
                # again there (_clock): she takes the new place in before she speaks, and does not
                # comment on a scene three seconds after it was landed in. And she is told.
                w['jump'] = ((w['jump'][0] if w.get('jump') else w['t']), t)   # two skips before she is told: one move
                w['jumps'] = w.get('jumps', 0) + 1
                w['jump_by'] = 'her' if now - (w.get('her_seek') or -99.0) < HER_SEEK_S else None
                w['her_seek'] = None
                w['floor'] = t
                w['mark'] = min(w['mark'], t) if w['mark'] >= 0 else w['mark']
                jumped = True
            elif going and dt >= STALL_S and moved < dt * 0.2:
                flowing = False                         # its place stands still: a stall, nothing to speak of meanwhile
        w.update(t=t, dur=dur, paused=paused, ended=ended, playing=playing, wall=now)
        if not ended:
            w['credits'], w['tries'] = False, 0
        elif not w['credits']:
            credits = w['credits'] = True               # the credits roll: her moment, once
    st, poked = (None, False) if rest else _clock(chat, flowing, again=new or jumped, credits=credits)
    if credits and not poked:
        w['credits'] = False                            # no room keeps her clock: asked again on the next beat
    _cues_now, subs = said_of(chat, w['film'])
    if subs == 'heard' and playing:
        # a little ahead of the film, a stretch at a time, off this beat
        ears.follow(w['film'], t, dur, gate=_gate(chat), floor=w.get('floor', -1.0))
    out = {'ok': True, 'subs': subs}
    if rest:
        out['rest'] = True                              # the board lets go too: its own hold, the typed lines' frames
    if st:
        out['clock'] = st                               # her clock as it is now: the room's pill, at once
    with _lock:
        waiting = [dict(c) for c in w.get('do') or [] if not c.get('done')]
    if waiting:
        out['do'] = waiting                             # asked of the player and not yet done (the bus word was missed)
    if asked:
        out['open'] = asked                             # she asked for another film while this one plays
    if subs in ('none', 'pictures'):
        out['deaf'] = cannot_listen(chat)               # why her ears are no help either: the board says it
    elif subs == 'heard':
        out['deaf'] = ears.trouble(w['film']['key'])    # by ear, and the engine could not hear the last stretch: said, not kept quiet
    return out


# ── beside a plain chat (App View) ───────────────────────────────────────────
# In the Game Room the ROOM keeps a session: it arms her clock, the chat is
# marked a game's, and leaving writes an end note. Beside a plain chat (her
# main chat) there is no session and nothing of this game is written into the
# chat's settings. What a session does is done here instead, from the board's
# beats, for as long as a film is on: the ACTIVITY is held (core/activity.py:
# what is said meanwhile is marked as the film's, and folded by her later),
# and her clock is armed as that activity's own (its cue rows are marked too).
# No beat: both lapse by themselves.

BESIDE_TTL = 90.0           # the activity's lease, renewed on every beat of a film
REST_S = 30 * 60.0          # a film nobody has played or spoken beside for this long is at REST: the chat is a plain chat again
CLOCK_TTL = 60.0            # her clock's: shorter, so it is gone before the film's record is
ARM_EVERY_S = 20.0          # ...and kept alive this often (a beat comes every five seconds)
_armed = {}                 # chat key -> (when her clock was last armed beside it, for which activity, with which settings)


def _beside(chat) -> bool:
    """Is `chat` a plain chat this board is open beside (not a Movie Night session of the Game Room)?"""
    try:
        import gameroom_core as gc
        return gc.game_session(chat) != GAME
    except Exception:
        return False


def _keep_beside(chat, vid, film, board):
    """A film is on beside a plain chat: its activity is held and her clock is armed as its own."""
    try:
        from core import activity, cadence
        import gameroom_core as gc
        aid = activity.hold(chat, PLUGIN, vid, film['title'], f'board:{board or "page"}', ttl=BESIDE_TTL)
        k, now = _key(chat), _now()
        spec = gc.cadence_spec(chat)                    # this game's own settings: a plain chat has no session layer
        at, was, with_spec = _armed.get(k, (0, None, None))
        # ...and armed again at once when they change (the cadence strip above the film): "every 10 minutes"
        # holds from the next beat, not from the next keep-alive
        if now - at >= ARM_EVERY_S or was != aid or with_spec != spec:
            cadence.arm(chat, owner=HOLDER, ttl=CLOCK_TTL, prompt=gc.cadence_prompt(chat, game_id=GAME),
                        title='Movie Night', activity=aid, **spec)
            if len(_armed) > 64:
                _armed.clear()
            _armed[k] = (now, aid, dict(spec))
        return aid
    except Exception as e:                              # a private chat, a room, her clock held by something else
        logger.info(f"[MOVIE] {_label(chat)}: the film is not kept with this chat: {e}")
        return None


def _put_away(chat):
    """The film was put away beside a plain chat: its record waits to be folded, and her clock is gone.
    (Left armed, it would run out on a chat with nothing on, and she would be asked to speak of nothing.)"""
    try:
        from core import activity, cadence
        _armed.pop(_key(chat), None)
        on = activity.live(chat)
        if on and on.get('plugin') == PLUGIN:           # ours only: the shelf's beat comes every half minute
            activity.end(chat)
        cadence.disarm(chat, owner=HOLDER)
    except Exception as e:
        logger.info(f"[MOVIE] {_label(chat)}: the film was put away, and its record or her clock was not let go: {e}")


def showing(chat, want):
    """Core's question at her turn (core/perception.py source): what does she see on `chat` now? Asked on
    the room's clock, as the person whose session it is. None: not a Movie Night session. QUIET: ours,
    and nothing is going by (the shelf, a paused film, a board gone quiet): no turn. Else the film as it
    is at this moment: the sheet of the stretch since her last line and its dialogue. `done` is core's
    word on what became of it (_took). It never raises: core reads a source that failed as "not mine",
    and her turn then ran with nothing in it."""
    try:
        return _showing(chat, want)
    except Exception as e:
        logger.warning(f"[MOVIE] what she sees could not be said ({type(e).__name__}: {e}): no line of hers this time")
        from core import perception
        with _lock:
            known = _key(chat) in _watch
        return perception.QUIET if known or _session(chat) else None


def _showing(chat, want):
    from core import perception
    want = want if isinstance(want, dict) else {}
    k = _key(chat)
    with _lock:
        w = _watch.get(k)
        snap = dict(w) if w else None                   # one moment: a beat may move `w` while the picture is made
    if snap is None:
        # no board has said a word (Sapphire restarted with the room open): a session of ours has
        # nothing to say, and any other chat is not ours to answer for
        return perception.QUIET if _session(chat) else None
    if not snap.get('beside') and not _ours(chat):
        return None                                     # the name is another chat's now
    # (beside a plain chat her clock is OURS alone, armed by our beats: never "not ours", or she would be
    # asked to speak about nothing in her own chat)
    credits = bool(snap['ended'] and want.get('forced'))
    if not snap.get('film') or _now() - snap['seen'] > BEAT_STALE_S or not (snap['playing'] or credits):
        return perception.QUIET                         # the shelf, a paused film, a board gone quiet
    film, t = snap['film'], snap.get('t') or 0
    if said_of(chat, film)[1] == 'heard':
        # by ear: what the stretch she is asked about holds must be heard before her words are made
        ears.catch_up(film, _from(t, snap.get('mark', -1.0), snap.get('floor', -1.0)), t, gate=_gate(chat))
    cells = want.get('frames_per_tick') if want.get('send_frames') else 0
    frames, got = _frames(snap, cells, want.get('frame_short_edge_px'))
    text = _scene(snap, got if frames else [], chat)
    with _lock:
        if _watch.get(k) is not w or w.get('jumps', 0) != snap.get('jumps', 0):
            return perception.QUIET                     # closed, or moved to another place, while the picture was made
    where = _label(chat)                                # (a private session's film is not named in the log either)
    logger.info(f"[MOVIE] {where}: shown {'a film' if where == 'a private session' else film['title']} at {eyes.clock(t)} "
                f"({len(got) if frames else 0} frame(s), {len(text)} chars)")
    # show: the sheet is kept in the chat for the person to look at (what she saw), out of her view
    return {'frames': frames, 'text': text, 'source': 'movie-night', 'show': True, 'done': lambda ok: _took(k, w, snap, ok)}


def _took(k, w, snap, ok):
    """Core's word on a showing: her turn on it ran (`ok`), or it did not (someone began to speak, the
    turn failed). Only a turn that ran has read the film up to there, and been told of a skip."""
    with _lock:
        if _watch.get(k) is not w:
            return                                      # the film was closed meanwhile
        if not snap.get('ended'):
            w['credits'] = False                        # a film that ended while she spoke: core let that moment go with this turn
        elif not ok:
            w['tries'] = w.get('tries', 0) + 1          # the credits' line failed: asked for once more, not for ever
            if w['tries'] < CREDIT_TRIES:
                w['credits'] = False
        if not ok:
            return
        if snap.get('jumps', 0) == w.get('jumps', 0):
            w['mark'], w['floor'] = snap['t'], -1.0     # she took it: she has read the film up to there
        else:
            # the person moved to another place AFTER that showing was made: what she took was the
            # old place. The landing stays the start of what she is shown next (it used to be
            # wiped here, and her next showing was every line of the ten minutes skipped over).
            w['mark'] = min(snap['t'], w['floor']) if w['floor'] >= 0 else snap['t']
        if snap.get('jump') is not None and snap.get('jump') == w.get('jump'):
            w['jump'] = w['jump_by'] = None              # she has been told of the skip: once


def _sheet_of(chat):
    """(frames, frame width) of the sheet on this session, from the room's Cadence box ("show screen",
    "frames/turn", "frame size"): what core hands showing() at her own turn, read here for a turn the
    person speaks. 0 frames = no picture."""
    try:
        import gameroom_core as gc
        eff = gc.effective_for_chat(chat) or {}
    except Exception:
        return 6, eyes.CELL_W
    if eff.get('send_frames') is False:
        return 0, eyes.CELL_W
    return int(eff.get('frames_per_tick') or 6), int(eff.get('frame_short_edge_px') or eyes.CELL_W)


# Until 2026-12-31 her gap and the sheet's frame count were settings of this game's own (the gear).
# They are the room's now (the sidebar's Cadence). What a person had set there is carried over, once.
_OLD = {'gap_min': ('cadence_min', 120), 'gap_max': ('cadence_max', 420), 'cells': ('frames_per_tick', 6)}
_carried = False


def carry_over():
    """Move a saved gap_min / gap_max / cells into this game's Cadence (its own layer of the room's
    settings), where nothing is set there yet, and drop the old keys. True when something was moved."""
    global _carried
    if _carried:
        return False
    try:
        import gameroom_core as gc
        stored = gc.store.get(f'gamecfg:{GAME}')
    except Exception:
        return False                                    # the Game Room is not up yet: the next beat asks again
    _carried = True
    if not isinstance(stored, dict) or not any(key in stored for key in _OLD):
        return False
    try:
        has, patch = gc.game_room_overrides(GAME), {}
        for old, (key, default) in _OLD.items():
            if old not in stored:
                continue
            try:
                val = float(stored.pop(old))
            except (TypeError, ValueError):
                continue
            if val == default:
                continue
            if old == 'cells' and val <= 0:
                key, val = 'send_frames', False         # "0 = no picture" is the room's "show screen", off
            if key not in has:
                patch[key] = val
        gc.store.save(f'gamecfg:{GAME}', stored)        # the old keys are gone: this is done once
        if patch:
            gc.save_game_room_overrides(GAME, patch)
            logger.info(f"[MOVIE] her clock is the room's now: carried over {', '.join(sorted(patch))} to this game's Cadence")
        return bool(patch)
    except Exception as e:
        logger.warning(f"[MOVIE] the old gap settings were not carried over to the room's Cadence: {e}")
        return False


# ── a person's own turn ──────────────────────────────────────────────────────

def ghost(chat, said=''):
    """What a turn the PERSON sends on a Movie Night session should know: the
    film, where it is, and the lines since her last line. None on any other
    chat, and on her own turns (their cue carries the scene already)."""
    if HEAD in str(said or ''):
        return None
    with _lock:
        w = _watch.get(_key(chat))
    if w and w.get('film'):
        if w.get('beside'):
            # Beside a plain chat nothing says "the film is gone" but the beats: a closed tab, a sleeping
            # laptop. A film whose board is quiet, or that is at rest, is not in her chat's turns (it
            # stayed on every typed turn until Sapphire restarted).
            if w.get('rest') or _now() - w['seen'] > BESIDE_TTL:
                return None
            with _lock:
                w['talk'] = _now()                      # talked over: it is kept with the chat a while longer
        elif not _ours(chat):
            return None                                 # the name is another chat's now
        cues, state = said_of(chat, w['film'])         # by ear: what is heard so far (a typed turn never waits for it)
        head = _head(w, _now())
        said_lines = dialogue(cues, state, w['t'], w['mark'], w['floor'], GHOST_CAP,
                              ear=_ear_of(w['film'], state, w['t'], w['mark'], w['floor']))
        return (f'{head}\n(What the film has said that you have not been shown yet. Your person has heard it; '
                f'they are talking to you now.)\n{said_lines}')
    try:
        import gameroom_core as gc
        if gc.game_session(chat) != GAME:
            return None
        seen = (gc.load_state(GAME, chat) or {}).get('watching')
    except Exception:
        return None
    if w is not None or not (isinstance(seen, dict) and seen.get('title')):
        return 'Movie Night: the shelf is open, no film is playing.'
    return (f'Movie Night: no film is playing. The last one here was "{seen["title"]}", '
            + ('watched to the end.' if seen.get('done') else f'left at {eyes.clock(seen.get("t"))}.'))


def _session(chat):
    """Is Movie Night on `chat`, for sure: its own session in the Game Room, or a plain chat a film is on
    beside? No when the Game Room cannot be asked."""
    try:
        import gameroom_core as gc
        if gc.game_session(chat) == GAME:
            return True
        on = gc.playing(chat) if hasattr(gc, 'playing') else None
        return bool(on) and on['game'] == GAME
    except Exception:
        return False


def _ours(chat):
    """Is `chat` a Movie Night session (still)? Yes when the Game Room cannot be asked."""
    try:
        import gameroom_core as gc
    except Exception:
        return True
    try:
        return gc.game_session(chat) == GAME
    except Exception:
        return False


def look(chat, still=None):
    """The picture for a turn the person speaks or types, [{data, media_type}]: the sheet of the last
    stretch of the film. `still` (seconds): the film is PAUSED there and they are asking about what is on
    the screen, so it is that one frame, whole (Krem, 2026-12-31: a sixth of a sheet is too small to read
    what someone points at)."""
    with _lock:
        w = _watch.get(_key(chat))
    if not w or not w.get('film'):
        return []
    cells, cell_w = _sheet_of(chat)
    if cells <= 0:
        return []
    if still is None:
        return _frames(w, cells, cell_w)[0]
    try:
        at = max(0.0, float(still))
    except (TypeError, ValueError):
        return _frames(w, cells, cell_w)[0]
    if at != at:
        return _frames(w, cells, cell_w)[0]
    if w.get('dur'):
        at = min(at, float(w['dur']))
    jpg, _got = eyes.sheet_safely(w['film']['src'], [at], cell_w=0, quality=STILL_QUALITY)
    if not jpg or len(jpg) > MAX_SHEET_BYTES:
        return _frames(w, cells, cell_w)[0]             # the whole frame could not be had: the sheet, as ever
    return [{'data': base64.b64encode(jpg).decode('ascii'), 'media_type': 'image/jpeg'}]


def glance(chat):
    """For core, when a PERSON's turn begins on `chat` (perception.glancer): the frames of this moment, as
    the board's own `look` gives them. The board attaches frames to a line it catches (Enter, Send, its
    own talk button); a line that came another way (the chat's mic button, the wake word, a phone) is
    given them here. None: no film of ours is on a board there, it is at rest, or frames are off."""
    now = _now()
    with _lock:
        w = _watch.get(_key(chat))
        if not (w and w.get('vid') and w.get('film')) or now - w['seen'] > BEAT_STALE_S or w.get('rest'):
            return None
        still = w['t'] if w.get('paused') and not w.get('ended') else None     # paused: the one frame it stands on, whole
    try:
        return look(chat, still=still) or None
    except Exception as e:
        logger.info(f"[MOVIE] {_label(chat)}: no frames for this turn ({type(e).__name__}: {e})")
        return None


def forget(chat=None):
    with _lock:
        if chat is None:
            _watch.clear()
            _cues.clear()
        else:
            _watch.pop(_key(chat), None)
