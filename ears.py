# ears.py - her ears, for a film with no subtitles she can read.
#
# Half of all films come with none: no file beside them, no text track inside
# (a Blu-ray's own are pictures). She then watched blind. Now the film's own
# sound is put through Sapphire's speech-to-text engine (the one the wake word
# and the mic use: core/stt, whatever is set there) and what it makes out is
# kept as cues, the same shape as subtitles, so everything downstream (the
# dialogue since her last line) reads them as it reads a subtitle file.
#
# It follows the film: a little ahead of where the film is, a stretch at a
# time, on a thread of its own. A showing waits a short while for the last
# seconds when it is not there yet, then goes without. What was heard is kept
# beside the copies' cache, so a second evening with the film hears nothing
# twice.
#
# The engine is one for the whole app and takes one job at a time, so the
# stretches are short (STRETCH_S): the wake word waits for one stretch at most.
# And whole: a new stretch is begun when STRETCH_S of film is unheard, or the
# film is about to reach what is unheard. (It used to begin one at every beat:
# five-second clips, cut mid-word, each with half a second of the last.)
#
# Who may be listened for: the session's own privacy is asked of the app's one
# gate (core/voice_privacy.stt_gate_reason: a private session never sends a
# film's sound to a cloud engine), and the game's own setting says whether an
# engine that is not on this machine may be used at all (a cloud engine is
# paid for by the minute, and a film is two hours of them). It is asked AGAIN
# the moment before each stretch is handed to the engine (`gate`, as core's
# own hearing lanes do: voice_privacy.transcribe_for): a thread hears for
# minutes after the beat that started it, and a session made private or an
# engine switched to a cloud one meanwhile must stop it at the next stretch.
import logging
import os
import tempfile
import threading
import time

import eyes

logger = logging.getLogger('movie-night')

STRETCH_S = 30              # seconds of film one job hears
AHEAD_S = 90                # how far past the film's place it keeps heard
BACK_S = 95                 # after a jump: how far behind the film it starts (watch.WINDOW_S and a bit)
QUIET = 0.6                 # a segment the engine itself calls "no speech" above this is dropped
WAIT_S = 25                 # the longest a showing waits for its last stretch
RETRY_S = 60                # after an engine failure: not asked again for this long
SOON_S = 20                 # unheard film this close ahead of the film is heard now, however little of it there is

_lock = threading.Lock()
_films = {}                 # film key -> {'cues': [...], 'done': [[a, b], ...], 'busy': bool, 'again': 0.0, 'why': ''}


def _film(key):
    with _lock:
        f = _films.get(key)
        if f is None:
            kept = eyes.heard_kept(key) or {}
            f = _films[key] = {'cues': list(kept.get('cues') or []), 'done': [list(r) for r in kept.get('done') or []],
                               'busy': False, 'again': 0.0, 'why': ''}
            if len(_films) > 12:
                for old in [k for k, v in _films.items() if k != key and not v['busy']][:6]:
                    _films.pop(old, None)
            _sweep()
        return f


def _sweep():
    """A stretch's WAV is removed when it has been heard. One left by a hard
    stop (the console closed mid-stretch) is nobody's: gone after an hour."""
    try:
        old = time.time() - 3600
        for f in eyes.scratch_dir().glob('mn-ear-*.wav'):
            if f.stat().st_mtime < old:
                f.unlink()
    except OSError:
        pass


def can_listen(chat_settings, cfg):
    """'' when this session's film may be heard, else why not, in words for
    the person: the setting, the engine, the session's privacy."""
    mode = str((cfg or {}).get('listen') or 'local')
    if mode == 'off':
        return 'listening is switched off in this game\'s settings (the gear: "A film with no subtitles")'
    try:
        from core.api_fastapi import get_system
        from core.stt.utils import can_transcribe
        from core.stt.providers import stt_registry
        from core import voice_privacy
        ok, why = can_transcribe(get_system().whisper_client)
        if not ok:
            return 'speech-to-text is off or not ready (Settings > STT)'
        key = stt_registry.get_active_key()
        stt_registry.get_all()
        entry = stt_registry.get_entry(key) or {}
        # "on this machine" = the engine's kind is local AND it is not pointed at a far server
        local = bool(entry.get('is_local')) and not voice_privacy.far_servers(entry)
        if not local and mode != 'any':
            return ('the speech-to-text engine set in Settings > STT is not on this machine, and a film is two hours '
                    'of sound: allow it in this game\'s settings (the gear: "A film with no subtitles")')
        refused = voice_privacy.stt_gate_reason(chat_settings or {})
        if refused:
            return 'this session is private and the speech-to-text engine is not on this machine'
    except Exception as e:
        logger.info(f"[MOVIE] whether the film can be heard could not be checked: {type(e).__name__}: {e}")
        return 'speech-to-text could not be checked'
    return ''


