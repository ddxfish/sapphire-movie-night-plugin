"""The film on a board's glass: the packets the server's own player makes
(a second of the film's sound and the frames that fall in it), paced by the
film's clock, and the things asked of it. The board is a stand-in that keeps
what it was sent."""
import io
import json
import struct
import threading
import time

import pytest

import cast
import watch

from conftest import make_film

CHAT = 'mn-cast-session'


class Glass:
    """core.devices.glass, as much of it as a cast uses."""

    def __init__(self, v=2, plays=None):
        self.spec = {'w': 320, 'h': 240, 'frames': 96, 'v': v, 'plays': plays or {}, 'fps': 12, 'tells': False, 'fit': 'contain'}
        self.packets, self.cleared, self.lent_to, self.ended = [], 0, {}, 0
        self.deaf_until, self.refused, self.lost = 0.0, 0, 0
        self.got = threading.Event()

    def av_spec(self, device):
        if device != 'board':
            raise LookupError(f'{device} does not take her voice and face as one stream')
        return dict(self.spec)

    def av_packet(self, device, packet, voice=True):
        before = self.taken()
        self.packets.append(packet)
        self.got.set()
        return {'sent': before}

    def taken(self):
        """Packets the board has taken: all of them, unless a test holds it off (`deaf_until`)."""
        return 0 if time.monotonic() < self.deaf_until else len(self.packets) - self.refused

    def av_lost(self, device):
        return self.lost

    def av_clear(self, device, upstream=True):
        self.cleared += 1

    @property
    def stopper(self):
        """What core calls when it clears the stream to the board: the lease's own hook."""
        return (self.lent_to.get('board') or {}).get('on_stop')

    def av_status(self, device):
        return {'sent': self.taken()}

    def av_end(self, device):
        self.ended += 1
        return True

    def lend(self, device, who, chat=None, glance=None, on_turn=None, sound=None, on_press=None, places=None, on_stop=None):
        held = self.lent_to.get(device)
        if held and held['who'] != who:
            raise RuntimeError(f'{device} is in use by {held["who"]}')
        self.lent_to[device] = {'who': who, 'chat': chat, 'glance': glance, 'on_turn': on_turn, 'sound': sound,
                                'on_press': on_press, 'places': dict(places or {}), 'on_stop': on_stop}

    def lent(self, device):
        return self.lent_to.get(device)

    def give_back(self, device, who=None):
        return bool(self.lent_to.pop(device, None))


def read(packet):
    """(head, [frame entries], audio bytes, [jpeg bytes]) of a v2 packet."""
    n = struct.unpack('>I', packet[:4])[0]
    head = json.loads(packet[4:4 + n])
    at = 4 + n
    entries = []
    for _ in range(head['nf']):
        t, x, y, w, h, flags, size = struct.unpack('>HHHHHHI', packet[at:at + 16])
        entries.append({'t': t, 'x': x, 'y': y, 'w': w, 'h': h, 'key': bool(flags & 1), 'n': size})
        at += 16
    audio = packet[at:at + head['audio']]
    at += head['audio']
    bodies = []
    for e in entries:
        bodies.append(packet[at:at + e['n']])
        at += e['n']
    assert at == len(packet)
    return head, entries, audio, bodies


@pytest.fixture
def board(monkeypatch, tmp_path):
    g = Glass()
    monkeypatch.setattr(cast, '_glass', lambda: g)
    monkeypatch.setattr(cast, 'LEAD_S', 60.0)              # nothing waits for the film's clock: the test reads what is made
    monkeypatch.setattr(watch, '_private', lambda chat: {})         # a session that is not private (unreadable settings read as private)
    beats = []
    monkeypatch.setattr(watch, 'beat', lambda chat, body: beats.append(dict(body)) or {'ok': True})
    g.beats = beats
    yield g
    last = cast._casts.get(CHAT)
    cast.stop(CHAT)
    if last is not None:
        last.thread.join(5)                                 # its last words to the board are said before the next test's board stands in


def film(tmp_path, **kw):
    path = make_film(tmp_path / 'Night.Harbor.1983.mkv', **kw)
    return {'src': str(path), 'title': 'Night Harbor', 'name': path.name, 'key': 'k'}


def played(g, c, n=None, secs=20):
    end = time.time() + secs
    while time.time() < end and not (c.ended or c.err or (n and len(g.packets) >= n)):
        time.sleep(0.05)
    assert not c.err, c.err
    return [read(p) for p in g.packets]


