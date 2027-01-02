"""Her ears (ears.py) and the order her dialogue is looked for in (watch.cues_of,
watch.said_of). Krem, 2026-12-29: half of all films come with no subtitles.

- The order: a file a person gave for that one film, a text track inside the
  file, a file beside it; only then her ears ('heard'), and only where the
  session may listen.
- Her ears: the film's own sound a stretch at a time through the app's
  speech-to-text engine, kept as cues in film time; what was heard is kept and
  not heard twice; a stretch the engine calls silence, or a known whisper
  hallucination, is no line; an engine that fails is left alone for a while.
- Who may listen: not with the setting off; not with an engine that is not on
  this machine unless the setting allows it; never for a private session then.
- ASS / SSA files are read; a misnamed file is read by what it is.
"""
import sys
import types
from types import SimpleNamespace

import pytest

import ears
import eyes
import movie_files as films
import watch

from conftest import make_film


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(eyes, 'CACHE', str(tmp_path / 'cache'))
    ears.forget()
    watch._cues.clear()
    watch._may.clear()
    yield
    ears.forget()
    watch._cues.clear()
    watch._may.clear()


class Engine:
    """Stands in for system.whisper_client: says one line per second of sound it is given."""
    def __init__(self):
        self.asked, self.fail = [], False

    def transcribe_segments(self, path, **params):
        import wave
        with wave.open(path) as w:
            secs = w.getnframes() / w.getframerate()
            assert w.getframerate() == 16000 and w.getnchannels() == 1
        self.asked.append(round(secs))
        if self.fail:
            raise RuntimeError('the engine is down')
        return [SimpleNamespace(start=1.0, end=2.5, text='  Nobody   move. ', no_speech_prob=0.1),
                SimpleNamespace(start=4.0, end=5.0, text='Thank you for watching!', no_speech_prob=0.1),
                SimpleNamespace(start=5.2, end=5.8, text='[Music]', no_speech_prob=0.1),
                SimpleNamespace(start=6.0, end=7.0, text='static', no_speech_prob=0.95),
                SimpleNamespace(start=8.0, end=9.0, text='Then why are we still driving?', no_speech_prob=0.2)]


@pytest.fixture
def engine(monkeypatch):
    e = Engine()
    app = types.ModuleType('core.api_fastapi')
    app.get_system = lambda: SimpleNamespace(whisper_client=e)
    monkeypatch.setitem(sys.modules, 'core.api_fastapi', app)
    return e


@pytest.fixture
def film(tmp_path):
    p = tmp_path / 'Talkie (1978).mkv'
    make_film(p, seconds=40, sound='ac3')
    return {'key': f'talkie|{p.stat().st_size}', 'name': p.name, 'src': str(p), 'fs': films.Local(tmp_path), 'rel': p.name}


def test_the_films_own_sound_comes_out_as_a_wav_a_speech_engine_reads(film, tmp_path):
    import wave
    first, secs = eyes.audio_wav(film['src'], 10, 20, tmp_path / 'ear.wav')
    with wave.open(str(tmp_path / 'ear.wav')) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert abs(w.getnframes() / 16000 - secs) < 0.01
    assert 9.0 <= first <= 10.1 and 9.5 <= secs <= 11.5


def test_a_stretch_is_heard_once_in_film_time_and_kept(film, engine):
    assert ears.heard(film['key']) == []
    assert ears.catch_up(film, 10, 30, wait=20) is True
    cues = ears.heard(film['key'])
    assert [c['text'] for c in cues] == ['Nobody move.', 'Then why are we still driving?']       # silence and caption-credit lines are no lines
    assert not ears._canned('Thank you.') and not ears._canned("I'm sorry.") and not ears._canned('Goodbye.')   # in a film, somebody says those
    assert 10.5 <= cues[0]['start'] <= 11.6 and cues[0]['end'] > cues[0]['start']                # film time, not the WAV's
    asked = list(engine.asked)
    assert ears.catch_up(film, 12, 28, wait=5) is True and engine.asked == asked                 # heard already: not asked again
    ears.forget()                                                                                # a restart: read back from the cache
    assert [c['text'] for c in ears.heard(film['key'])] == ['Nobody move.', 'Then why are we still driving?']
    assert ears.catch_up(film, 10, 30, wait=5) is True and engine.asked == asked


