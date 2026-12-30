# watch.py — the film as the SERVER knows it, and her part in it.
#
# The board plays the film and tells this module where it is (beat(): every
# few seconds while a film is on the stage). Everything she gets is made
# here, from the file itself:
#
#   her own turns    Her clock counts seconds of film actually WATCHED. When
#                    it runs out she is shown one sheet of frames spread over
#                    the stretch since her last line, with the dialogue of
#                    that stretch (core/perception.py), and the room's clock
#                    is poked (core/cadence.py, event mode). No beat, no
#                    turn: a closed tab, a paused film and the shelf are
#                    silence by construction, with nothing to hold back.
#   a typed turn     ghost(): the film, where it is, and the lines since her
#                    last line ride the ghost rail of every turn a person
#                    sends on the session.
#   a spoken turn    look(): the same sheet, for the board to send with the
#                    person's words.
#
# What became of a showing is read from the room's own clock (its count of her
# turns, whether the moment is still pending), never guessed from a timer.
# Nothing is kept on disk here: a restart forgets what she had read, and she
# picks up from the last minute and a half.
import base64
import logging
import random
import threading
import time

import ears
import eyes
import movie_files as films
import sources

logger = logging.getLogger(__name__)

GAME = 'movie-night'
HEAD = 'Movie Night: watching "'    # how a cue of ours is known (the ghost says nothing on those turns)
WINDOW_S = 90               # the dialogue she gets when there is no "since her last line" (the first turn, a jump back)
SPAN_S = 900                # the furthest back one showing reaches
JUMP_BACK_S = 5             # a move back by more than this is the person's, not a player's stutter
TEXT_CAP = 3800             # core/perception.py MAX_TEXT is 4000
GHOST_CAP = 1600            # the lines a typed turn carries
BEAT_STALE_S = 20           # a film whose board has not been heard from for this long is not "playing"
RETRY_S = 30                # a showing whose turn failed is shown again after this much more film,
RETRY_MAX_S = 480           # ...twice as much after each failure in a row, up to this
STUCK_AFTER = 3             # this many failures in a row and the board says so, once
STUCK = ("Her turns on this film keep failing (the reason is in the room's own message each time). "
         "If it says the chat is longer than the model can hold: lower Context Limit in Settings > LLM "
         "to what the model's server really loaded. She is asked again by herself, less and less often.")
SUBS_RETRY_S = 90           # subtitles that could not be read (a NAS in a bad moment) are tried again after this long
REFRESH_S = 30              # a showing still waiting for its turn is made fresh this often
IDLE_S = 12 * 3600          # a session not heard from for this long is forgotten
MAX_SHEET_BYTES = 1_000_000 # core/perception.py drops a frame over 1.5M base64 chars, without a word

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


def _gap_min(cfg):
    return max(20.0, float(cfg.get('gap_min') or 120))


def _gap(cfg):
    lo = _gap_min(cfg)
    hi = max(lo, float(cfg.get('gap_max') or 420))
    return random.uniform(lo, hi)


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


def dialogue(cues, state, t, mark, floor, room):
    """The lines for film time `t`: everything since her last line when she
    has read up to somewhere behind it, else the last WINDOW_S seconds. A
    time stamp once a minute. Too much for `room` chars: the oldest lines go,
    and it says so."""
    if not cues:
        return _BLIND.get(state, _BLIND['none'])
    lo = _from(t, mark, floor)
    whole = 0 <= mark <= t and lo == mark
    lines = [c for c in cues if c['start'] <= t and (c['start'] > lo if whole else c['end'] >= lo)]
    if not lines:
        if state == 'heard':
            return _BLIND['heard']
        return 'No dialogue since your last line.' if whole else f'No dialogue in the last {_span(t - lo)}.'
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
    return ('(More was said than fits here: the earliest lines are left out.)\n' if cut else '') + head + '\n' + '\n'.join(out)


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


def _frames(w, cfg):
    n = int(cfg.get('cells') or 0)
    if n <= 0:
        return [], []
    jpg, got = eyes.sheet_safely(w['film']['src'], _sheet_times(w, n))
    if not jpg or len(jpg) > MAX_SHEET_BYTES:
        return [], []
    return [{'data': base64.b64encode(jpg).decode('ascii'), 'media_type': 'image/jpeg'}], got