def heard(key):
    """The cues heard of this film so far, in time order."""
    f = _film(key)
    with _lock:
        return list(f['cues'])


def unheard(key, lo, t):
    """Of [lo, t] of this film: '' = all of it is heard; 'behind' = some of it is still to be heard (the
    thread is at it, or will be at the next beat); else why it could not be heard, in the engine's own
    words, for as long as it is not tried again."""
    f = _film(key)
    with _lock:
        gaps = _missing(f['done'], max(0.0, lo), t)
        why = f['why'] if time.time() < f['again'] else ''
    return '' if not gaps else (why or 'behind')


def trouble(key):
    """Why the last stretch tried could not be heard, while it is not tried again; '' = no trouble."""
    f = _film(key)
    with _lock:
        return f['why'] if time.time() < f['again'] else ''


def _missing(done, a, b):
    """The parts of [a, b] no finished stretch covers, in order."""
    out, at = [], a
    for lo, hi in sorted(done):
        if hi <= at:
            continue
        if lo >= b:
            break
        if lo > at:
            out.append((at, min(lo, b)))
        at = max(at, hi)
        if at >= b:
            break
    if at < b:
        out.append((at, b))
    return [(x, y) for x, y in out if y - x >= 1.0]


def _merge(done):
    out = []
    for lo, hi in sorted(done):
        if out and lo <= out[-1][1] + 0.5:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


# What whisper writes over music and silence, from the video captions it was
# trained on. Not the app's own list (core/stt/hallucination.py): that one is
# for a microphone, and drops "Thank you.", "Goodbye." and "I'm sorry.",
# which in a film are lines somebody says.
_CANNED = ('thanks for watching', 'thank you for watching', 'subtitles by', 'subtitled by', 'captions by',
           'transcribed by', 'amara.org', 'please subscribe', 'like and subscribe')


def _canned(text):
    low = text.lower().strip(' .!♪[]()')
    return not low or low in ('music', 'applause', 'laughter', 'silence') or any(c in low for c in _CANNED)


def _transcribe(path):
    """[(start, end, text)] of a WAV, from the app's speech-to-text engine."""
    from core.api_fastapi import get_system
    out = []
    for s in get_system().whisper_client.transcribe_segments(path, vad_filter=True) or []:
        text = ' '.join(str(getattr(s, 'text', '') or '').split())
        start, end = getattr(s, 'start', None), getattr(s, 'end', None)
        # a canned phrase is looked for in a SEGMENT (a line). An engine with no times answers one block for
        # the whole stretch: a block is dropped only when the phrase is about all there is of it
        canned = _canned(text) if start is not None or len(text) < 60 else False
        if not text or float(getattr(s, 'no_speech_prob', 0) or 0) > QUIET or canned:
            continue
        # an engine that gives the words of a stretch with no times (every one but faster-whisper):
        # None here, and the line is placed at the END of its stretch (_hear), never before it is said
        out.append((None if start is None else float(start), None if end is None else float(end), text))
    return out