def test_it_follows_the_film_a_stretch_at_a_time_on_one_thread(film, engine):
    ran = []
    assert ears.follow(film, 5, dur=40, spawn=ran.append) is True
    assert ears.follow(film, 6, dur=40, spawn=ran.append) is False       # one at it already
    ran[0]()                                                             # the thread's work, here
    assert all(secs <= ears.STRETCH_S + 2 for secs in engine.asked) and len(engine.asked) >= 2   # short stretches: the wake word waits for one
    done = ears._film(film['key'])['done']
    assert done[0][0] == 0.0 and done[-1][1] == 40                       # from a little behind to the film's end
    assert ears.follow(film, 7, dur=40, spawn=ran.append) is False       # nothing missing: no thread


def test_an_engine_that_fails_is_left_alone_for_a_while(film, engine):
    engine.fail = True
    assert ears.catch_up(film, 10, 30, wait=5) is False and len(engine.asked) == 1
    assert ears.catch_up(film, 10, 30, wait=5) is False and len(engine.asked) == 1               # not hammered
    assert ears.follow(film, 20, dur=40, spawn=lambda fn: fn()) is False
    assert ears.heard(film['key']) == []


def test_the_missing_parts_of_a_stretch():
    assert ears._missing([], 10, 40) == [(10, 40)]
    assert ears._missing([[0, 15], [20, 30]], 10, 40) == [(15, 20), (30, 40)]
    assert ears._missing([[0, 50]], 10, 40) == []
    assert ears._merge([[20, 30], [0, 10], [10, 20.2]]) == [[0, 30]]


def _registry(monkeypatch, key, local):
    reg = SimpleNamespace(get_active_key=lambda: key, get_all=lambda: {},
                          get_entry=lambda k: {'is_local': local}, get_keys=lambda: [key])
    import core.stt.providers as providers
    import core.stt.utils as utils
    monkeypatch.setattr(providers, 'stt_registry', reg)
    monkeypatch.setattr(utils, 'can_transcribe', lambda client: (True, ''))


def test_who_may_be_listened_for(engine, monkeypatch):
    _registry(monkeypatch, 'faster_whisper', True)
    assert ears.can_listen({}, {}) == '' and ears.can_listen({'private_chat': True}, {'listen': 'local'}) == ''
    assert 'switched off' in ears.can_listen({}, {'listen': 'off'})
    _registry(monkeypatch, 'cloud_whisper', False)
    assert 'not on this machine' in ears.can_listen({}, {})                      # a paid engine is not used unasked
    assert ears.can_listen({}, {'listen': 'any'}) == ''
    assert 'private' in ears.can_listen({'private_chat': True}, {'listen': 'any'})   # never a private session's film to a cloud
    import core.stt.utils as utils
    monkeypatch.setattr(utils, 'can_transcribe', lambda client: (False, 'Speech-to-text is disabled'))
    assert 'Settings > STT' in ears.can_listen({}, {'listen': 'any'})


ASS = """[Script Info]
Title: x
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:14.00,0:00:16.50,Default,,0,0,0,,{\\i1}Then why{\\i0} are we still driving?
Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,Nobody move,\\Nuntil I say so.
Dialogue: 0,0:00:20.00,0:00:21.00,Default,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}
Comment: 0,0:00:30.00,0:00:31.00,Default,,0,0,0,,not a line
"""
SRT = "1\n00:00:02,000 --> 00:00:04,000\nFrom the file beside it.\n"