def test_a_film_goes_as_a_second_of_sound_and_the_frames_within_it(board, tmp_path):
    c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=4, fps=10, sound='aac'))
    got = played(board, c)
    assert c.ended and 4 <= len(got) <= 6
    head, entries, audio, bodies = got[0]
    assert (head['v'], head['kind'], head['sr'], head['codec'], head['ms']) == (2, 'speech', 16000, 'pcm', 960)
    assert head['samples'] == 15360 and len(audio) == 30720           # 0.96 s of 16 kHz mono
    assert entries[0]['key'] and (entries[0]['w'], entries[0]['h']) == (320, 240) and entries[0]['t'] == 0
    from PIL import Image
    im = Image.open(io.BytesIO(bodies[0]))
    assert im.size == (320, 240)
    assert im.getpixel((160, 10))[0] < 12 and im.getpixel((160, 230))[0] < 12     # a 16:9 film in a 4:3 box: black above and below
    times = [e['t'] for _h, es, _a, _b in got[:3] for e in es]
    assert all(0 <= t < 960 for t in times)
    assert 36 <= c.stats['frames'] <= 41                              # ten pictures a second were looked at (a frame that barely changed is not sent)
    assert any(a.strip(b'\0') for _h, _e, a, _b in got)               # the film's own sound, not silence


def test_a_film_with_no_sound_is_paced_by_silence(board, tmp_path):
    c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=3, fps=10))
    got = played(board, c)
    assert c.ended and len(got) >= 3
    assert all(len(a) == 30720 and not a.strip(b'\0') for _h, _e, a, _b in got[:3])
    assert c.stats['frames'] >= 25


def test_it_starts_where_it_is_told_and_says_where_it_is(board, tmp_path):
    c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=8, fps=10, sound='aac'), t=5.0)
    got = played(board, c)
    assert c.ended and 3 <= len(got) <= 5                              # three seconds of film left
    assert board.beats and board.beats[0]['board'] == 'glass:board' and board.beats[0]['id'] == 'vid'
    assert board.beats[-1]['ended'] is True and board.beats[-1]['t'] == pytest.approx(8.0, abs=0.6)
    assert all(b['n'] > a['n'] for a, b in zip(board.beats, board.beats[1:]))


def test_a_pause_asked_of_it_stops_the_board_and_play_goes_on_from_there(board, tmp_path, monkeypatch):
    monkeypatch.setattr(cast, 'LEAD_S', 0.0)                           # on the film's own clock
    c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10, sound='aac'))
    played(board, c, n=2)
    assert c.do({'n': 5, 'action': 'pause'}) and c.paused
    assert c.quiet.wait(3) and board.cleared >= 1                      # the player's own thread drops what the board holds
    at, sent = c.place, len(board.packets)
    assert 0.5 < at < 6
    time.sleep(1.2)
    assert len(board.packets) <= sent + 1 and c.now_at() == at          # nothing more goes; the place holds
    assert board.beats[-1]['paused'] is True and board.beats[-1]['did'] == 5
    assert c.do({'n': 5, 'action': 'play'}) and c.paused                # the same thing asked twice is done once
    assert c.do({'n': 6, 'action': 'play'}) and not c.paused
    board.got.clear()
    assert board.got.wait(5)
    head, entries, _a, _b = read(board.packets[-1])
    assert entries and entries[0]['key']                               # the board was cleared: a whole picture first
    assert c.now_at() >= at - 0.1                                      # from the sound frame the place falls in


def test_a_seek_moves_the_film_and_the_boards_own_stop_is_a_pause(board, tmp_path, monkeypatch):
    monkeypatch.setattr(cast, 'LEAD_S', 0.0)
    c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10, sound='aac'))
    played(board, c, n=1)
    assert c.do({'n': 9, 'action': 'seek', 't': 20.0})
    time.sleep(1.0)
    assert 20.0 <= c.now_at() < 23.0 and not c.paused
    monkeypatch.setattr(c, '_listen', lambda pid: None)                    # the talk that follows a tap has its own tests
    assert board.stopper is not None and board.stopper() is True        # the board's talk button
    assert c.paused and 20.0 <= c.place < 24.0
    assert board.stopper() is False                                    # already paused: nothing of ours was going


def test_a_board_that_takes_no_stream_and_a_board_taken_are_refused(board, tmp_path):
    f = film(tmp_path, seconds=30, fps=10)
    with pytest.raises(LookupError):
        cast.start(CHAT, 'lamp', 'vid', f)
    cast.start('another-session', 'board', 'vid', f)
    try:
        with pytest.raises(RuntimeError):
            cast.start(CHAT, 'board', 'vid', f)
    finally:
        cast.stop('another-session')