def _scene(w, got, cfg, chat=None):
    """The words she is shown with a sheet whose cells are at film times `got`."""
    head = _head(w)
    pic = ''
    if got:
        pic = (f'\n[The picture: {len(got)} frame{"s" if len(got) != 1 else ""} of the film, in order left to right '
               f'then down, from {eyes.clock(got[0])} to {eyes.clock(got[-1])}; each has its film time on it.]')
    cues, state = said_of(chat, w['film'])
    said = dialogue(cues, state, w.get('t') or 0, w.get('mark', -1.0), w.get('floor', -1.0),
                    TEXT_CAP - len(head) - len(pic) - 120)
    return (head + pic + '\n' + said)[:TEXT_CAP]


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


def _fresh(vid=None):
    return {'vid': vid, 'film': None, 't': 0.0, 'dur': 0.0, 'paused': True, 'ended': False, 'wall': None, 'jump': None,
            'playing': False, 'played': 0.0, 'gap': None, 'mark': -1.0, 'floor': -1.0, 'sent': None,
            'last_at': None, 'credits': False, 'busy': False, 'fails': 0, 'board': None, 'seen': _now()}


def _spawn(fn):
    """A showing is made off the beat that asked for it: a sheet can take
    many seconds, and a beat that waits for it stops her clock meanwhile
    (the board sends one at a time). Tests run it in place."""
    threading.Thread(target=fn, daemon=True, name='movie-show').start()


def _status(chat):
    try:
        from core import cadence
        return cadence.status(chat) or {}
    except Exception:
        return {}


def _prune(now):
    """Under _lock. Sessions nobody has beaten for half a day are forgotten."""
    if len(_watch) > 30:
        for k in [k for k, w in _watch.items() if now - w.get('seen', now) > IDLE_S]:
            _watch.pop(k, None)


