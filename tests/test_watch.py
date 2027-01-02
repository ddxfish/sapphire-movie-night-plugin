"""Her part in a film, on the real cadence and perception organs (in memory,
no model): her clock is the room's timer, held while nothing plays; at her
turn she is shown one sheet and the lines since her last line; and a
person's own turn knows the film."""
import types

import pytest

import eyes
import movie_files as films
import sources
import watch

from conftest import make_film

CHAT = 'mn-test-session'
SRT = ''.join(f"{i + 1}\n00:{s // 60:02d}:{s % 60:02d},000 --> 00:{(s + 2) // 60:02d}:{(s + 2) % 60:02d},000\nLine at {s}.\n\n" for i, s in enumerate(range(2, 118, 4)))
GAP = 20                    # the room's Cadence in these tests: min and max both, so her clock is exact


class Room:
    """One Movie Night session with a film on the stage, a clock we turn, and
    core's own organ ticking on it. Her turns run as far as the model's door:
    `turns` is what each was given, `fail` makes the next ones fail."""

    def __init__(self, vid, clock):
        self.vid, self.clock, self.t = vid, clock, 0.0
        self.turns, self.tries, self.fail, self.busy, self.during = [], 0, None, False, None

    def beat(self, step=5.0, moved=None, paused=False, ended=False, vid=None, board='tv'):
        self.clock['now'] += step
        if moved is not None:
            self.t += moved
        elif not paused and not ended:
            self.t += step
        return watch.beat(CHAT, {'id': self.vid if vid is None else vid, 't': self.t, 'dur': 120, 'paused': paused,
                                 'ended': ended, 'board': board})

    def tick(self):
        """One tick of core's organ, at the clock's now: her turn, when it is due."""
        from core import cadence
        cadence._tick()

    def play(self, seconds, **kw):
        out = None
        for _ in range(int(seconds // 5)):
            out = self.beat(**kw)
            self.tick()
        return out

    def her_next_line(self, within=200):
        """Play on until her next turn has run: what she was given."""
        had = len(self.turns)
        for _ in range(int(within // 5)):
            self.beat()
            self.tick()
            if len(self.turns) > had:
                return self.turns[-1]['text']
        raise AssertionError(f'no turn of hers in {within} s of film')

    def run_turn(self, chat, text, images=None, speak=None, **_):
        """core.cadence.run_turn, as far as the model."""
        self.tries += 1
        fn, self.during = self.during, None
        if fn:
            fn()                                       # something that happens while she is speaking
        if self.fail:
            raise RuntimeError(self.fail)
        self.turns.append({'text': text, 'images': list(images or [])})
        return 'A line of hers.'


@pytest.fixture
def room(tmp_path, store, monkeypatch):
    from core import acting, cadence, perception
    folder = tmp_path / 'films'
    folder.mkdir()
    make_film(folder / 'Border.Run.1999.mkv', seconds=120, fps=5, gop=25)
    (folder / 'Border.Run.1999.srt').write_text(SRT)
    src = sources.add_folder(str(folder))
    clock = {'now': 5000.0}
    r = Room(films.make_id(src['id'], 'Border.Run.1999.mkv'), clock)
    r.other = films.make_id(src['id'], 'Second.Feature.2001.mkv')       # a film a test may put beside the first
    monkeypatch.setattr(watch, '_now', lambda: clock['now'])
    monkeypatch.setattr(watch, '_sheet_of', lambda chat: (4, eyes.CELL_W))
    monkeypatch.setattr(watch, '_session', lambda chat: chat == CHAT)
    monkeypatch.setattr(watch, '_carried', True)
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    # core's organ on our clock, its turn run in place (no thread), as far as the model's door
    monkeypatch.setattr(cadence, '_now', lambda: clock['now'])
    monkeypatch.setattr(cadence, 'run_turn', r.run_turn)
    monkeypatch.setattr(cadence, '_system', types.SimpleNamespace(llm_chat=types.SimpleNamespace(
        session_manager=types.SimpleNamespace(is_streaming=lambda chat: r.busy))))
    monkeypatch.setattr(acting, 'house', lambda target, args=(), **_: types.SimpleNamespace(
        start=lambda: acting.nobody(target)(*args)))
    watch.forget()
    watch.listen()
    yield r
    watch.listen(False)
    cadence.disarm(CHAT)
    perception.clear(CHAT)
    watch.forget()


@pytest.fixture
def armed(room):
    """The room is open: it keeps her clock armed, on its timer, as the manifest declares."""
    from core import cadence
    cadence.arm(CHAT, mode='timer', min_s=GAP, max_s=GAP, owner='test', send_frames=True, frames_per_tick=4, ttl=10 ** 6)
    return room


def _clock():
    from core import cadence
    return cadence.status(CHAT)


def _w():
    return watch._watch[watch._key(CHAT)]


class TestSilence:
    def test_no_room_no_turn(self, room):
        out = room.play(120)
        assert out['ok'] and 'next_in' not in out and not room.turns

    def test_a_paused_film_holds_her_clock_and_a_playing_one_lets_it_run(self, armed):
        out = armed.play(10)
        assert _clock()['held'] is False and _clock()['next_in'] == pytest.approx(15)
        assert out['clock']['next_in'] == pytest.approx(15)          # the board hands this to the room's pill
        armed.play(200, paused=True)
        assert not armed.turns and _clock()['held'] is True and _clock()['next_in'] is None
        armed.beat()
        assert _clock()['held'] is False
        assert _clock()['next_in'] == pytest.approx(GAP)            # what was left on it, and no less than the hold's floor

    def test_the_shelf_says_nothing_however_long_it_is_open(self, armed):
        armed.play(10)
        out = armed.beat(vid='')
        assert set(out) == {'ok', 'clock'} and out['clock']['held'] is True and _clock()['held'] is True
        for _ in range(60):                                         # the shelf beats once: the hold lapses, her clock runs,
            armed.clock['now'] += 5                                 # and every time it runs out she is asked and has nothing
            armed.tick()
        assert not armed.turns and _clock()['held'] is False and _clock()['fired'] == 0

    def test_a_room_open_before_any_beat_says_nothing(self, armed):
        """Sapphire restarted with the room's page open: the room arms her clock again, and no board has
        said a word yet. It is a Movie Night session: she is not asked to speak about an empty table."""
        for _ in range(20):
            armed.clock['now'] += 5
            armed.tick()
        assert not armed.turns and armed.tries == 0

    def test_a_chat_that_is_no_film_of_ours_is_left_to_whoever_has_it(self, armed):
        assert watch.showing('some-other-chat', {'send_frames': True, 'frames_per_tick': 4}) is None

    def test_her_own_pause_button_is_kept(self, armed):
        from core import cadence
        cadence.pause(CHAT, True)
        armed.play(120)
        assert not armed.turns

    def test_a_film_that_stands_still_is_not_going_by(self, armed):
        armed.beat()
        for _ in range(30):
            armed.beat(moved=0)                       # it says "playing" and its place does not move: a stall
            armed.tick()
        assert not armed.turns and _clock()['held'] is True
        armed.beat()
        assert _clock()['held'] is False

    def test_a_board_gone_quiet_is_a_film_she_says_nothing_about(self, armed):
        armed.play(10)
        armed.clock['now'] += watch.BEAT_STALE_S + 10  # the tab was closed mid-film (the room's page still arms her clock)
        for _ in range(20):
            armed.tick()
            armed.clock['now'] += 5
        assert not armed.turns and armed.tries == 0

    def test_a_subtitle_file_that_is_a_link_out_of_the_source_is_not_read(self, room, tmp_path):
        import os
        film = sources.resolve(room.vid)
        beside = film['path'].with_suffix('.srt')
        beside.unlink()
        outside = tmp_path / 'elsewhere.srt'
        outside.write_text(SRT)
        try:
            os.symlink(outside, beside)
        except OSError:
            pytest.skip('no symlinks here')
        assert watch.cues_of(film) == (None, 'none')

    def test_a_film_that_is_not_there_is_refused(self, armed):
        assert armed.beat(vid=films.make_id('f0000000', 'nope.mkv')) == ({'error': 'No such film.'}, 404)


class TestHerTurn:
    def test_film_that_went_by_brings_her_turn_on_the_rooms_clock(self, armed):
        assert armed.play(15)['ok'] and not armed.turns
        assert _clock()['next_in'] == pytest.approx(10)            # a fresh gap from the film's start
        armed.play(10)
        assert len(armed.turns) == 1 and _clock()['fired'] == 1
        turn = armed.turns[0]
        assert len(turn['images']) == 1                            # ONE picture: the sheet
        text = turn['text']
        assert text.startswith('Movie Night: watching "Border Run (1999)" · 0:25 of 2:00 · playing')
        assert '[The picture: 4 frames of the film' in text and 'The last 23 seconds of dialogue:' in text
        assert 'Line at 2.' in text and 'Line at 22.' in text and 'Line at 26.' not in text

    def test_she_reads_on_from_her_last_line(self, armed):
        armed.play(25)
        assert len(armed.turns) == 1 and _w()['mark'] == pytest.approx(25)
        text = armed.her_next_line()
        assert 'The dialogue since your last line:' in text
        assert 'Line at 22.' not in text and 'Line at 26.' in text and 'Line at 42.' in text

    def test_a_turn_that_failed_is_shown_again_with_its_lines_and_the_room_counts_it(self, armed):
        armed.fail = 'the model is down'
        armed.play(25)
        assert armed.tries == 1 and not armed.turns
        assert _w()['mark'] == -1.0 and _clock()['fails'] == 1     # she read nothing; the room's pill says it
        armed.fail = None
        text = armed.her_next_line()
        assert 'Line at 2.' in text and 'Line at 42.' in text and text.count('Line at 2.') == 1
        assert 'since your last line' not in text and _clock()['fails'] == 0

    def test_the_sheet_is_the_rooms_to_size(self, armed, monkeypatch):
        """Frames per turn and frame size are the room's Cadence, handed over at her turn."""
        from core import cadence
        asked = []
        real = eyes.sheet_safely
        monkeypatch.setattr(eyes, 'sheet_safely', lambda src, times, **kw: asked.append((len(times), kw)) or real(src, times, **kw))
        cadence.arm(CHAT, mode='timer', min_s=GAP, max_s=GAP, owner='test', send_frames=True, frames_per_tick=2,
                    frame_short_edge_px=384, ttl=10 ** 6)
        text = armed.her_next_line()
        assert asked == [(2, {'cell_w': 384})] and '[The picture: 2 frames of the film' in text

    def test_a_change_of_place_shows_her_the_film_from_where_it_landed_and_starts_her_clock_there(self, armed):
        """Krem, 2026-12-29: move to another place in the film and she gets the new
        place only (no lines or frames of what was skipped, none of the stretch
        behind the landing nobody watched), her own clock starts again there, and
        she is told once that the person skipped."""
        armed.play(25)
        assert len(armed.turns) == 1
        w = _w()
        was = armed.t
        armed.play(10)
        assert _clock()['next_in'] == pytest.approx(10)
        was = armed.t
        armed.beat(moved=600)                              # skipped ahead ten minutes
        landed = armed.t
        assert w['floor'] == pytest.approx(landed) and w['jump'] == pytest.approx((was, landed))
        assert _clock()['next_in'] == pytest.approx(GAP)   # her clock starts again at the landing
        assert 'skipped ahead' in watch._head(w) and eyes.clock(landed) in watch._head(w)
        for _ in range(3):
            armed.beat(moved=5)
        cues = [{'start': landed - 200, 'end': landed - 198, 'text': 'Skipped over.'},
                {'start': landed - 10, 'end': landed - 8, 'text': 'Behind the landing.'},
                {'start': landed + 5, 'end': landed + 7, 'text': 'Here.'}]
        text = watch.dialogue(cues, 'file', armed.t, w['mark'], w['floor'], 3800)
        assert 'Here.' in text and 'Skipped over.' not in text and 'Behind the landing.' not in text
        assert min(watch._sheet_times(w, 6)) >= landed     # the pictures too
        armed.beat(moved=-300)                             # and back, before she was told of the first: ONE move, start to landing
        back = armed.t
        assert w['floor'] == pytest.approx(back) and w['mark'] <= back
        assert w['jump'] == pytest.approx((was, back)) and 'skipped ahead' in watch._head(w) and eyes.clock(was) in watch._head(w)
        w['jump'] = None                                   # she was told
        armed.beat(moved=-100)
        back = armed.t
        assert w['floor'] == pytest.approx(back) and 'skipped back' in watch._head(w)
        w['jump'] = (back + 1000, 2.0)
        assert 'started the film again' in watch._head(w) and 'skipped' not in watch._head(w)
        w['jump'] = (back + 4, back)
        assert 'back near where it was' in watch._head(w)
        w['jump'] = None
        for _ in range(3):
            armed.beat(moved=5)
        cues = [{'start': back - 20, 'end': back - 18, 'text': 'Before it.'}, {'start': back + 6, 'end': back + 8, 'text': 'After it.'}]
        text = watch.dialogue(cues, 'file', armed.t, w['mark'], w['floor'], 3800)
        assert 'After it.' in text and 'Before it.' not in text
        armed.beat(moved=-2)                               # a player's stutter is no skip
        assert w['floor'] == pytest.approx(back)

    def test_a_turn_of_hers_that_ends_after_a_skip_does_not_bring_the_skipped_lines_back(self, armed):
        """She is mid-line when the person skips ahead ten minutes. Her turn then
        ends: what she took was the OLD place. The landing used to be wiped at that
        moment, and her next showing was every line of the film skipped over."""
        armed.play(20)
        w = _w()
        armed.during = lambda: armed.beat(moved=600)       # the skip, while she is speaking
        armed.play(5)
        assert len(armed.turns) == 1
        old, landed = 25.0, armed.t
        assert w['mark'] == pytest.approx(old) and w['floor'] == pytest.approx(landed)
        assert w['jump'] is not None                       # the landing has not been shown to her: she is still to be told
        cues = [{'start': old + 100, 'end': old + 102, 'text': 'Skipped over.'}, {'start': landed + 2, 'end': landed + 4, 'text': 'Here.'}]
        armed.beat(moved=5)
        text = watch.dialogue(cues, 'file', armed.t, w['mark'], w['floor'], 3800)
        assert 'Here.' in text and 'Skipped over.' not in text
        assert 'skipped ahead' in armed.her_next_line() and w['jump'] is None
        # and a floor still ahead of the film is no floor at all
        assert 'Here.' in watch.dialogue([{'start': 40, 'end': 42, 'text': 'Here.'}], 'file', 45.0, 38.0, 49.5, 3800)

    def test_a_second_board_on_the_session_does_not_end_the_film_or_hold_her_clock(self, armed):
        armed.play(10)
        w = _w()
        assert watch.beat(CHAT, {'id': '', 'board': 'phone'}) == {'ok': True, 'other': True}     # "I am on the shelf", from a phone
        assert watch.beat(CHAT, {'id': armed.vid, 't': 999, 'dur': 120, 'board': 'phone'})['other'] is True
        assert _w() is w and w['vid'] == armed.vid and w['jump'] is None and _clock()['held'] is False
        armed.clock['now'] += watch.BEAT_STALE_S + 1           # the first board went quiet: the next one has the film
        assert 'other' not in watch.beat(CHAT, {'id': '', 'board': 'phone'})
        assert _w()['vid'] is None and _clock()['held'] is True

    def test_a_busy_chat_puts_her_line_off_and_it_is_then_of_the_film_as_it_is(self, armed):
        """Nothing is made ahead of her turn: a line that had to wait is about the film at that moment."""
        armed.busy = True
        armed.play(60)
        assert not armed.turns and armed.tries == 0 and _clock()['skips'] >= 1
        armed.busy = False
        text = armed.her_next_line()
        assert f'· {eyes.clock(armed.t)} of 2:00' in text and armed.t > 60
        assert 'Line at 2.' in text                   # and nothing she was owed is gone from it
        text = armed.her_next_line()
        assert 'The dialogue since your last line:' in text

    def test_a_person_mid_sentence_holds_her_line_back(self, armed):
        """Hold T: the board's beats say "paused" while the film runs on, so her line does not start."""
        armed.play(10)
        for _ in range(12):
            armed.beat(paused=True, moved=5)
            armed.tick()
        assert not armed.turns and _clock()['held'] is True
        armed.play(15)
        assert not armed.turns                        # not the instant they stop: what was left on her clock, the floor at least
        armed.play(10)
        assert len(armed.turns) == 1

    def test_film_played_under_her_pause_button_brings_no_line_the_moment_it_comes_off(self, armed):
        from core import cadence
        cadence.pause(CHAT, True)
        armed.play(60)
        cadence.pause(CHAT, False)
        armed.play(15)
        assert not armed.turns                        # a fresh gap, not a line the moment ⏸ comes off
        armed.play(10)
        assert len(armed.turns) == 1

    def test_someone_spoke_and_her_clock_starts_again(self, armed):
        from core import cadence
        armed.play(15)
        cadence.touch(CHAT)                           # core's own: a person's turn ended on this chat
        armed.play(15)
        assert not armed.turns
        armed.play(10)
        assert len(armed.turns) == 1

    def test_the_credits_are_her_moment_once_and_come_through_a_held_clock(self, armed):
        armed.play(10)
        armed.t = 120
        armed.play(40, ended=True)
        assert len(armed.turns) == 1 and 'the credits are rolling' in armed.turns[0]['text']
        assert _clock()['held'] is True and _clock()['pending'] is False

    def test_a_credits_line_that_fails_is_asked_for_once_more_and_no_more(self, armed):
        armed.play(10)
        armed.t = 120
        armed.fail = 'the model is down'
        armed.play(60, ended=True)
        assert armed.tries == watch.CREDIT_TRIES and not armed.turns and _clock()['fails'] == watch.CREDIT_TRIES

    def test_a_film_that_ended_while_she_spoke_still_gets_its_credits_line(self, armed):
        """Core lets a moment go with the turn that is running when it is poked: it is asked for again."""
        armed.play(20)

        def the_film_ends():
            armed.t = 118
            armed.beat(ended=True)
        armed.during = the_film_ends
        armed.play(5)
        assert len(armed.turns) == 1 and 'playing' in armed.turns[0]['text'].splitlines()[0]
        armed.play(20, ended=True)
        assert len(armed.turns) == 2 and 'the credits are rolling' in armed.turns[1]['text']

    def test_no_frames_wanted_is_words_only(self, armed):
        from core import cadence
        cadence.arm(CHAT, mode='timer', min_s=GAP, max_s=GAP, owner='test', send_frames=False, ttl=10 ** 6)
        text = armed.her_next_line()
        assert not armed.turns[0]['images'] and '[The picture' not in text and 'Line at 2.' in text

    def test_a_new_film_starts_her_clock_again(self, armed, tmp_path):
        make_film(tmp_path / 'films' / 'Second.Feature.2001.mkv', seconds=20, fps=5, gop=25)
        sources.forget_scans()
        armed.play(15)
        assert _clock()['next_in'] == pytest.approx(10)
        armed.t = 0
        assert armed.beat(vid=armed.other, moved=0)['ok']
        assert _w()['vid'] == armed.other and _clock()['next_in'] == pytest.approx(GAP)


class TestAPersonsTurn:
    def test_a_typed_turn_knows_the_film_its_place_and_its_lines(self, armed):
        armed.play(15)
        armed.beat(paused=True)
        got = watch.ghost(CHAT, 'what are we watching?')
        assert got.startswith('Movie Night: watching "Border Run (1999)" · 0:15 of 2:00 · paused')
        assert 'Line at 10.' in got and 'Line at 18.' not in got

    def test_her_own_turn_gets_nothing_twice(self, armed):
        assert watch.ghost(CHAT, '[Movie Night — your turn]\n' + armed.her_next_line()) is None

    def test_a_film_whose_board_went_quiet_is_not_called_playing(self, armed):
        armed.play(10)
        armed.clock['now'] += 300
        assert '· not playing right now' in watch.ghost(CHAT, 'hello?')

    def test_another_chat_gets_nothing(self, armed):
        assert watch.ghost('some-other-chat', 'hi') is None

    def test_a_spoken_turn_gets_the_sheet(self, armed):
        armed.play(15)
        frames = watch.look(CHAT)
        assert len(frames) == 1 and frames[0]['media_type'] == 'image/jpeg'
        assert watch.look('some-other-chat') == []

    def test_a_room_that_shows_her_no_screen_sends_no_picture_with_spoken_words_either(self, armed, monkeypatch):
        armed.play(15)
        monkeypatch.setattr(watch, '_sheet_of', lambda chat: (0, eyes.CELL_W))
        assert watch.look(CHAT) == [] and watch.look(CHAT, still=7.0) == []

    def test_a_question_over_a_paused_film_gets_that_one_frame_whole(self, armed, monkeypatch):
        # (Krem, 2026-12-31: "when I pause it and ask her something, she should get the full res image")
        import base64, io
        from PIL import Image
        armed.play(15)
        asked = []
        real = eyes.sheet_safely
        monkeypatch.setattr(eyes, 'sheet_safely', lambda src, times, **kw: asked.append((list(times), kw)) or real(src, times, **kw))
        size = lambda frames: Image.open(io.BytesIO(base64.b64decode(frames[0]['data']))).size
        sheet = size(watch.look(CHAT))
        own = eyes.probe(_w()['film']['src'])['video']
        asked.clear()
        still = watch.look(CHAT, still=7.0)
        assert asked == [([7.0], {'cell_w': 0, 'quality': watch.STILL_QUALITY})]
        assert len(still) == 1 and size(still) == (own['width'], own['height']) and size(still) != sheet
        asked.clear()
        assert watch.look(CHAT, still=9999)             # past the end: the film's last moment, not an error
        assert asked[0][0] == [120.0]
        asked.clear()
        assert watch.look(CHAT, still='soon') and asked[0][1].get('cell_w') != 0      # not a place: the sheet, as ever
        monkeypatch.setattr(eyes, 'sheet_safely', lambda src, times, **kw: (None, []) if kw.get('cell_w') == 0 else real(src, times, **kw))
        assert size(watch.look(CHAT, still=7.0)) == sheet                             # the whole frame could not be had: the sheet


class TestDialogue:
    CUES = [{'start': float(s), 'end': s + 2.0, 'text': f'Line at {s}.'} for s in range(0, 600, 10)]

    def test_no_subtitles_is_said_in_words(self):
        assert 'watching blind' in watch.dialogue(None, 'none', 50, -1, -1, 3000)
        assert 'pictures, not words' in watch.dialogue(None, 'pictures', 50, -1, -1, 3000)
        assert 'still being read' in watch.dialogue(None, 'reading', 50, -1, -1, 3000)

    def test_the_first_time_is_the_last_minute_and_a_half(self):
        got = watch.dialogue(self.CUES, 'file', 300, -1, -1, 3000)
        assert got.startswith('The last ') and 'Line at 210.' in got and 'Line at 200.' not in got

    def test_a_jump_back_is_a_window_too(self):
        assert watch.dialogue(self.CUES, 'file', 100, 400, -1, 3000).startswith('The last ')

    def test_a_jump_ahead_picks_up_just_before_the_landing(self):
        got = watch.dialogue(self.CUES, 'file', 500, 100, 470, 3000)
        assert 'Line at 470.' in got and 'Line at 460.' not in got and got.startswith('The last ')

    def test_more_than_fits_loses_its_earliest_lines_and_says_so(self):
        got = watch.dialogue(self.CUES, 'file', 590, 0, -1, 200)
        assert got.startswith('(More was said than fits here') and 'Line at 590.' in got and 'Line at 10.' not in got and len(got) < 420

    def test_quiet_stretches_say_so(self):
        assert watch.dialogue(self.CUES[:1], 'file', 300, 200, -1, 3000) == 'No dialogue since your last line.'


class TestMovesAndBoards:
    def test_after_a_move_her_next_line_is_of_the_landing_and_tells_her_once(self, armed):
        armed.play(25)
        w = _w()
        armed.beat(moved=60)                               # the skip
        landed = armed.t
        text = armed.her_next_line()
        assert eyes.clock(landed) in text and 'skipped ahead' in text and 'Line at 22.' not in text
        assert w['mark'] == pytest.approx(armed.t) and w['floor'] == -1.0 and w['jump'] is None
        assert 'skipped' not in armed.her_next_line(within=60)

    def test_a_move_while_a_showing_is_being_made_drops_that_showing(self, armed, monkeypatch):
        """The sheet takes seconds; the person skips meanwhile. What was made is
        of a place nobody is at: no turn comes of it, and her clock starts again."""
        armed.play(15)
        w = _w()
        real = watch._frames

        def slow(snap, n, cell_w=None):
            w['jumps'] = w.get('jumps', 0) + 1             # the skip lands while the picture is made
            return real(snap, n, cell_w)
        monkeypatch.setattr(watch, '_frames', slow)
        armed.play(10)
        assert armed.tries == 0 and _clock()['pending'] is False and _clock()['next_in'] == pytest.approx(GAP)

    def test_a_film_closed_while_a_showing_is_being_made_brings_no_turn(self, armed, monkeypatch):
        armed.play(15)
        real = watch._frames

        def slow(snap, n, cell_w=None):
            watch.beat(CHAT, {'id': '', 'board': 'tv'})    # back to the shelf while the picture is made
            return real(snap, n, cell_w)
        monkeypatch.setattr(watch, '_frames', slow)
        armed.play(10)
        assert armed.tries == 0

    def test_another_board_taking_the_film_over_is_not_a_skip(self, armed):
        """A reload: the new page Continues from the saved place, some seconds
        behind. She was told "your person skipped back"."""
        armed.play(15)
        w = watch._watch[watch._key(CHAT)]
        armed.clock['now'] += watch.BEAT_STALE_S + 1
        armed.t -= 12
        armed.beat(moved=0, board='tv-reloaded')
        assert w['jump'] is None and w['floor'] == -1.0 and w['board'] == 'tv-reloaded'
        for _ in range(3):
            armed.beat(board='tv-reloaded')
        armed.beat(moved=-12, board='tv-reloaded')         # the same board moving back is a skip
        assert w['jump'] is not None and w['floor'] == pytest.approx(armed.t)

    def test_a_skip_is_told_until_a_turn_of_hers_has_run(self, armed):
        """She is "told" when her turn on that showing RAN (core's word), not when it was made: a turn
        that failed leaves the skip to be said again."""
        armed.play(25)
        w = _w()
        armed.beat(moved=60)
        armed.fail = 'the model is down'
        armed.play(GAP + 5)
        assert armed.tries == 2 and len(armed.turns) == 1 and w['jump'] is not None      # her turn on the landing failed
        armed.fail = None
        assert 'skipped ahead' in armed.her_next_line() and w['jump'] is None

    def test_a_beat_handled_after_the_one_sent_after_it_is_dropped(self, armed):
        vid = armed.vid
        say = lambda n, t: watch.beat(CHAT, {'id': vid, 't': t, 'dur': 120, 'board': 'tv', 'n': n})
        say(1, 10)
        armed.clock['now'] += 5
        say(3, 20)
        assert say(2, 15) == {'ok': True, 'late': True}
        w = _w()
        assert w['t'] == 20 and w['jump'] is None
        # the eject: the shelf's beat overtakes the film's last one, which must not put the film back on for her
        assert 'late' not in watch.beat(CHAT, {'id': '', 'board': 'tv', 'n': 5})
        assert say(4, 25) == {'ok': True, 'late': True}
        assert watch._watch[watch._key(CHAT)]['vid'] is None
        say(6, 30)                                         # opened again: a film
        assert watch._watch[watch._key(CHAT)]['vid'] == vid

    def test_a_place_the_board_moved_itself_is_not_the_persons_skip(self, armed):
        """Its player was rebuilt near the edge of a copy still being made and
        starts some seconds back: she was told "your person skipped back"."""
        armed.play(15)
        w = watch._watch[watch._key(CHAT)]
        armed.clock['now'] += 5
        armed.t -= 8
        watch.beat(CHAT, {'id': armed.vid, 't': armed.t, 'dur': 120, 'board': 'tv', 'own': True})
        assert w['jump'] is None and w['floor'] == -1.0

    def test_a_private_session_is_not_named_in_the_log(self, monkeypatch):
        monkeypatch.setattr(watch, '_private', lambda chat: {'private_chat': True})
        assert 'diary' not in watch._label('diary')
        monkeypatch.setattr(watch, '_private', lambda chat: {})
        assert watch._label('den') == "'den'"

    def test_a_session_whose_settings_cannot_be_read_is_private(self):
        assert watch._private('no-such-session-anywhere').get('private_chat') is True or isinstance(watch._private('x'), dict)

    def test_a_given_file_is_not_written_over_by_a_track_read_that_began_before_it(self, room, monkeypatch):
        """An mkv on a NAS: "still being read". The person gives their own .srt;
        the read ends afterwards and used to take the film back."""
        import threading
        film = sources.resolve(room.vid)
        film['fs'].sub = None
        held, go = [], threading.Event()
        monkeypatch.setattr(films, 'sub_beside', lambda fs, rel: None)
        monkeypatch.setattr(eyes, 'pick_sub', lambda info: 0)

        def inside(src, index):
            go.wait(5)
            return [{'start': 1.0, 'end': 2.0, 'text': 'From inside.'}]
        monkeypatch.setattr(eyes, 'embedded_cues', inside)
        real = threading.Thread

        def thread(*a, **k):
            t = real(*a, **k)
            held.append(t)
            return t
        monkeypatch.setattr(watch.threading, 'Thread', thread)
        assert watch.cues_of(film) == (None, 'reading')
        eyes.keep_given(film['key'], 'mine.srt', [{'start': 1.0, 'end': 2.0, 'text': 'Mine.'}])
        watch.forget_cues(film['key'])
        assert watch.cues_of(film)[1] == 'given'
        go.set()
        held[0].join(5)
        cues, state = watch.cues_of(film)
        assert state == 'given' and cues[0]['text'] == 'Mine.'


def test_one_boards_beat_count_does_not_stand_against_anothers(armed):
    """The count was one number for the session. A phone opened later (a
    larger count) closed the PC's paused film from its shelf; back at the PC,
    every beat was "late" and she never heard of the film again."""
    vid = armed.vid
    pc = lambda n, t, v=vid: watch.beat(CHAT, {'id': v, 't': t, 'dur': 120, 'board': 'pc', 'n': n, 'paused': True})
    assert pc(1000, 10)['ok'] and pc(1001, 10)['ok']
    armed.clock['now'] += watch.BEAT_STALE_S + 1               # the PC's tab went quiet
    assert set(watch.beat(CHAT, {'id': '', 'board': 'phone', 'n': 9_000_000})) <= {'ok', 'clock'}
    out = pc(1002, 10)
    assert 'late' not in out and watch._watch[watch._key(CHAT)]['vid'] == vid
    assert pc(1001, 10) == {'ok': True, 'late': True}          # its own late beat is still dropped


class TestHerHandOnThePlayer:
    """watch.control: what she asks with her tool is put down for the board,
    said to it at once, handed to it again on its next beat, and done once."""

    @pytest.fixture
    def said(self, monkeypatch):
        out = []
        monkeypatch.setattr(watch, '_publish', lambda chat, board, cmd: out.append((chat, board, dict(cmd))))
        return out

    def test_with_no_film_on_there_is_nothing_to_work(self, room, said):
        watch.forget()
        words, ok = watch.control(CHAT, 'pause', wait=0)
        assert not ok and 'No film is on' in words and not said

    def test_a_board_gone_quiet_is_no_film_either(self, armed, said):
        armed.play(10)
        armed.clock['now'] += watch.BEAT_STALE_S + 1
        assert not watch.control(CHAT, 'pause', wait=0)[1] and not said

    def test_status_only_looks(self, armed, said):
        armed.play(10)
        words, ok = watch.control(CHAT, 'status', wait=0)
        assert ok and 'Border Run' in words and eyes.clock(armed.t) in words and 'playing' in words and not said

    def test_what_seems_already_so_is_still_asked_of_the_player(self, armed, said):
        """What a board last said is a beat old, and a browser says "paused" to hold her clock while
        its person talks with the film still running: the player decides whether there is anything to do."""
        armed.play(10)
        armed.beat(paused=True)
        words, ok = watch.control(CHAT, 'pause', wait=0)
        assert ok and 'already' not in words and said[-1][2]['action'] == 'pause'
        words, ok = watch.control(CHAT, 'play', wait=0)
        assert ok and said[-1][2]['action'] == 'play'

    def test_a_pause_reaches_the_board_and_her_answer_waits_for_it(self, armed, said):
        armed.play(10)

        def the_board_does_it(_secs):
            n = said[-1][2]['n']
            watch.beat(CHAT, {'id': armed.vid, 't': armed.t, 'dur': 120, 'paused': True, 'board': 'tv', 'did': n})
        words, ok = watch.control(CHAT, 'pause', sleep=the_board_does_it)
        assert ok and words.startswith('Paused at ' + eyes.clock(armed.t)) and 'play it again' in words
        assert said == [(CHAT, 'tv', {'n': said[0][2]['n'], 'action': 'pause'})]
        assert 'do' not in armed.beat(paused=True)                  # done: not handed to the board again

    def test_a_word_the_board_missed_is_handed_over_on_its_beat_until_it_is_stale(self, armed, said):
        armed.play(10)
        words, ok = watch.control(CHAT, 'pause', wait=0)
        assert ok and 'has not answered yet' in words
        n = said[0][2]['n']
        out = armed.beat()
        assert [(c['n'], c['action']) for c in out['do']] == [(n, 'pause')]
        armed.clock['now'] += watch.DO_KEEP_S
        assert 'do' not in armed.beat(moved=0)                      # too old to spring on a person now

    def test_each_thing_asked_has_a_higher_number_than_the_last(self, armed, said):
        armed.play(10)
        watch.control(CHAT, 'volume', level=40, wait=0)
        watch.control(CHAT, 'volume', level='55.4', wait=0)
        a, b = said[0][2], said[1][2]
        assert b['n'] > a['n'] and (a['level'], b['level']) == (40, 55)
        assert not watch.control(CHAT, 'volume', level='loud', wait=0)[1]
        assert not watch.control(CHAT, 'rewind', wait=0)[1] and len(said) == 2

    @pytest.mark.parametrize('to,t,want', [('+30', 50, 80), ('-90', 50, 0), ('1:02', 50, 62), ('0:01:10', 0, 70),
                                           ('75', 0, 75), ('20s', 0, 20), ('+ 15', 50, 65), ('9:00', 50, 115)])
    def test_where_a_seek_lands(self, to, t, want):
        assert watch._place(to, t, 120) == pytest.approx(want)

    @pytest.mark.parametrize('to', ['', None, 'later', '1:2:3:4', '-', 'nan', '1e99'])
    def test_a_place_that_is_none(self, to):
        assert watch._place(to, 50, 120) is None

    def test_her_own_skip_is_told_as_hers(self, armed, said):
        armed.play(25)
        armed.beat()
        was = armed.t
        words, ok = watch.control(CHAT, 'seek', to='+60', wait=0)
        assert ok and said[-1][2]['t'] == pytest.approx(was + 60)
        armed.beat(moved=60)                                        # the board did it: the film is there now
        w = _w()
        assert w['jump_by'] == 'her'
        text = armed.her_next_line()
        assert 'You skipped ahead' in text and 'Your person' not in text
        assert w['jump'] is None and w['jump_by'] is None

    def test_a_skip_from_the_persons_own_remote_is_told_as_theirs(self, armed, said):
        """The room's page as a remote, a board's places: the same door as her tool, their hand."""
        armed.play(25)
        armed.beat()
        words, ok = watch.control(CHAT, 'seek', to='+60', wait=0, by='person')
        assert ok
        armed.beat(moved=60)
        assert _w()['jump_by'] is None
        text = armed.her_next_line()
        assert 'Your person skipped' in text and 'You skipped' not in text

    def test_a_skip_of_the_persons_long_after_hers_is_theirs(self, armed, said):
        armed.play(10)
        watch.control(CHAT, 'seek', to='+5', wait=0)                # a move too small to be a jump: nothing to tell
        armed.clock['now'] += watch.HER_SEEK_S + 1
        armed.beat(moved=0)
        armed.beat(moved=60)
        assert watch._watch[watch._key(CHAT)]['jump_by'] is None


class TestTheRoomsSettings:
    """Her gap and the sheet's frame count were this game's own settings until 2026-12-31. They are the
    room's now (the sidebar's Cadence): what a person had set is carried over once."""

    @pytest.fixture
    def gc(self, monkeypatch):
        import copy
        import sys
        blob = {}
        mod = types.ModuleType('gameroom_core')
        mod.store = types.SimpleNamespace(get=lambda key, default=None: copy.deepcopy(blob.get(key, default)),
                                          save=lambda key, value: blob.__setitem__(key, copy.deepcopy(value)))
        mod.game_room_overrides = lambda gid: dict((blob.get(f'gamecfg:{gid}') or {}).get('_room') or {})

        def save(gid, patch):
            blob.setdefault(f'gamecfg:{gid}', {}).setdefault('_room', {}).update(patch)
        mod.save_game_room_overrides = save
        mod.effective_for_chat = lambda chat: dict(blob.get('effective') or {})
        monkeypatch.setitem(sys.modules, 'gameroom_core', mod)
        monkeypatch.setattr(watch, '_carried', False)
        return blob

    def test_what_a_person_had_set_moves_to_the_games_cadence_once(self, gc):
        gc['gamecfg:movie-night'] = {'gap_min': 60, 'gap_max': 900, 'cells': 4, 'duck': 40}
        assert watch.carry_over() is True
        assert gc['gamecfg:movie-night'] == {'duck': 40, '_room': {'cadence_min': 60.0, 'cadence_max': 900.0, 'frames_per_tick': 4.0}}
        assert watch.carry_over() is False
        watch._carried = False
        assert watch.carry_over() is False and gc['gamecfg:movie-night']['_room']['cadence_min'] == 60.0

    def test_defaults_are_not_carried_and_what_the_room_already_has_is_kept(self, gc):
        gc['gamecfg:movie-night'] = {'gap_min': 120, 'gap_max': 600, 'cells': 6, '_room': {'cadence_max': 300}}
        assert watch.carry_over() is False
        assert gc['gamecfg:movie-night'] == {'_room': {'cadence_max': 300}}          # the old keys are gone all the same

    def test_no_picture_becomes_the_rooms_show_screen_off(self, gc):
        gc['gamecfg:movie-night'] = {'cells': 0}
        assert watch.carry_over() is True and gc['gamecfg:movie-night'] == {'_room': {'send_frames': False}}

    def test_nothing_saved_nothing_done(self, gc):
        assert watch.carry_over() is False and 'gamecfg:movie-night' not in gc
        gc['gamecfg:movie-night'] = {'duck': 30, 'listen': 'off'}
        watch._carried = False
        assert watch.carry_over() is False and gc['gamecfg:movie-night'] == {'duck': 30, 'listen': 'off'}

    def test_the_sheet_of_a_spoken_turn_is_sized_by_the_room_too(self, gc):
        assert watch._sheet_of('any') == (6, eyes.CELL_W)
        gc['effective'] = {'send_frames': True, 'frames_per_tick': 3, 'frame_short_edge_px': 384}
        assert watch._sheet_of('any') == (3, 384)
        gc['effective'] = {'send_frames': False, 'frames_per_tick': 3}
        assert watch._sheet_of('any')[0] == 0


def test_core_is_told_to_ask_this_module_and_told_to_stop(monkeypatch):
    from core import perception
    monkeypatch.setattr(watch, '_heard', False)
    watch.listen()
    assert watch.showing in perception._sources and watch._heard is True
    watch.listen()
    assert perception._sources.count(watch.showing) == 1
    watch.listen(False)
    assert watch.showing not in perception._sources and watch._heard is None


def test_a_module_told_to_stop_is_not_put_back_by_a_late_beat(room):
    """The plugin is unloading and a beat still lands (a cast's own player): the old module's showing()
    must not be registered again, in front of the one loaded after it."""
    from core import perception
    watch.listen(False)
    room.beat()
    assert watch.showing not in perception._sources


def test_a_showing_that_fails_is_quiet_never_not_mine(armed, monkeypatch):
    """Core reads a source that raised as "not mine" and runs her turn on an empty table."""
    from core import perception
    armed.play(10)
    monkeypatch.setattr(watch, '_frames', lambda *a, **k: 1 / 0)
    assert watch.showing(CHAT, {'send_frames': True, 'frames_per_tick': 4}) is perception.QUIET
    assert watch.showing('some-other-chat', {}) is None


def test_a_private_sessions_film_is_not_named_in_the_log(armed, monkeypatch, caplog):
    armed.play(10)
    monkeypatch.setattr(watch, '_private', lambda chat: {'private_chat': True})
    with caplog.at_level('INFO'):
        assert isinstance(watch.showing(CHAT, {'send_frames': False}), dict)
    assert 'shown a film at' in caplog.text and 'Border Run' not in caplog.text and CHAT not in caplog.text


def test_the_film_line_is_for_a_persons_turn_only(armed):
    """hooks/ghost.py: a reminder or a task landing in the chat is not "your person talking to you now"."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('mn_ghost_hook', Path(watch.__file__).parent / 'hooks' / 'ghost.py')
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    armed.play(10)
    mine = types.SimpleNamespace(chat_name=CHAT, input='who is driving?', by_person=True, ghost_text=None)
    hook.ghost_inject(mine)
    assert 'Border Run' in mine.ghost_text
    task = types.SimpleNamespace(chat_name=CHAT, input='Reminder: the oven', by_person=False, ghost_text=None)
    hook.ghost_inject(task)
    assert task.ghost_text is None
    old = types.SimpleNamespace(chat_name=CHAT, input='hello', ghost_text=None)      # a core that does not say whose turn it is
    hook.ghost_inject(old)
    assert 'Border Run' in old.ghost_text


def test_a_sapphire_that_cannot_ask_is_said_once(monkeypatch, caplog):
    from core import perception
    monkeypatch.setattr(watch, '_heard', False)
    monkeypatch.delattr(perception, 'source')
    with caplog.at_level('WARNING'):
        watch.listen()
    assert watch._heard is None and 'her own lines are off' in caplog.text


# ── beside a plain chat (App View): no session, the film is an activity of that chat ──

class TestBesideAPlainChat:
    """Her main chat with the board in the column beside it. Nothing of the game is written into the
    chat's settings; what a session does is done from the board's beats."""

    @pytest.fixture
    def plain(self, room, monkeypatch):
        """Core's activity on a stand-in chat that is plain, and the Game Room's settings as the game declares them."""
        import sys
        from core import activity, cadence
        monkeypatch.setattr(activity, '_settings', lambda chat: {} if chat == CHAT else None)
        monkeypatch.setattr(activity, '_rows', lambda chat: [])
        monkeypatch.setattr(activity, 'spec', lambda plugin: {'tools': ['movie_control']} if plugin == watch.PLUGIN else None)
        monkeypatch.setattr(activity, 'label', lambda plugin: 'Movie Night')
        monkeypatch.setattr(activity, '_a_chat', lambda name: False)
        gc = types.ModuleType('gameroom_core')
        gc.game_session = lambda chat: None                      # never a Game Room session
        gc.playing = lambda chat: ({'game': watch.GAME, 'kind': 'activity'}
                                   if (activity.live(chat) or {}).get('plugin') == watch.PLUGIN else None)
        gc.cadence_spec = lambda chat: {'mode': 'timer', 'min_s': GAP, 'max_s': GAP, 'paused': False, 'send_frames': True,
                                        'frames_per_tick': 4, 'frame_short_edge_px': 512, 'every': 1, 'speak': 'browser'}
        gc.cadence_prompt = lambda chat, game_id=None: None
        gc.effective_for_chat = lambda chat: {'send_frames': True, 'frames_per_tick': 4, 'frame_short_edge_px': 512}
        monkeypatch.setitem(sys.modules, 'gameroom_core', gc)
        monkeypatch.setattr(watch, '_session', lambda chat: bool(gc.playing(chat)))
        activity._live.clear()
        activity._waits.clear()
        watch._armed.clear()
        yield room
        cadence.disarm(CHAT)
        activity._live.clear()
        activity._waits.clear()
        watch._armed.clear()

    def test_a_film_on_holds_the_activity_and_arms_her_clock_as_its_own(self, plain):
        from core import activity, cadence
        assert cadence.status(CHAT)['armed'] is False
        plain.play(10)
        on = activity.live(CHAT)
        assert on and on['plugin'] == watch.PLUGIN and on['title'] == 'Border Run (1999)'
        st = cadence.status(CHAT)
        assert st['armed'] and st['mode'] == 'timer' and st['owner'] == watch.HOLDER
        assert cadence._rec(CHAT)['activity'] == on['id']
        assert activity.lent(CHAT) == ['compact_activity', 'movie_control']        # her fold tool, and the player's

    def test_her_line_on_the_film_is_the_activitys_own_cue(self, plain, monkeypatch):
        from core import activity, cadence
        got = {}
        monkeypatch.setattr(cadence, 'run_turn', lambda chat, text, images=None, speak=None, activity=None, **k: got.update(
            chat=chat, activity=activity, text=text) or 'a line')
        plain.play(30)
        assert got['chat'] == CHAT and got['activity'] == activity.live(CHAT)['id']
        assert 'Movie Night: watching "Border Run (1999)"' in got['text']

    def test_putting_the_film_away_ends_its_record_and_her_clock_at_once(self, plain):
        from core import activity, cadence
        plain.play(10)
        assert plain.beat(vid='') == {'ok': True}
        assert activity.live(CHAT) is None and cadence.status(CHAT)['armed'] is False
        for _ in range(40):                                        # nothing is left that could ask her to speak of nothing
            plain.clock['now'] += 5
            plain.tick()
        assert plain.tries == 0

    def test_a_board_that_goes_quiet_lets_both_lapse_and_she_is_never_asked_about_nothing(self, plain, monkeypatch):
        from core import activity, cadence
        clock = plain.clock
        monkeypatch.setattr(activity, '_now', lambda: clock['now'])
        plain.play(10)
        clock['now'] += watch.BEAT_STALE_S + 10                    # the tab was closed mid-film
        for _ in range(60):
            plain.tick()
            clock['now'] += 5
        assert plain.tries == 0 and cadence.status(CHAT)['armed'] is False and activity.live(CHAT) is None

    def test_the_credits_tell_her_she_can_fold_it_and_to_offer_first(self, plain):
        plain.play(10)
        plain.t = 120
        plain.play(40, ended=True)
        text = plain.turns[-1]['text']
        assert 'the credits are rolling' in text and 'compact_activity' in text and 'do not fold it yet' in text

    def test_a_film_left_paused_comes_to_rest_and_playing_takes_it_up_again(self, plain, monkeypatch):
        """A tab left open on a paused film: the chat is a plain chat again after REST_S. (It stayed "in the
        film" for as long as the tab lived, and the next day's talk was marked, then folded, as the film's.)"""
        from core import activity, cadence
        clock = plain.clock
        monkeypatch.setattr(activity, '_now', lambda: clock['now'])
        plain.play(10)
        aid = activity.live(CHAT)['id']
        out = None
        for _ in range(int(watch.REST_S // 30) + 3):
            out = plain.beat(step=30, paused=True)
            plain.tick()
        assert out.get('rest') is True
        assert activity.live(CHAT) is None and cadence.status(CHAT)['armed'] is False
        assert watch.ghost(CHAT, 'good morning') is None               # the chat's turns carry no film either
        assert plain.tries == 0
        out = plain.beat()                                             # play is pressed
        assert 'rest' not in out and activity.live(CHAT)['id'] == aid and cadence.status(CHAT)['armed']
        assert 'Border Run' in watch.ghost(CHAT, 'where were we?')

    def test_a_finished_film_rests_too_and_talking_it_over_keeps_it_meanwhile(self, plain, monkeypatch):
        from core import activity
        clock = plain.clock
        monkeypatch.setattr(activity, '_now', lambda: clock['now'])
        plain.play(10)
        plain.t = 120
        for n in range(int(watch.REST_S * 2 // 30)):                   # an hour of talk after the credits
            plain.beat(step=30, ended=True)
            if n % 10 == 0:
                assert 'Border Run' in watch.ghost(CHAT, 'and that ending')
        assert activity.live(CHAT)
        for _ in range(int(watch.REST_S // 30) + 3):                   # then nobody says a word, the tab still open
            out = plain.beat(step=30, ended=True)
        assert out.get('rest') is True and activity.live(CHAT) is None

    def test_a_closed_tab_takes_the_film_out_of_the_chats_turns(self, plain):
        """No shelf beat ever comes from a closed tab or a sleeping laptop."""
        plain.play(10)
        assert 'Border Run' in watch.ghost(CHAT, 'who is that?')
        plain.clock['now'] += watch.BESIDE_TTL + 5
        assert watch.ghost(CHAT, 'what is for dinner?') is None

    def test_a_films_beat_still_being_handled_when_the_shelfs_comes_does_not_put_it_back(self, plain, monkeypatch):
        import threading
        from core import activity, cadence
        plain.play(10)
        real, inside, go = activity.hold, threading.Event(), threading.Event()

        def slow(*a, **k):
            inside.set()
            go.wait(5)
            return real(*a, **k)
        monkeypatch.setattr(activity, 'hold', slow)
        film = threading.Thread(target=plain.beat)
        film.start()
        assert inside.wait(5)
        shelf = threading.Thread(target=lambda: plain.beat(vid=''))
        shelf.start()
        shelf.join(0.3)
        assert shelf.is_alive()                                        # it waits its turn
        go.set()
        film.join(5)
        shelf.join(5)
        assert activity.live(CHAT) is None and cadence.status(CHAT)['armed'] is False

    def test_unloading_lets_go_of_her_clock_and_the_films_record(self, plain):
        from core import activity, cadence
        plain.play(10)
        watch.let_go()
        assert activity.live(CHAT) is None and cadence.status(CHAT)['armed'] is False
        for _ in range(30):
            plain.clock['now'] += 5
            plain.tick()
        assert plain.tries == 0

    def test_the_shelfs_beat_ends_no_other_apps_activity(self, plain, monkeypatch):
        from core import activity
        monkeypatch.setattr(activity, 'spec', lambda plugin: {})
        activity.hold(CHAT, 'another-app', 'k', 'A Game', 'page:x')
        assert plain.beat(vid='') == {'ok': True}
        assert activity.live(CHAT)['plugin'] == 'another-app'

    def test_in_the_game_room_nothing_of_this_happens(self, armed):
        """A Movie Night session of the room: the room keeps her clock, and there is no activity."""
        from core import activity
        armed.play(30)
        assert activity.live(CHAT) is None and len(armed.turns) == 1
        assert 'compact_activity' not in armed.turns[0]['text'] and watch._watch[watch._key(CHAT)]['beside'] is False

    def test_a_film_she_took_off_a_board_with_no_page_open_is_over_at_once(self, plain):
        """Her tool's stop: no page sends the shelf's beat, so watch.off does what it would."""
        from core import activity, cadence
        plain.play(10, board='glass:speaker')
        assert activity.live(CHAT) and cadence.status(CHAT)['armed']
        watch.off(CHAT)
        assert activity.live(CHAT) is None and cadence.status(CHAT)['armed'] is False

    def test_a_persons_turn_beside_a_plain_chat_is_given_the_film(self, plain):
        """The hook is asked on the "chat" surface too (the manifest says so), and answers with the film there."""
        import json
        from pathlib import Path
        manifest = json.loads((Path(watch.__file__).parent / 'plugin.json').read_text(encoding='utf-8'))
        assert set(manifest['surfaces']) == {'game', 'chat'}
        plain.play(30)
        said = watch.ghost(CHAT, 'what did he just say?')
        assert 'Border Run (1999)' in said and 'Line at' in said
        assert watch.ghost('some-other-chat', 'hello') is None          # off a film it says nothing

    def test_a_change_of_her_pace_holds_from_the_next_beat(self, plain, monkeypatch):
        """The cadence strip above the film saves the game's settings: her clock is armed with them at the
        next beat, not at the next keep-alive twenty seconds on."""
        import sys
        from core import cadence
        plain.play(10)
        assert cadence.status(CHAT)['min_s'] == GAP
        gc = sys.modules['gameroom_core']
        was = gc.cadence_spec
        monkeypatch.setattr(gc, 'cadence_spec', lambda chat: dict(was(chat), min_s=600, max_s=900))
        plain.beat()
        st = cadence.status(CHAT)
        assert st['min_s'] == 600 and st['max_s'] == 900 and st['next_in'] >= 590       # a fresh gap of the new range
        monkeypatch.setattr(gc, 'cadence_spec', lambda chat: dict(was(chat), mode='off'))
        plain.beat()
        assert cadence.status(CHAT)['armed'] is False                                   # "none": she says nothing of her own
        monkeypatch.setattr(gc, 'cadence_spec', was)
        plain.beat()
        assert cadence.status(CHAT)['armed'] is True

    def test_core_is_given_the_frames_of_the_moment_for_a_persons_turn(self, plain, monkeypatch):
        """perception.glancer: a line that did not pass the board (the chat's mic button, the wake word, a
        phone) is shown the film too. Not when no film is on, when it is at rest, or for another chat."""
        from core import perception
        assert watch.glance(CHAT) is None                                   # the shelf
        plain.play(30)
        got = watch.glance(CHAT)
        assert got and got[0]['media_type'] == 'image/jpeg' and watch.glance('another-chat') is None
        seen = []
        monkeypatch.setattr(watch, 'look', lambda chat, still=None: seen.append(still) or [{'data': 'x', 'media_type': 'image/jpeg'}])
        plain.beat(paused=True)
        watch.glance(CHAT)
        assert seen[-1] == plain.t                                          # paused: the one frame it stands on, whole
        watch._watch[watch._key(CHAT)]['rest'] = True
        assert watch.glance(CHAT) is None
        watch._watch[watch._key(CHAT)]['rest'] = False
        plain.clock['now'] += watch.BEAT_STALE_S + 1
        assert watch.glance(CHAT) is None                                   # a board nobody has heard from
        assert watch.glance in perception._glancers                         # registered with core when the plugin listens
        watch.listen(False)
        assert watch.glance not in perception._glancers


class TestSheAsksForAFilm:
    """Her movie_library tool: the film is handed to the chat's board, now or when it opens."""

    @pytest.fixture
    def said(self, monkeypatch):
        import sys
        out = []
        bus = types.ModuleType('core.event_bus')
        bus.publish = lambda name, data, **k: out.append((name, data))
        monkeypatch.setitem(sys.modules, 'core.event_bus', bus)
        watch._asked.clear()
        yield out
        watch._asked.clear()

    def test_a_board_that_is_open_is_told_at_once_and_one_that_opens_later_on_its_beat(self, room, said):
        assert watch.open_film(CHAT, room.other, wait=0) == 'asked'
        ((name, word),) = said
        assert name == 'movie_night_do' and word['chat'] == CHAT and word['do'][0]['action'] == 'open' and word['do'][0]['id'] == room.other
        shelf_beat = watch.beat(CHAT, {'id': '', 'board': 'tv'})
        assert shelf_beat['open'] == word['do'][0]                       # the board that just opened is handed it
        assert watch.beat(CHAT, {'id': '', 'board': 'tv'})['open']['n'] == word['do'][0]['n']      # the same ask: the board takes it once

    def test_a_film_already_playing_is_handed_the_ask_too_and_it_ends_when_a_board_has_the_film(self, room, said):
        room.beat()
        watch.open_film(CHAT, room.other, wait=0)
        assert room.beat()['open']['id'] == room.other                   # the bus word was missed: its next beat says it
        watch._asked[watch._key(CHAT)]['id'] = room.vid                  # (as if the film she asked for were the one this board has)
        assert 'open' not in room.beat() and watch._asked == {}

    def test_the_film_that_is_on_is_on(self, room, said):
        room.beat()
        assert watch.open_film(CHAT, room.vid, wait=0) == 'on' and said == []

    def test_she_hears_that_a_board_took_it(self, room, said):
        def board_takes_it(_s):
            room.beat()
        assert watch.open_film(CHAT, room.vid, wait=2, sleep=board_takes_it) == 'on'

    def test_an_ask_nobody_took_is_forgotten(self, room, said):
        watch.open_film(CHAT, room.other, wait=0)
        room.clock['now'] += watch.OPEN_TTL_S + 1
        assert 'open' not in watch.beat(CHAT, {'id': '', 'board': 'tv'}) and watch._asked == {}


class TestSheCastsOrStops:
    @pytest.fixture
    def said(self, monkeypatch):
        import sys
        out = []
        bus = types.ModuleType('core.event_bus')
        bus.publish = lambda name, data, **k: out.append(data['do'][0])
        monkeypatch.setitem(sys.modules, 'core.event_bus', bus)
        watch._asked.clear()
        yield out
        watch._asked.clear()

    def test_the_page_is_asked_even_when_the_film_is_on_already(self, room, said):
        """A film she put on a board is "on" at once (the board's own beats): a page of the chat must still be told, to be its remote."""
        room.beat()
        watch.ask_page(CHAT, room.vid)
        assert said[0]['action'] == 'open' and said[0]['id'] == room.vid

    def test_putting_a_film_away_tells_the_page_and_drops_what_she_asked_for(self, room, said):
        watch.ask_page(CHAT, room.other)
        assert watch.close_film(CHAT) is False and said[-1]['action'] == 'shelf' and watch._asked == {}
        room.beat()
        assert watch.close_film(CHAT) is True