def test_what_she_asks_reaches_a_board_player_at_once(board, tmp_path, monkeypatch):
    """watch.control tells a player on this machine by its hand, not over the browser's bus."""
    took = []
    watch.hand(CHAT, lambda cmd: took.append(cmd))
    try:
        watch._publish(CHAT, 'glass:board', {'n': 3, 'action': 'pause'})
        assert took == [{'n': 3, 'action': 'pause'}]
    finally:
        watch.hand(CHAT, None)
    watch._publish(CHAT, 'glass:board', {'n': 4, 'action': 'pause'})    # no hand: nothing raised, the beat carries it
    assert len(took) == 1


class TestTalkingToHerAtTheBoard:
    """One tap on the picture: the film pauses and the board listens. What was
    said is her turn, and the film goes on as that turn begins: it waited only
    for the question, and her answer is laid over its sound."""

    @pytest.fixture
    def talk(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        heard = {'answer': ('Heard: "who is the old man"', True), 'asked': [], 'said': []}
        from core.devices import engine, voice
        monkeypatch.setattr(engine, 'run', lambda dev, cap, action, value=None, owner=False:
                            (heard['asked'].append((dev, cap, action, value, owner)), heard['answer'])[1])
        monkeypatch.setattr(voice, 'spoken', lambda dev, words:
                            (heard['said'].append((dev, words)), {'ok': True, 'accepted': True, 'chat': CHAT})[1], raising=False)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=40, fps=10, sound='aac'))
        played(board, c, n=1)
        c.heard = heard
        return c

    def tap(self, board, c):
        """The board's stop, and the listen that follows it on a thread of its own, to its end."""
        assert board.stopper() is True
        end = time.time() + 5
        while time.time() < end and not c.heard['asked']:
            time.sleep(0.02)
        time.sleep(0.3)

    def test_the_board_is_lent_to_the_film_and_given_back(self, board, talk):
        held = board.lent('board')
        assert held['who'] == 'movie-night' and held['chat'] == CHAT and held['on_turn'] == talk.turn
        cast.stop(CHAT)
        talk.thread.join(5)
        assert board.lent('board') is None

    def test_a_tap_and_a_question_and_the_film_goes_on_as_her_turn_begins(self, board, talk):
        self.tap(board, talk)
        assert talk.heard['asked'] == [('board', 'mic', 'listen', cast.LISTEN, True)]
        assert talk.heard['said'] == [('board', 'who is the old man')]
        assert talk.paused and talk.hold == 'tap'                      # the question is on its way to her
        at = talk.place
        talk.turn('start')                                             # her turn begins: the film waited only for the question
        assert not talk.paused and talk.hold is None
        board.got.clear()
        assert board.got.wait(5) and talk.now_at() >= at - 0.1
        talk.turn('end')
        assert not talk.paused

    def test_her_answer_is_laid_over_the_film_that_went_on(self, board, talk):
        self.tap(board, talk)
        talk.turn('start')
        took = talk.sound(TestHerVoiceOverTheFilm.wav(1.0), 'wav')     # her first sentence, the stream perhaps still starting
        assert took == pytest.approx(1.0, abs=0.05)

    def test_a_tap_and_no_words_and_the_film_goes_on(self, board, talk):
        talk.heard['answer'] = ('Nothing was said.', True)
        self.tap(board, talk)
        assert talk.heard['said'] == [] and not talk.paused and talk.hold is None

    def test_asked_to_pause_it_stays_paused_after_her_answer(self, board, talk):
        self.tap(board, talk)
        talk.turn('start')
        assert not talk.paused
        assert talk.do({'n': 21, 'action': 'pause'}) and talk.hold == 'asked'
        talk.turn('end')
        assert talk.paused, 'she was asked to pause it: her answer ending does not start it again'

    def test_play_asked_while_she_answers_waits_for_the_end_of_her_answer(self, board, talk):
        self.tap(board, talk)
        talk.turn('start')
        talk.do({'n': 31, 'action': 'pause'})                          # "pause it" ... "no, play"
        assert talk.do({'n': 32, 'action': 'play'}) and talk.paused    # paused, the board itself says her answer: the film's sound would cut into it
        talk.turn('end')
        assert not talk.paused

    def test_her_turn_beginning_never_pauses_a_film_that_plays(self, board, talk):
        cleared = board.cleared
        talk.turn('start')
        assert not talk.paused and board.cleared == cleared
        talk.turn('end')
        assert not talk.paused

    def test_a_question_asked_while_it_was_paused_on_purpose_leaves_it_paused(self, board, talk):
        talk.do({'n': 41, 'action': 'pause'})
        talk.turn('start')
        assert talk.paused and talk.hold == 'asked'
        assert talk.sound(TestHerVoiceOverTheFilm.wav(1.0), 'wav') == 0      # the board says her answer itself
        talk.turn('end')
        assert talk.paused

    def test_a_board_that_cannot_listen_costs_only_the_tap(self, board, talk):
        talk.heard['answer'] = ('Speech-to-text is off.', False)
        self.tap(board, talk)
        assert talk.heard['said'] == [] and not talk.paused

    def test_the_word_over_the_picture_is_a_packet_with_no_sound(self, board, talk):
        n = len(board.packets)
        talk._banner('listening...')
        head, entries, audio, bodies = read(board.packets[-1])
        assert len(board.packets) == n + 1 and head['kind'] == 'idle' and head['audio'] == 0 and audio == b''
        assert entries[0]['key'] and (entries[0]['w'], entries[0]['h']) == (320, 240)

    def test_the_glance_is_the_films_own_sheet(self, board, talk, monkeypatch):
        monkeypatch.setattr(watch, 'look', lambda chat, still=None: [{'data': chat, 'still': still, 'media_type': 'image/jpeg'}])
        assert talk.glance() == [{'data': CHAT, 'still': None, 'media_type': 'image/jpeg'}]

    def test_over_a_film_someone_paused_the_glance_is_the_frame_it_stands_on(self, board, talk, monkeypatch):
        # (Krem, 2026-12-31: paused, and asked about what was on the screen; she got a sheet of small cells)
        monkeypatch.setattr(watch, 'look', lambda chat, still=None: still)
        talk.place, talk.paused, talk.hold = 71.5, True, 'asked'
        assert talk.glance() == 71.5
        monkeypatch.setitem(cast._casts, CHAT, talk)     # a line typed in the room asks by the session
        assert cast.still(CHAT) == 71.5 and cast.still('another-session') is None
        talk.hold = 'tap'                                # the pause a question makes by itself is not that
        assert talk.glance() is None
        talk.paused, talk.hold = False, None
        assert talk.glance() is None