def beat(chat, body):
    """The board's word on where the film is: {id, t, dur, paused, ended};
    no id = the shelf. Returns what the board shows: {ok, subs, next_in},
    and `mode` when the room's clock is not the kind this game runs on."""
    body = body if isinstance(body, dict) else {}
    vid = str(body.get('id') or '')[:2000]
    board = str(body.get('board') or '')[:40]
    now = _now()
    k = _key(chat)
    try:
        n = int(body.get('n') or 0)                     # the board's own count of its beats, rising
    except (TypeError, ValueError):
        n = 0
    with _lock:
        _prune(now)
        w = _watch.get(k)
        # One board has the film. A second one on the same session (a phone opened to read the chat, a
        # second tab) is not listened to while the first still beats: its "I am on the shelf" would end
        # the film for her, and two places in one film would leave her clock counting neither.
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
            w = _watch[k] = _fresh(vid or None)
            w['marks'] = marks
            w['mark'] = marks.get(vid, -1.0)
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
    if not vid:
        return {'ok': True}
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
    st = _status(chat)
    # Her clock is the room's, in event mode: the only kind with no timer of its
    # own. Armed any other way (the room's Cadence set to a timer) it would run
    # with nothing playing and count its own turns as ours: nothing is done then.
    here = bool(st.get('armed')) and st.get('mode') == 'event'
    cfg_now = _cfg()
    with _lock:
        if w['wall'] is not None:
            dt, moved = now - w['wall'], t - w['t']
            if w['playing'] and playing and 0 <= dt <= 15 and 0 < moved <= dt * 2 + 1:
                if here and not st.get('paused'):
                    w['played'] += moved                # the film that went by: not a jump, a stall, a pause, or her ⏸
            elif moved > dt + 15 or moved < -JUMP_BACK_S:
                # The person moved to another place in the film (Krem, 2026-12-29). She is shown the film
                # from where it LANDED, pictures and lines both: nothing of what was skipped over, and
                # nothing of the stretch behind the landing that nobody watched. Her own clock starts
                # again there, the shortest gap: she takes the new place in before she speaks, and does
                # not comment on a scene three seconds after it was landed in. And she is told.
                w['jump'] = ((w['jump'][0] if w.get('jump') else w['t']), t)   # two skips before she is told: one move
                w['jumps'] = w.get('jumps', 0) + 1
                w['jump_by'] = 'her' if now - (w.get('her_seek') or -99.0) < HER_SEEK_S else None
                w['her_seek'] = None
                w['floor'] = t
                w['mark'] = min(w['mark'], t) if w['mark'] >= 0 else w['mark']
                w['played'], w['gap'] = 0.0, _gap_min(cfg_now)
                if w['sent']:
                    w['sent']['wall'] = 0.0             # a showing still waiting for its turn is of the old place: made anew at once
        w.update(t=t, dur=dur, paused=paused, ended=ended, playing=playing, wall=now)
        if not ended:
            w['credits'] = False
    _cues_now, subs = said_of(chat, w['film'])
    if subs == 'heard' and playing:
        # a little ahead of the film, a stretch at a time, off this beat
        ears.follow(w['film'], t, dur, gate=_gate(chat), floor=w.get('floor', -1.0))
    out = {'ok': True, 'subs': subs, 'next_in': None}
    with _lock:
        waiting = [dict(c) for c in w.get('do') or [] if not c.get('done')]
    if waiting:
        out['do'] = waiting                             # asked of the player and not yet done (the bus word was missed)
    if subs in ('none', 'pictures'):
        out['deaf'] = cannot_listen(chat)               # why her ears are no help either: the board says it
    if st.get('armed') and not here:
        out['mode'] = st.get('mode')
        return out
    if not here:
        return out                                      # the room is not keeping her clock: she is not here
    cfg = _cfg()
    with _lock:
        if w['gap'] is None:
            w['gap'] = _gap(cfg)
        _settle(w, st, cfg)
        free = not w['busy'] and not st.get('running')
        due = (free and not w['sent'] and not st.get('paused')
               and ((ended and not w['credits']) or (playing and w['played'] >= w['gap'])))
        # a showing still waiting for its turn (the chat was busy, her ⏸ is on): kept fresh, so
        # the turn that comes is about the film as it is then, not as it was
        again = (free and bool(w['sent']) and playing and bool(st.get('pending'))
                 and now - w['sent']['wall'] >= REFRESH_S)
        if due or again:
            w['busy'] = True
        stuck = w['fails'] >= STUCK_AFTER
    if due or again:
        def show():
            try:
                if _show(chat, k, w, cfg, st, poke=due) and due and ended:
                    w['credits'] = True
            except Exception as e:
                logger.warning(f"[MOVIE] {_label(chat)}: a showing could not be made: {e}")
            finally:
                w['busy'] = False
        try:
            _spawn(show)
        except RuntimeError:                            # no thread to be had: the next beat asks again
            w['busy'] = False
    if playing and not st.get('paused'):
        out['next_in'] = 0 if (w['sent'] or w['busy']) else max(0, round(w['gap'] - w['played']))
    if stuck:
        out['stuck'] = STUCK
    return out


def _chat_busy(chat):
    """A person's turn is in flight on the session: her own line waits for it."""
    try:
        from core.api_fastapi import get_system
        return bool(get_system().llm_chat.session_manager.is_streaming(chat))
    except Exception:
        return False


def _settle(w, st, cfg):
    """Under _lock. What became of the last showing, by the room's own clock
    (its count of her turns and whether the moment is still pending), and
    whether someone spoke in between (her clock starts again after any turn)."""
    sent = w['sent']
    if sent:
        if st.get('running'):
            return                                      # her turn on it is in flight
        if int(st.get('fired') or 0) > sent['fired']:
            if sent.get('jumps', 0) == w.get('jumps', 0):
                w['mark'], w['floor'] = sent['hi'], -1.0     # she took it: she has read the film up to there
            else:
                # the person moved to another place AFTER that showing was made: what she took was the
                # old place. The landing stays the start of what she is shown next (it used to be
                # wiped here, and her next showing was every line of the ten minutes skipped over).
                w['mark'] = min(sent['hi'], w['floor']) if w['floor'] >= 0 else sent['hi']
            if sent.get('jump') is not None and sent.get('jump') == w.get('jump'):
                w['jump'] = w['jump_by'] = None          # she has been told of the skip: once
            moved = sent.get('jumps', 0) != w.get('jumps', 0)
            # after a move she has not been shown yet: the shortest gap, as the move itself set it
            w['sent'], w['played'], w['gap'], w['fails'] = None, 0.0, (_gap_min(cfg) if moved else _gap(cfg)), 0
        elif not st.get('pending'):
            # the moment is gone and no turn of hers came of it (it failed, or the room's clock
            # was made anew): those lines go to her again (twice is better than never). A turn that
            # keeps failing (a model that is down, a chat its window cannot hold) is asked for less
            # and less often: every try leaves its lines in the chat and a message over the film.
            w['fails'] += 1
            wait = min(RETRY_S * 2 ** (w['fails'] - 1), RETRY_MAX_S)
            w['sent'], w['played'] = None, max(0.0, w['gap'] - wait)
        w['last_at'] = st.get('last_at')
        return
    last = st.get('last_at')
    if last != w['last_at']:
        if last:
            w['played'], w['gap'] = 0.0, _gap(cfg)       # someone spoke and she answered: a fresh gap from here
        w['last_at'] = last