def _hear(film, a, b, gate=None):
    """Hear [a, b] of the film now, on this thread. True when it is done.
    `gate()` = '' when the film may still be listened to for its session, asked
    the moment before its sound is handed to the engine; refused, nothing is
    sent and nothing is marked heard."""
    key, f = film['key'], _film(film['key'])
    path = None
    try:
        fd, path = tempfile.mkstemp(suffix='.wav', prefix='mn-ear-', dir=str(eyes.scratch_dir()))
        os.close(fd)
        first, secs = eyes.audio_wav(film['src'], a, b, path)
        if secs >= 0.5:
            why = gate() if gate is not None else ''
            if why:
                with _lock:
                    f['again'], f['why'] = time.time() + 10, str(why)[:200]
                return False
            got = _transcribe(path)
        else:
            got = []
    except Exception as e:
        with _lock:
            f['again'], f['why'] = time.time() + RETRY_S, f'{type(e).__name__}: {e}'[:200]
        logger.info(f"[MOVIE] {film['name']}: {eyes.clock(a)} to {eyes.clock(b)} could not be heard (tried again in a while): {e}")
        return False
    finally:
        try:
            if path:
                os.unlink(path)
        except OSError:
            pass
    with _lock:
        for s, e, text in got:
            if s is None:                              # no times from this engine: the stretch's words, once the film has passed it
                f['cues'].append({'start': max(0.0, b - 1.0), 'end': b, 'text': text})
                continue
            start = first + s
            if a - 0.25 <= start < b + 0.25:
                f['cues'].append({'start': max(0.0, start), 'end': max(start, first + (e if e is not None and e > s else s + 3.0)), 'text': text})
        f['cues'].sort(key=lambda c: c['start'])
        f['done'] = _merge(f['done'] + [[a, b]])
        f['why'] = ''
        keep = {'cues': list(f['cues']), 'done': [list(r) for r in f['done']]}
    eyes.keep_heard(key, keep)
    return True


def _due(gaps, t, end):
    """Is there a stretch worth beginning now? A whole STRETCH_S of unheard
    film, unheard film the film is about to reach, or the film's last bit."""
    return any(hi - lo >= STRETCH_S or lo <= t + SOON_S or (end and hi >= end - 0.5) for lo, hi in gaps)


def _work(film, upto, started_at, gate=None, t=0.0, end=0.0):
    f = _film(film['key'])
    try:
        while True:
            with _lock:
                gaps = _missing(f['done'], started_at, upto)
            if not gaps or time.time() < f['again'] or not _due(gaps, t, end):
                return
            a = gaps[0][0]
            if not _hear(film, a, min(gaps[0][1], a + STRETCH_S), gate):
                return
    finally:
        with _lock:
            f['busy'] = False


def follow(film, t, dur=0.0, spawn=None, gate=None, floor=-1.0):
    """The film is at `t`: keep it heard from a little behind to AHEAD_S past
    it. Called on every beat; starts at most one thread per film, and only
    when there is a whole stretch to hear (or the film is nearly at what is
    not). `floor`: where the person landed after a skip; nothing behind it is
    film anyone watched."""
    f = _film(film['key'])
    lo, hi = max(0.0, t - BACK_S, floor if floor <= t else 0.0), t + AHEAD_S
    end = dur if dur and dur > 0 else 0.0
    if end:
        hi = min(hi, end)
    with _lock:
        if f['busy'] or time.time() < f['again'] or not _due(_missing(f['done'], lo, hi), t, end):
            return False
        f['busy'] = True
    try:
        (spawn or _spawn)(lambda: _work(film, hi, lo, gate, t, end))
    except Exception:
        with _lock:
            f['busy'] = False                           # no thread to be had: the next beat asks again
        return False
    return True


def _spawn(fn):
    threading.Thread(target=fn, daemon=True, name='movie-ears').start()


def catch_up(film, lo, t, wait=WAIT_S, gate=None):
    """A showing is about to be made for [lo, t]: what is missing of it is
    heard now, by the thread that follows the film when one is at it, else
    here. At most `wait` seconds; True when all of it is heard."""
    f = _film(film['key'])
    lo = max(0.0, lo)
    end = time.time() + wait
    while time.time() < end:
        with _lock:
            gaps = _missing(f['done'], lo, t)
            busy, held = f['busy'], time.time() < f['again']
            if gaps and not busy and not held:
                f['busy'] = True
        if not gaps:
            return True
        if held:
            return False
        if busy:
            time.sleep(0.5)
            continue
        try:
            a = gaps[-1][0] if gaps[-1][1] - gaps[-1][0] <= STRETCH_S else max(gaps[-1][0], gaps[-1][1] - STRETCH_S)
            ok = _hear(film, a, gaps[-1][1], gate)      # the newest stretch first: it is what she is asked about
        finally:
            with _lock:
                f['busy'] = False
        if not ok:
            return False
    return False


def forget_source(sid):
    """A source was taken off the shelf: what was heard of its films is not
    held in memory either (a thread still hearing one writes nothing more:
    its film is gone from _films, and the next beat finds no such film)."""
    with _lock:
        for key in [k for k in _films if eyes.source_of(k) == sid]:
            _films.pop(key, None)


def forget(key=None):
    with _lock:
        if key is None:
            _films.clear()
        else:
            _films.pop(key, None)