class TestTheBoardsOwnClock:
    def test_the_film_waits_for_the_board_to_take_its_first_packet(self, board, tmp_path, monkeypatch):
        """After a stop the board holds new sound off for a moment. The film's place does not
        run on without it, and no more is sent than the board can hold."""
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        board.deaf_until = time.monotonic() + 1.5
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10, sound='aac'), t=10.0)
        time.sleep(1.0)
        assert len(board.packets) == cast.BURST and c.run['wall0'] is None
        assert c.now_at() == pytest.approx(10.0, abs=0.1)              # sent, not yet playing
        time.sleep(1.2)
        assert c.run['wall0'] is not None and 10.0 <= c.now_at() < 11.5

    def test_the_place_is_never_past_what_the_board_has_taken(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10, sound='aac'))
        played(board, c, n=2)
        run = c.run
        run['wall0'] -= 100                                            # this machine's clock says far ahead
        assert c.now_at() <= run['a0'] + run['took'] * cast.SLICE_S + 0.01
        run['wall0'] += 300                                            # ... or far behind
        assert c.now_at() >= run['a0'] + max(0, run['took'] - cast.HELD) * cast.SLICE_S - 0.01

    def test_sound_the_board_refused_is_sent_again_not_skipped(self, board, tmp_path, monkeypatch):
        """The board hears a question, or holds sound off after a stop: it answers the film's packets "stopped".
        Counted as played, those seconds were skipped (scouts 2026-12-30)."""
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        refusing = {'on': True}
        board.av_status = lambda device: {'sent': len(board.packets), 'queued': 0,
                                          'taken': 0 if refusing['on'] else len(board.packets) - board.refused}
        packet = board.av_packet
        board.av_packet = lambda d, p, voice=True: dict(packet(d, p, voice), taken=0 if refusing['on'] else len(board.packets) - board.refused)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10, sound='aac'))
        end = time.time() + 6
        while time.time() < end and len(board.packets) < 6:           # the first three, refused, and the same three again
            time.sleep(0.05)
        assert len(board.packets) >= 6 and not c.err and c.now_at() == pytest.approx(0.0, abs=0.05)
        firsts = [read(p)[1][0] for p in board.packets[:6] if read(p)[1]]
        assert read(board.packets[0])[2] == read(board.packets[3])[2], 'the same sound is offered again'
        board.refused, refusing['on'] = len(board.packets), False     # the question is over: the board takes it from here
        end = time.time() + 6
        while time.time() < end and c.now_at() < 1.0:
            time.sleep(0.05)
        assert c.now_at() >= 1.0 and not c.err

    def test_a_board_that_takes_nothing_is_said_so(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'TAKE_WAIT_S', 0.5)
        board.deaf_until = time.monotonic() + 60
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        end = time.time() + 6
        while time.time() < end and not c.err:
            time.sleep(0.05)
        assert 'not taking the film' in c.err and c.paused

    def test_a_picture_the_board_lost_is_sent_whole_again(self, board, tmp_path):
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=6, fps=10, sound='aac'))
        played(board, c, n=2)
        board.lost = 1                                                 # glass says a packet never painted whole
        n = len(board.packets)
        got = played(board, c)
        assert any(e['key'] for _h, es, _a, _b in got[n:n + 3] for e in es)

    def test_putting_the_film_on_a_board_takes_it_from_the_browser(self, board, tmp_path, monkeypatch):
        took = []
        monkeypatch.setattr(watch, 'take', lambda chat, who: took.append((chat, who)))
        cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        assert took[-1] == (CHAT, 'glass:board')
        assert cast.stop(CHAT) is not None and took[-1] == (CHAT, None)
        assert cast.stop(CHAT) is None