def test_ass_files_are_read_and_a_misnamed_file_is_read_by_what_it_is():
    cues = films.parse_ass(ASS)
    assert [(c['start'], c['end'], c['text']) for c in cues] == [
        (2.0, 4.0, 'Nobody move, until I say so.'), (14.0, 16.5, 'Then why are we still driving?')]
    assert films.parse_any('film.srt', ASS) == cues                      # an .srt that is really ASS
    assert films.parse_any('film.ass', SRT)[0]['text'] == 'From the file beside it.'
    assert films.parse_any('x.txt', 'no timing here') == []
    assert '.ass' in films.SUB_EXTS and '.ssa' in films.SUB_EXTS


def test_the_order_given_then_inside_then_beside_then_her_ears(film, engine, monkeypatch, tmp_path):
    _registry(monkeypatch, 'faster_whisper', True)
    monkeypatch.setattr(watch, '_cfg', lambda: {})
    monkeypatch.setattr(watch, '_key', lambda chat: (None, chat))
    chat = 'night'
    # nothing written for it: her ears, when this session may listen
    assert watch.cues_of(film) == (None, 'none')
    assert watch.said_of(chat, film) == ([], 'heard') and watch.said_of('', film) == (None, 'none')
    monkeypatch.setattr(watch, '_cfg', lambda: {'listen': 'off'})
    watch._may.clear()
    assert watch.said_of(chat, film) == (None, 'none') and 'switched off' in watch.cannot_listen(chat)
    # a file beside it
    (tmp_path / 'Talkie (1978).srt').write_text(SRT)
    watch.forget_cues(film['key'])
    cues, state = watch.said_of(chat, film)
    assert state == 'file' and cues[0]['text'] == 'From the file beside it.'
    # a text track inside wins over the file beside it (it stands in until the track is read)
    inside = [{'start': 1.0, 'end': 2.0, 'text': 'From inside the file.'}]
    monkeypatch.setattr(eyes, 'probe', lambda src: {'subs': [{'index': 3, 'text': True, 'lang': 'eng', 'forced': False}]})
    monkeypatch.setattr(eyes, 'embedded_cues', lambda src, index: inside)
    watch.forget_cues(film['key'])
    assert watch.cues_of(film)[1] == 'file'                               # standing in
    for _ in range(100):
        if watch.cues_of(film)[1] == 'inside':
            break
        import time
        time.sleep(0.02)
    assert watch.cues_of(film) == (inside, 'inside')
    # a file a person gave for this one film wins over both
    given = films.parse_any('mine.ass', ASS)
    assert eyes.keep_given(film['key'], 'mine.ass', given)
    watch.forget_cues(film['key'])
    assert watch.cues_of(film) == (given, 'given') and eyes.given_kept(film['key'])['name'] == 'mine.ass'
    assert eyes.drop_given(film['key'])
    watch.forget_cues(film['key'])
    assert watch.cues_of(film)[1] == 'inside'                             # taken back: the film's own again (kept from the read)


def test_she_is_told_when_the_lines_were_heard_not_read():
    cues = [{'start': 100.0, 'end': 102.0, 'text': 'Nobody move.'}]
    said = watch.dialogue(cues, 'heard', 110.0, 90.0, -1.0, 2000)
    assert 'heard by ear, not read' in said and 'Nobody move.' in said
    assert 'by ear' in watch.dialogue([], 'heard', 110.0, 90.0, -1.0, 2000)
    assert 'by ear' in watch.dialogue(cues, 'heard', 300.0, 250.0, -1.0, 2000)      # nothing in this stretch
    assert 'by ear' not in watch.dialogue(cues, 'file', 110.0, 90.0, -1.0, 2000)


def test_a_stretch_is_whole_never_a_clip_per_beat():
    """The film moves five seconds a beat. A thread per beat was a five-second
    clip per beat, cut mid-word: a stretch begins when there is a whole one."""
    assert ears._due([(100.0, 105.0)], 10, 0) is False                   # five seconds, a minute and a half ahead: not yet
    assert ears._due([(100.0, 100.0 + ears.STRETCH_S)], 10, 0) is True   # a whole stretch
    assert ears._due([(25.0, 30.0)], 10, 0) is True                      # the film is nearly there
    assert ears._due([(395.0, 400.0)], 10, 400) is True                  # the film's last seconds
    assert ears._due([], 10, 400) is False