def _show(chat, k, w, cfg, st, poke=True):
    """Show her the film as it is now; `poke` asks the room's clock for her
    turn (False = a showing already asked for, made fresh). True when shown."""
    from core import cadence, perception
    if poke and _chat_busy(chat):
        return False
    snap = dict(w)                                      # one moment: a beat may move `w` while the picture is made
    frames, got = _frames(snap, cfg) if _wants_frames(chat) else ([], [])
    if said_of(chat, snap['film'])[1] == 'heard':
        # by ear: what the stretch she is asked about holds must be heard before her words are made
        t = snap.get('t') or 0
        ears.catch_up(snap['film'], _from(t, snap.get('mark', -1.0), snap.get('floor', -1.0)), t, gate=_gate(chat))
    text = _scene(snap, got if frames else [], cfg, chat)
    with _lock:
        if _watch.get(k) is not w:
            return False                                # the film was closed while the picture was made
        if w.get('jumps', 0) != snap.get('jumps', 0):
            return False                                # the person moved while it was made: it is of the old place
    if _status(chat).get('running') or (poke and _chat_busy(chat)):
        # someone began to speak meanwhile: not a line right after theirs. And a turn of HERS that began
        # meanwhile has taken what was on the table: a newer showing laid down now would be marked as read.
        return False
    perception.deposit(chat, frames=frames, text=text, source='movie-night')
    # `jump`: the skip this showing tells her of. It is forgotten when she TAKES the showing (_settle), not
    # here: a showing made fresh while it waits is laid over this one, and must still say it.
    if poke:
        cadence.poke(chat, force=True)
        w['sent'] = {'hi': snap['t'], 'fired': int(st.get('fired') or 0), 'wall': _now(),
                     'jumps': snap.get('jumps', 0), 'jump': snap.get('jump')}
    elif w['sent']:
        w['sent'].update(hi=snap['t'], wall=_now(), jumps=snap.get('jumps', 0), jump=snap.get('jump'))
    if w['sent'] and w.get('jumps', 0) != snap.get('jumps', 0):
        w['sent']['wall'] = 0.0                         # the person moved in that last instant: made anew on the next beat
    logger.info(f"[MOVIE] {_label(chat)}: shown {snap['film']['title']} at {eyes.clock(snap['t'])} "
                f"({len(got) if frames else 0} frame(s), {len(text)} chars{'' if poke else ', made fresh'})")
    return True


def _wants_frames(chat):
    try:
        import gameroom_core as gc
        return gc.effective_for_chat(chat).get('send_frames') is not False
    except Exception:
        return True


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
        if not _ours(chat):
            return None                                 # the name is another chat's now
        cues, state = said_of(chat, w['film'])         # by ear: what is heard so far (a typed turn never waits for it)
        head = _head(w, _now())
        said_lines = dialogue(cues, state, w['t'], w['mark'], w['floor'], GHOST_CAP)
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


def look(chat):
    """The sheet for this moment, [{data, media_type}], for a turn the person
    speaks: what the last stretch of the film looked like."""
    with _lock:
        w = _watch.get(_key(chat))
    if not w or not w.get('film') or not _wants_frames(chat):
        return []
    return _frames(w, _cfg())[0]


def forget(chat=None):
    with _lock:
        if chat is None:
            _watch.clear()
            _cues.clear()
        else:
            _watch.pop(_key(chat), None)