class TestTheBoardsOwnButtons:
    """A board that knows a film from her voice (s3sat 1.1.0: `media`, `places`): the film
    goes as kind "media", every packet names the seven places, and a tap on one is done here."""

    @pytest.fixture
    def buttons(self, board, tmp_path, monkeypatch):
        board.spec.update(media=True, places=True)
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        log = {'run': [], 'control': [], 'said': [], 'answer': ('Heard: "who is that"', True)}
        from core.devices import engine, voice
        monkeypatch.setattr(engine, 'run', lambda dev, cap, action, value=None, owner=False:
                            (log['run'].append((dev, cap, action, value)), log['answer'])[1])
        monkeypatch.setattr(voice, 'spoken', lambda dev, words:
                            (log['said'].append((dev, words)), {'ok': True, 'accepted': True})[1], raising=False)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=40, fps=10, sound='aac'))

        def control(chat, action, to=None, level=None, wait=4.0, by='her'):
            log['control'].append((action, to, by))
            if action in ('play', 'pause'):
                c.do({'n': 1000 + len(log['control']), 'action': action})
            return 'done', True
        monkeypatch.setattr(watch, 'control', control)
        played(board, c, n=1)
        c.log = log
        return c

    def test_the_film_is_media_and_names_the_places(self, board, buttons):
        head = read(board.packets[0])[0]
        assert head['kind'] == 'media' and 'her' not in head
        assert head['places'] == {'top-left': '+30', 'bottom-left': '-30', 'top-right': 'Vol +', 'bottom-right': 'Vol -',
                                  'top': 'Leave', 'middle': 'Talk', 'bottom': 'Pause'}
        held = board.lent('board')
        assert held['on_press'] == buttons.press and held['places'] == cast.PLACES

    def test_a_board_without_places_is_lent_without_them(self, board, tmp_path):
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        played(board, c, n=1)
        head = read(board.packets[0])[0]
        assert head['kind'] == 'speech' and 'places' not in head and board.lent('board')['places'] == {}

    def test_skip_is_on_the_left_and_is_the_persons_own(self, board, buttons):
        buttons.press('top-left')
        buttons.press('bottom-left')
        assert buttons.log['control'] == [('seek', '+30', 'person'), ('seek', '-30', 'person')]

    def test_volume_is_on_the_right_and_is_the_boards_own_speaker(self, board, buttons):
        buttons.press('top-right')
        buttons.press('bottom-right')
        assert buttons.log['run'] == [('board', 'speaker', 'volume', 'up'), ('board', 'speaker', 'volume', 'down')]

    def test_the_bottom_pauses_and_then_reads_play(self, board, buttons):
        buttons.press('bottom')
        assert buttons.paused and buttons.hold == 'asked' and buttons.log['control'] == [('pause', None, 'person')]
        end = time.time() + 5
        while time.time() < end and read(board.packets[-1])[0]['kind'] != 'idle':
            time.sleep(0.05)
        head, entries, audio, bodies = read(board.packets[-1])       # the word changed with nothing playing: told with no picture and no sound
        assert head['kind'] == 'idle' and head['places']['bottom'] == 'Play' and not entries and audio == b''
        buttons.press('bottom')
        assert not buttons.paused and buttons.log['control'][-1] == ('play', None, 'person')

    def test_the_middle_is_pause_and_talk(self, board, buttons):
        cleared = board.cleared
        buttons.press('middle')
        end = time.time() + 5
        while time.time() < end and not buttons.log['said']:
            time.sleep(0.02)
        assert board.cleared > cleared, 'the film was playing: its sound is dropped at the board before the mic listens'
        assert buttons.log['run'] == [('board', 'mic', 'listen', cast.LISTEN)]
        assert buttons.log['said'] == [('board', 'who is that')] and buttons.paused and buttons.hold == 'tap'
        buttons.turn('start')
        assert not buttons.paused, 'the film waited only for the question'

    def test_talk_while_paused_does_not_start_the_film_after_her_answer(self, board, buttons):
        buttons.press('bottom')
        buttons.press('middle')
        end = time.time() + 5
        while time.time() < end and not buttons.log['said']:
            time.sleep(0.02)
        buttons.turn('start')
        buttons.turn('end')
        assert buttons.paused and buttons.hold == 'asked'

    def test_the_top_takes_the_film_off_the_board(self, board, buttons):
        buttons.press('top')
        buttons.thread.join(5)
        assert buttons.gone and board.ended >= 1 and board.lent('board') is None and cast.status(CHAT) is None

    def test_the_boards_own_question_waits_for_her_turn(self, board, buttons, monkeypatch):
        """Its wake word or its button over the film: the board is already listening, so nothing is asked of its mic."""
        monkeypatch.setattr(buttons, '_hearing', lambda: True)       # core's wake desk holds a hearing for the board
        assert board.stopper() is True
        time.sleep(0.4)
        assert buttons.paused and buttons.hold == 'tap' and buttons.asking == 'wake' and buttons.log['run'] == []
        buttons.turn('start')
        assert not buttons.paused and buttons.asking is None

    def test_a_wake_with_no_question_lets_the_film_go_on(self, board, buttons, monkeypatch):
        hearing = {'on': True}
        monkeypatch.setattr(buttons, '_hearing', lambda: hearing['on'])
        monkeypatch.setattr(cast, 'HEARD_S', 0.3)
        assert board.stopper() is True
        time.sleep(0.8)
        assert buttons.paused, 'the board is still hearing: the film waits'
        hearing['on'] = False                                         # it heard nothing: the hearing is over, no turn began
        end = time.time() + 5
        while time.time() < end and buttons.paused:
            time.sleep(0.05)
        assert not buttons.paused and buttons.asking is None and buttons.log['run'] == []

    def test_a_stop_of_her_does_not_pause_the_film(self, board, buttons):
        """Her stop tool, "stop" said in a room: core clears the stream, and no question is being heard."""
        with cast._lock:
            buttons.voice.extend(b'\x10\x00' * 48000)
        sent = len(board.packets)
        assert board.stopper() is True
        assert not buttons.paused and not buttons.voice and buttons.asking is None
        board.got.clear()
        assert board.got.wait(5) and len(board.packets) > sent      # the film plays on, from where the board was
        assert buttons.log['run'] == []

    def test_talk_while_she_answers_never_starts_the_film_under_the_question(self, board, buttons, monkeypatch):
        """Her turn A runs; Talk is tapped; A ends while the mic still listens. The film stays paused until
        the new question's own turn begins."""
        import threading
        gate = threading.Event()
        from core.devices import engine
        monkeypatch.setattr(engine, 'run', lambda dev, cap, action, value=None, owner=False:
                            (gate.wait(5), ('Heard: "wait what"', True))[1])
        buttons.turn('start')                                         # turn A
        buttons.press('middle')
        time.sleep(0.3)
        assert buttons.paused and buttons.asking == 'mic'
        buttons.turn('end')                                           # A is over, the mic still listens
        assert buttons.paused, 'the film must not start under a question being asked'
        gate.set()
        end = time.time() + 5
        while time.time() < end and not buttons.log['said']:
            time.sleep(0.02)
        assert buttons.paused and buttons.asking is None
        buttons.turn('start')                                         # the new question's turn
        assert not buttons.paused

    def test_an_old_wait_does_not_end_a_newer_pause(self, board, buttons, monkeypatch):
        monkeypatch.setattr(buttons, '_hearing', lambda: True)
        monkeypatch.setattr(cast, 'WAKE_WAIT_S', 0.6)
        assert board.stopper() is True                                # a wake: pause 1, a wait for its turn
        buttons.do({'n': 2001, 'action': 'pause'})                    # "pause it" by hand meanwhile: stays
        time.sleep(1.2)
        assert buttons.paused and buttons.hold == 'asked'

    def test_a_skip_and_a_quick_pause_keeps_the_skip(self, board, buttons):
        buttons.do({'n': 3001, 'action': 'seek', 't': 20.0})
        buttons.do({'n': 3002, 'action': 'pause'})
        assert buttons.place == pytest.approx(20.0)

    def test_leave_tells_the_board_after_the_last_packet(self, board, buttons):
        order = []
        packet, end = board.av_packet, board.av_end
        board.av_packet = lambda d, p, voice=True: (order.append('packet'), packet(d, p, voice))[1]
        board.av_end = lambda d: (order.append('end'), end(d))[1]
        buttons.press('top')
        buttons.thread.join(5)
        assert 'end' in order and order.index('end') == len(order) - 1, 'nothing of the film is sent after its end'

    def test_a_film_that_ended_gives_the_board_back_after_a_while(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'END_HOLD_S', 0.5)
        monkeypatch.setattr(cast, 'BEAT_S', 0.2)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=3, fps=10, sound='aac'))
        played(board, c)
        assert board.lent('board') is not None                       # her last words are still said there
        c.thread.join(8)
        assert board.lent('board') is None and cast.status(CHAT) is None

    def test_unloading_the_plugin_takes_every_film_off_its_board(self, board, buttons):
        cast.stop_all()
        assert board.lent('board') is None and cast.status(CHAT) is None and not buttons.thread.is_alive()

    def test_a_line_of_hers_in_the_sound_is_said_in_the_packets_head(self, board, buttons):
        with cast._lock:
            buttons.voice.extend(b'\x10\x00' * 16000)
        n = len(board.packets)
        end = time.time() + 5
        while time.time() < end and not any(read(p)[0].get('her') for p in board.packets[n:]):
            time.sleep(0.05)
        heads = [read(p)[0] for p in board.packets[n:]]
        assert any(h.get('her') for h in heads) and all(h['kind'] == 'media' for h in heads if h['audio'])

    def test_the_end_of_the_film_sends_the_board_home(self, board, tmp_path, monkeypatch):
        board.spec.update(media=True, places=True)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=3, fps=10, sound='aac'))
        played(board, c)
        end = time.time() + 5
        while time.time() < end and not board.ended:
            time.sleep(0.05)
        assert c.ended and board.ended == 1 and board.lent('board')['who'] == 'movie-night'   # still the film's: her last words are said there

    def test_a_core_that_lends_no_boards_shows_no_film_on_one(self, board, tmp_path, monkeypatch):
        """Without the lease her own face stream and the film would both feed the board."""
        monkeypatch.delattr(Glass, 'lend')
        board.stream_boards = lambda online_only=False: [('board', 320, 240, 12)]
        assert cast.boards() == []
        with pytest.raises(RuntimeError, match='2.18.4'):
            cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))