def test_the_session_is_asked_again_before_each_stretch_is_handed_over(film, engine):
    """A thread hears for minutes after the beat that began it. The session is
    made private meanwhile: nothing more is sent, nothing is marked heard."""
    assert ears.catch_up(film, 10, 30, wait=5, gate=lambda: 'this session is private') is False
    assert engine.asked == [] and ears._film(film['key'])['done'] == [] and ears.heard(film['key']) == []
    ears._film(film['key'])['again'] = 0
    assert ears.catch_up(film, 10, 30, wait=20, gate=lambda: '') is True and engine.asked
    ran, say = [], iter(['', 'now it is private'])
    ears.forget()
    assert ears.follow(film, 5, dur=40, spawn=ran.append, gate=lambda: next(say)) is True
    asked = len(engine.asked)
    ran[0]()
    assert len(engine.asked) == asked + 1                                # the first stretch went, the second was refused


def test_an_engine_that_gives_no_times_puts_its_words_at_the_end_of_the_stretch(film, engine):
    """Every engine but faster-whisper answers one block with no times. Its
    words were placed at the START of the stretch: lines shown before they are said."""
    engine.transcribe_segments = lambda path, **k: [SimpleNamespace(text='All of it at once.', no_speech_prob=0.0)]
    assert ears.catch_up(film, 10, 30, wait=20) is True
    cue = ears.heard(film['key'])[0]
    assert cue['text'] == 'All of it at once.' and 28.5 <= cue['start'] <= 30 and cue['end'] == pytest.approx(30)


def test_a_local_engine_pointed_at_a_far_server_is_not_on_this_machine(engine, monkeypatch):
    _registry(monkeypatch, 'whisper_server', True)
    import core.stt.providers as providers
    far = SimpleNamespace(servers=lambda: ['https://stt.example.com/v1'])
    monkeypatch.setattr(providers.stt_registry, 'get_entry', lambda k: {'is_local': True, 'class': far})
    assert 'not on this machine' in ears.can_listen({}, {})
    near = SimpleNamespace(servers=lambda: ['http://127.0.0.1:9000'])
    monkeypatch.setattr(providers.stt_registry, 'get_entry', lambda k: {'is_local': True, 'class': near})
    assert ears.can_listen({}, {}) == ''


def test_a_stretch_starts_where_it_was_asked_to(film, tmp_path):
    """Half a second of the stretch before rode in with each one: words twice."""
    first, secs = eyes.audio_wav(film['src'], 10, 20, str(tmp_path / 'a.wav'))
    assert 9.9 <= first <= 10.05 and 9.9 <= secs <= 10.15


def test_a_wav_left_by_a_hard_stop_is_swept(tmp_path):
    import os
    d = eyes.scratch_dir()
    old, new = d / 'mn-ear-old.wav', d / 'mn-ear-new.wav'
    old.write_bytes(b'x')
    new.write_bytes(b'x')
    os.utime(old, (1, 1))
    ears._sweep()
    assert not old.exists() and new.exists()


def test_a_canned_phrase_somewhere_in_a_whole_stretch_does_not_drop_the_stretch(film, engine):
    """An engine with no times answers one block for thirty seconds. "Thanks
    for watching" somewhere in it dropped every line of the stretch."""
    block = 'Nobody move until I say so. Thanks for watching the door, Ray. Then why are we still driving?'
    engine.transcribe_segments = lambda path, **k: [SimpleNamespace(text=block, no_speech_prob=0.0)]
    assert ears.catch_up(film, 10, 30, wait=20) is True and ears.heard(film['key'])[0]['text'] == block
    engine.transcribe_segments = lambda path, **k: [SimpleNamespace(text='Thanks for watching!', no_speech_prob=0.0)]
    assert ears.catch_up(film, 31, 39, wait=20) is True and len(ears.heard(film['key'])) == 1     # the phrase alone: still dropped