class TestHerVoiceOverTheFilm:
    """Core offers her voice for the lent board to the film first: it is mixed into
    the film's sound, the film turned down under her."""

    @staticmethod
    def wav(seconds=1.0, rate=22050, level=8000):
        import wave
        import numpy as np
        b = io.BytesIO()
        with wave.open(b, 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
            w.writeframes(np.full(int(seconds * rate), level, dtype='<i2').tobytes())
        return b.getvalue()

    def test_the_film_lends_its_board_with_a_voice_door(self, board, tmp_path):
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        assert board.lent('board')['sound'] == c.sound

    def test_a_core_whose_lease_is_older_than_the_film_needs_is_refused(self, board, tmp_path, monkeypatch):
        def older(device, who, chat=None, glance=None, on_turn=None):
            board.lent_to[device] = {'who': who, 'chat': chat, 'glance': glance, 'on_turn': on_turn}
        monkeypatch.setattr(board, 'lend', older)
        with pytest.raises(RuntimeError, match='2.18.4'):
            cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        assert board.lent('board') is None and cast.status(CHAT) is None

    def test_her_voice_is_taken_at_the_streams_rate_while_the_film_plays(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        played(board, c, n=1)
        board.deaf_until = time.monotonic() + 30                       # the film waits: nothing is mixed away under the test
        secs = c.sound(self.wav(1.0, rate=22050), 'audio/wav')
        assert secs == pytest.approx(1.0, abs=0.05) and len(c.voice) == pytest.approx(32000, abs=1600)

    def test_paused_her_voice_is_the_boards_own_to_say(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        played(board, c, n=1)
        c.do({'n': 3, 'action': 'pause'})
        assert c.sound(self.wav(), 'audio/wav') == 0 and not c.voice

    def test_she_is_laid_over_the_film_and_the_film_is_turned_down(self, board, tmp_path, monkeypatch):
        import numpy as np
        monkeypatch.setattr(watch, '_cfg', lambda: {'duck': 25})
        c = cast._Cast.__new__(cast._Cast)
        c.voice, c.rate, c.gain = bytearray(np.full(8000, 5000, dtype='<i2').tobytes()), 16000, 1.0
        n = 15360
        film_sound = np.full(n, 4000, dtype='<i2').tobytes()
        one = np.frombuffer(c._mix(film_sound, n), dtype='<i2')
        assert one[0] == pytest.approx(9000, abs=60)                   # she starts at once, the film still full
        assert one[4000] == pytest.approx(1000 + 5000, abs=60)         # the film at a quarter under her
        assert one[12000] == pytest.approx(1000, abs=60)               # her line is over: the film stays down to the packet's end
        two = np.frombuffer(c._mix(film_sound, n), dtype='<i2')
        assert two[0] == pytest.approx(1000, abs=60) and two[-1] == 4000   # and comes back up, without a step
        assert c._mix(film_sound, n) is film_sound                     # nothing of hers waiting: the film's sound untouched

    def test_loud_film_and_loud_voice_do_not_wrap_around(self, board, monkeypatch):
        import numpy as np
        monkeypatch.setattr(watch, '_cfg', lambda: {'duck': 100})
        c = cast._Cast.__new__(cast._Cast)
        c.voice, c.rate, c.gain = bytearray(np.full(1000, 30000, dtype='<i2').tobytes()), 16000, 1.0
        out = np.frombuffer(c._mix(np.full(1000, 30000, dtype='<i2').tobytes(), 1000), dtype='<i2')
        assert out.max() == 32767 and out.min() > 0

    def test_a_stop_at_the_board_drops_what_was_left_of_her_line(self, board, tmp_path, monkeypatch):
        monkeypatch.setattr(cast, 'LEAD_S', 0.0)
        c = cast.start(CHAT, 'board', 'vid', film(tmp_path, seconds=30, fps=10))
        played(board, c, n=1)
        monkeypatch.setattr(c, '_listen', lambda pid: None)
        board.deaf_until = time.monotonic() + 30
        c.sound(self.wav(5.0), 'audio/wav')
        assert c.voice and board.stopper() is True and not c.voice


class TestTheRoute:
    @pytest.fixture
    def route(self, monkeypatch, board, tmp_path):
        import sys
        from pathlib import Path
        root = str(Path(__file__).parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        from routes import files as r
        import sources
        f = film(tmp_path, seconds=30, fps=10)
        monkeypatch.setattr(r, '_session', lambda body: (body or {}).get('session') or None)
        monkeypatch.setattr(sources, 'resolve', lambda vid: f if vid == 'vid' else None)
        r.private = {'private_chat': False}
        monkeypatch.setattr(watch, '_private', lambda chat: dict(r.private))
        return r

    def test_a_session_that_is_not_private_is_shown(self, route):
        out = route.cast_start(body={'session': CHAT, 'device': 'board', 'id': 'vid', 't': 3})
        assert out['ok'] and out['cast']['device'] == 'board' and out['cast']['box'] == [320, 240]
        assert route.cast_get(query={'session': CHAT})['cast']['film'] == 'Night Harbor'
        out = route.cast_stop(body={'session': CHAT})
        assert out['ok'] and out['stopped'] is True and out['t'] >= 3.0
        assert route.cast_stop(body={'session': CHAT}) == {'ok': True, 'stopped': False, 't': None}
        assert route.cast_get(query={'session': CHAT})['cast'] is None

    def test_a_private_session_is_never_shown_on_a_board(self, route):
        route.private = {'private_chat': True}
        out, code = route.cast_start(body={'session': CHAT, 'device': 'board', 'id': 'vid'})
        assert code == 403 and 'private' in out['error'].lower()

    def test_the_page_is_the_remote_of_a_film_on_a_board(self, route, monkeypatch):
        assert route.cast_do(body={'session': CHAT, 'action': 'pause'})[1] == 409      # no film on a board
        route.cast_start(body={'session': CHAT, 'device': 'board', 'id': 'vid'})
        asked = []
        monkeypatch.setattr(watch, 'control', lambda chat, action, to=None, level=None, by='her':
                            (asked.append((chat, action, to, level, by)), ('Moved to 1:00.', True))[1])
        out = route.cast_do(body={'session': CHAT, 'action': 'seek', 'to': '1:00'})
        assert out['ok'] and out['said'] == 'Moved to 1:00.' and out['cast']['device'] == 'board'
        assert asked == [(CHAT, 'seek', '1:00', None, 'person')]      # the person's own hand: a skip is told to her as theirs
        assert route.cast_do(body={'action': 'pause'})[1] == 400

    def test_what_cannot_be_shown_says_why(self, route):
        assert route.cast_start(body={'device': 'board', 'id': 'vid'})[1] == 400
        assert route.cast_start(body={'session': CHAT, 'device': 'board', 'id': 'nope'})[1] == 404
        assert route.cast_start(body={'session': CHAT, 'device': 'lamp', 'id': 'vid'})[1] == 400
        assert route.cast_start(body={'session': CHAT, 'device': 'board', 'id': 'vid', 't': 'soon'})[1] == 400