def test_by_ear_she_is_told_which_it_is_nothing_said_not_heard_yet_or_not_hearable():
    """Krem, 2027-01-01: "she got the transcript only when cadence fired, not when I spoke to her." Her own
    line waits for the stretch to be heard and a person's turn never does; and a turn right after her own
    line has nothing new in it. Both were told to her as "Nothing made out in this stretch"."""
    cues = [{'start': 100.0, 'end': 102.0, 'text': 'Nobody move.'}]
    nothing_new = watch.dialogue(cues, 'heard', 300.0, 250.0, -1.0, 2000)
    assert nothing_new.startswith('No dialogue since your last line.') and 'by ear' in nothing_new
    assert 'Nothing made out' not in nothing_new
    behind = watch.dialogue(cues, 'heard', 300.0, 250.0, -1.0, 2000, ear='behind')
    assert 'still being listened to: no words for it yet' in behind and 'No dialogue' not in behind
    failed = watch.dialogue([], 'heard', 300.0, 250.0, -1.0, 2000, ear='RuntimeError: the engine is down')
    assert 'could not be heard just now (RuntimeError: the engine is down)' in failed
    some = watch.dialogue(cues, 'heard', 110.0, 90.0, -1.0, 2000, ear='behind')
    assert 'Nobody move.' in some and some.endswith('(The newest seconds: this stretch is still being listened to: no words for it yet.)')
    assert 'Nothing made out' in watch.dialogue([], 'heard', 110.0, 90.0, -1.0, 2000)       # all of it heard, and no word in it
    assert watch.dialogue(cues, 'file', 300.0, 250.0, -1.0, 2000, ear='behind') == 'No dialogue since your last line.'


def test_what_is_not_heard_of_a_stretch_is_known_and_why(film, engine):
    key = film['key']
    assert ears.unheard(key, 0, 30) == 'behind' and ears.trouble(key) == ''
    assert ears.catch_up(film, 0, 30, wait=5) is True
    assert ears.unheard(key, 0, 30) == '' and ears.unheard(key, 0, 39) == 'behind'
    engine.fail = True
    assert ears.catch_up(film, 30, 39, wait=5) is False
    assert ears.unheard(key, 0, 39) == 'RuntimeError: the engine is down' == ears.trouble(key)
    assert ears.unheard(key, 0, 30) == ''                       # what was heard stays heard


def test_a_persons_turn_is_told_the_stretch_is_not_heard_yet_not_that_nothing_was_made_out(film, engine, monkeypatch):
    monkeypatch.setattr(watch, 'cannot_listen', lambda chat: '')
    monkeypatch.setattr(watch, '_ours', lambda chat: True)
    k = watch._key('couch')
    w = watch._fresh('vid')
    w.update(film=dict(film, title='Talkie (1978)'), t=20.0, dur=40.0, seen=watch._now(), mark=-1.0, floor=-1.0)
    monkeypatch.setitem(watch._watch, k, w)
    said = watch.ghost('couch', 'what did he just say?')
    assert 'still being listened to: no words for it yet' in said and 'Nothing made out' not in said
    ears.catch_up(film, 0, 20, wait=5)
    assert 'Nobody move.' in watch.ghost('couch', 'what did he just say?')


def test_the_sound_is_found_by_the_files_own_index_not_the_sound_tracks():
    """A Matroska file indexes its picture only. Asked for a place on the SOUND track it read the file from
    its start to get there (842 MB for one stretch late in a film): on a NAS no stretch was heard in time."""
    from pathlib import Path
    src = (Path(eyes.__file__).parent / 'eyes.py').read_text(encoding='utf-8')
    body = src[src.index('def audio_wav('):src.index('# ── what she is shown')]
    assert 'c.seek(max(0, int((start + zero - 2.0) * av.time_base)), backward=True, any_frame=False)' in body
    assert 'stream=s' not in body
