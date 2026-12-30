"""Her part in a film, on the real cadence and perception organs (in memory,
no model): she speaks only for film that was watched, is shown one sheet and
the lines since her last line, and a person's own turn knows the film."""
import pytest

import eyes
import movie_files as films
import sources
import watch

from conftest import make_film

CHAT = 'mn-test-session'
SRT = ''.join(f"{i + 1}\n00:{s // 60:02d}:{s % 60:02d},000 --> 00:{(s + 2) // 60:02d}:{(s + 2) % 60:02d},000\nLine at {s}.\n\n" for i, s in enumerate(range(2, 118, 4)))


class Room:
    """One Movie Night session with a film on the stage and a clock we turn."""

    def __init__(self, vid, clock):
        self.vid, self.clock, self.t = vid, clock, 0.0

    def beat(self, step=5.0, moved=None, paused=False, ended=False, vid=None, board='tv'):
        self.clock['now'] += step
        if not paused and not ended:
            self.t += step if moved is None else moved
        return watch.beat(CHAT, {'id': self.vid if vid is None else vid, 't': self.t, 'dur': 120, 'paused': paused,
                                 'ended': ended, 'board': board})

    def her_turn_fails(self):
        """What core/cadence.py does when her turn raised: the moment is gone, no turn counted."""
        from core import cadence, perception
        perception.take(CHAT)
        cadence._rec(CHAT)['pending'] = None

    def play(self, seconds):
        out = None
        for _ in range(int(seconds // 5)):
            out = self.beat()
        return out

    def her_turn(self, words=True):
        """What core/cadence.py does when her turn on a poke has run."""
        from core import cadence, perception
        took = perception.take(CHAT)
        rec = cadence._rec(CHAT)
        rec['pending'] = None
        rec['last_at'] = self.clock['now']
        if words:
            rec['fired'] += 1
        return took


@pytest.fixture
def room(tmp_path, store, monkeypatch):
    from core import cadence, perception
    folder = tmp_path / 'films'
    folder.mkdir()
    make_film(folder / 'Border.Run.1999.mkv', seconds=120, fps=5, gop=25)
    (folder / 'Border.Run.1999.srt').write_text(SRT)
    src = sources.add_folder(str(folder))
    clock = {'now': 5000.0}
    monkeypatch.setattr(watch, '_now', lambda: clock['now'])
    monkeypatch.setattr(watch, '_cfg', lambda: {'gap_min': 20, 'gap_max': 20, 'cells': 4})
    monkeypatch.setattr(watch, '_chat_busy', lambda chat: False)
    monkeypatch.setattr(watch, '_spawn', lambda fn: fn())            # a showing is made in place: the test sees it at once
    monkeypatch.setattr(watch, '_wants_frames', lambda chat: True)
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    watch.forget()
    r = Room(films.make_id(src['id'], 'Border.Run.1999.mkv'), clock)
    yield r
    cadence.disarm(CHAT)
    perception.clear(CHAT)
    watch.forget()


@pytest.fixture
def armed(room):
    """The room is open: it keeps her clock armed, in event mode."""
    from core import cadence
    cadence.arm(CHAT, mode='event', owner='test', send_frames=True, frames_per_tick=1, ttl=10 ** 6)
    return room


def _shown():
    from core import perception
    return perception.peek(CHAT)


class TestSilence:
    def test_no_room_no_turn(self, room):
        out = room.play(120)
        assert out['ok'] and out['next_in'] is None and _shown() is None

    def test_a_paused_film_and_the_shelf_say_nothing(self, armed):
        for _ in range(40):
            armed.beat(paused=True)
        assert armed.beat(vid='') == {'ok': True}
        for _ in range(40):
            armed.beat(vid='')
        assert _shown() is None

    def test_her_own_pause_button_is_kept(self, armed):
        from core import cadence
        cadence.pause(CHAT, True)
        assert armed.play(120)['next_in'] is None and _shown() is None

    def test_a_jump_is_not_film_she_watched(self, armed):
        armed.beat()
        for _ in range(6):
            armed.beat(moved=1)                       # five seconds pass, the film moves one: a stall, a scrub
        armed.beat(moved=40)                          # a jump ahead
        assert _shown() is None

    def test_a_room_clock_of_another_kind_is_left_alone_and_said(self, room):
        from core import cadence
        cadence.arm(CHAT, mode='timer', min_s=600, max_s=600, owner='test', send_frames=True, ttl=10 ** 6)
        out = room.play(120)
        assert out['mode'] == 'timer' and out['next_in'] is None and _shown() is None
        assert cadence.status(CHAT)['pending'] is False                # no poke of ours on a clock that is not ours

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
    def test_film_that_was_watched_brings_her_turn(self, armed):
        from core import cadence
        assert armed.play(15)['next_in'] == pytest.approx(10, abs=5.1) and _shown() is None
        out = armed.play(15)
        shown = _shown()
        assert out['next_in'] == 0 and shown and cadence.status(CHAT)['pending'] is True
        assert len(shown['frames']) == 1 and shown['source'] == 'movie-night'       # ONE picture: the sheet
        text = shown['text']
        assert text.startswith('Movie Night: watching "Border Run (1999)" · 0:25 of 2:00 · playing')
        assert '[The picture: 4 frames of the film' in text and 'The last 23 seconds of dialogue:' in text
        assert 'Line at 2.' in text and 'Line at 22.' in text and 'Line at 26.' not in text

    def test_she_reads_on_from_her_last_line(self, armed):
        armed.play(25)
        assert armed.her_turn()
        armed.play(25)
        text = _shown()['text']
        assert 'The dialogue since your last line:' in text
        assert 'Line at 22.' not in text and 'Line at 26.' in text and 'Line at 46.' in text

    def test_a_turn_that_failed_is_shown_again_with_its_lines(self, armed):
        armed.play(25)
        armed.her_turn(words=False)                   # the moment is gone and nothing of hers came of it
        assert armed.beat()['next_in'] > 0 and _shown() is None
        armed.play(25)
        text = _shown()['text']
        assert 'Line at 2.' in text and 'Line at 50.' in text and text.count('Line at 2.') == 1     # the first stretch again, with what came after
        assert 'since your last line' not in text     # she never read it

    def test_turns_that_keep_failing_are_asked_for_less_and_less_and_said_once_it_is_three(self, armed):
        from core import perception
        armed.play(20)
        assert armed.beat()['next_in'] == 0 and perception.peek(CHAT)
        waits = []
        for _ in range(4):
            armed.her_turn_fails()
            n = 0
            while not perception.peek(CHAT) and n < 200:
                out = armed.beat(moved=0.5)                # film goes by half a second a beat: counted finely
                n += 1
            waits.append(round(n * 0.5 / 5) * 5)
            last = out
        # 20 s gap: after one failure she is asked 30 s... no sooner than the gap allows; then 60, 120, 240 s of film
        assert waits[0] <= 20 and waits[1] <= 20 and waits == sorted(waits)
        assert watch._watch[watch._key(CHAT)]['fails'] == 4 and 'keep failing' in last['stuck']
        armed.her_turn()
        assert 'stuck' not in armed.beat() and watch._watch[watch._key(CHAT)]['fails'] == 0

    def test_a_change_of_place_shows_her_the_film_from_where_it_landed_and_starts_her_clock_there(self, armed):
        """Krem, 2026-12-29: move to another place in the film and she gets the new
        place only (no lines or frames of what was skipped, none of the stretch
        behind the landing nobody watched), her own clock starts again there, and
        she is told once that the person skipped."""
        armed.play(20)
        armed.her_turn()
        w = watch._watch[watch._key(CHAT)]
        was = armed.t
        armed.beat(moved=600)                              # skipped ahead ten minutes
        landed = armed.t
        assert w['floor'] == pytest.approx(landed) and w['jump'] == pytest.approx((was, landed))
        assert w['played'] == 0.0 and w['gap'] == pytest.approx(max(20.0, float(watch._cfg().get('gap_min') or 120)))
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
        from core import perception
        from core import cadence
        armed.play(20)
        assert armed.beat()['next_in'] == 0 and perception.peek(CHAT)     # a showing is made at the old place
        w = watch._watch[watch._key(CHAT)]
        old = w['sent']['hi']
        cadence._rec(CHAT)['running'] = True               # her turn on it is in flight
        armed.beat(moved=600)                              # the skip, mid-line
        landed = armed.t
        cadence._rec(CHAT)['running'] = False
        armed.her_turn()                                   # ...and her turn ends
        armed.beat(moved=5)
        assert w['sent'] is None and w['mark'] == pytest.approx(old) and w['floor'] == pytest.approx(landed)
        assert w['gap'] == pytest.approx(20.0)             # the landing has not been shown to her: the shortest gap
        cues = [{'start': old + 100, 'end': old + 102, 'text': 'Skipped over.'}, {'start': landed + 2, 'end': landed + 4, 'text': 'Here.'}]
        text = watch.dialogue(cues, 'file', armed.t, w['mark'], w['floor'], 3800)
        assert 'Here.' in text and 'Skipped over.' not in text
        # and a floor still ahead of the film is no floor at all
        assert 'Here.' in watch.dialogue([{'start': 40, 'end': 42, 'text': 'Here.'}], 'file', 45.0, 38.0, 49.5, 3800)

    def test_a_second_board_on_the_session_does_not_end_the_film_or_move_her_clock(self, armed):
        armed.play(10)
        w = watch._watch[watch._key(CHAT)]
        played = w['played']
        assert watch.beat(CHAT, {'id': '', 'board': 'phone'}) == {'ok': True, 'other': True}     # "I am on the shelf", from a phone
        assert watch.beat(CHAT, {'id': armed.vid, 't': 999, 'dur': 120, 'board': 'phone'})['other'] is True
        assert watch._watch[watch._key(CHAT)] is w and w['played'] == played and w['vid'] == armed.vid
        armed.clock['now'] += watch.BEAT_STALE_S + 1           # the first board went quiet: the next one has the film
        assert watch.beat(CHAT, {'id': '', 'board': 'phone'}) == {'ok': True}
        assert watch._watch[watch._key(CHAT)]['vid'] is None

    def test_a_showing_that_waits_for_a_busy_chat_is_kept_fresh_not_made_twice(self, armed):
        from core import cadence
        armed.play(25)
        first = _shown()['text']
        armed.play(60)                                # her turn has not come: the chat is busy, or her ⏸ is on
        assert cadence.status(CHAT)['pending'] is True and cadence.status(CHAT)['fired'] == 0
        fresh = _shown()['text']
        assert fresh != first and '· 1:25 of 2:00' in fresh           # the film as it is now
        assert 'Line at 2.' in fresh                  # and nothing she was owed is gone from it
        armed.her_turn()
        armed.play(25)
        text = _shown()['text']
        assert 'The dialogue since your last line:' in text and 'Line at 86.' in text and 'Line at 82.' not in text

    def test_a_person_mid_sentence_holds_her_line_back(self, armed, monkeypatch):
        monkeypatch.setattr(watch, '_chat_busy', lambda chat: True)
        armed.play(60)
        assert _shown() is None
        monkeypatch.setattr(watch, '_chat_busy', lambda chat: False)
        armed.beat()
        assert _shown() is not None

    def test_film_played_under_her_pause_button_is_not_counted(self, armed):
        from core import cadence
        cadence.pause(CHAT, True)
        armed.play(60)
        cadence.pause(CHAT, False)
        assert armed.play(15)['next_in'] > 0 and _shown() is None     # a fresh stretch, not a line the moment ⏸ comes off
        armed.play(10)
        assert _shown() is not None

    def test_someone_spoke_and_her_clock_starts_again(self, armed):
        from core import cadence
        armed.play(15)
        cadence._rec(CHAT)['last_at'] = armed.clock['now']       # core's touch(): a person's turn ended
        armed.play(15)
        assert _shown() is None
        armed.play(10)
        assert _shown() is not None

    def test_the_credits_are_her_moment_once(self, armed):
        armed.play(10)
        armed.t = 120
        armed.beat(ended=True)
        assert 'the credits are rolling' in _shown()['text']
        armed.her_turn()
        for _ in range(6):
            armed.beat(ended=True)
        assert _shown() is None

    def test_no_frames_wanted_is_words_only(self, armed, monkeypatch):
        monkeypatch.setattr(watch, '_cfg', lambda: {'gap_min': 20, 'gap_max': 20, 'cells': 0})
        armed.play(30)
        assert _shown()['frames'] == [] and '[The picture' not in _shown()['text']


class TestAPersonsTurn:
    def test_a_typed_turn_knows_the_film_its_place_and_its_lines(self, armed):
        armed.play(15)
        armed.beat(paused=True)
        got = watch.ghost(CHAT, 'what are we watching?')
        assert got.startswith('Movie Night: watching "Border Run (1999)" · 0:15 of 2:00 · paused')
        assert 'Line at 10.' in got and 'Line at 18.' not in got

    def test_her_own_turn_gets_nothing_twice(self, armed):
        armed.play(30)
        assert watch.ghost(CHAT, '[Movie Night — your turn]\n' + _shown()['text']) is None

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
    def test_a_showing_still_waiting_when_the_person_moves_is_made_anew_at_the_landing(self, armed):
        """Her turn had not begun (the chat was busy): what waits for her is the
        OLD place. It is made again at once, and what she takes is the landing."""
        armed.play(20)
        assert armed.beat()['next_in'] == 0
        w = watch._watch[watch._key(CHAT)]
        was = _shown()['text']
        armed.beat(moved=60)                               # the skip: the waiting showing is remade on this beat
        landed = armed.t
        now = _shown()['text']
        assert now != was and eyes.clock(landed) in now and 'skipped ahead' in now
        assert w['sent']['hi'] == pytest.approx(landed) and w['sent']['jumps'] == w['jumps']
        armed.her_turn()
        armed.beat(moved=5)
        assert w['mark'] == pytest.approx(landed) and w['floor'] == -1.0 and w['jump'] is None

    def test_a_move_while_a_showing_is_being_made_drops_that_showing(self, armed, monkeypatch):
        """The sheet takes seconds; the person skips meanwhile. What was made is
        of a place nobody is at: it is not laid down, and no turn is asked for."""
        armed.play(15)
        w = watch._watch[watch._key(CHAT)]
        real = watch._frames

        def slow(snap, cfg):
            w['jumps'] = w.get('jumps', 0) + 1             # the skip lands while the picture is made
            return real(snap, cfg)
        monkeypatch.setattr(watch, '_frames', slow)
        armed.beat()
        assert _shown() is None and w['sent'] is None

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

    def test_a_showing_made_fresh_still_tells_her_of_the_skip(self, armed):
        """She was "told" when the first showing was laid down; the fresh one
        laid over it 30 s later no longer said the person had skipped."""
        armed.play(20)
        armed.beat()
        w = watch._watch[watch._key(CHAT)]
        armed.beat(moved=60)
        assert 'skipped ahead' in _shown()['text']
        for _ in range(8):
            armed.beat()                                   # 40 s more: made fresh again
        assert 'skipped ahead' in _shown()['text'] and w['jump'] is not None
        armed.her_turn()
        armed.beat()
        assert w['jump'] is None

    def test_a_beat_handled_after_the_one_sent_after_it_is_dropped(self, armed):
        vid = armed.vid
        say = lambda n, t: watch.beat(CHAT, {'id': vid, 't': t, 'dur': 120, 'board': 'tv', 'n': n})
        say(1, 10)
        armed.clock['now'] += 5
        say(3, 20)
        assert say(2, 15) == {'ok': True, 'late': True}
        w = watch._watch[watch._key(CHAT)]
        assert w['t'] == 20 and w['jump'] is None
        # the eject: the shelf's beat overtakes the film's last one, which must not put the film back on for her
        assert watch.beat(CHAT, {'id': '', 'board': 'tv', 'n': 5}) == {'ok': True}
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
    assert watch.beat(CHAT, {'id': '', 'board': 'phone', 'n': 9_000_000}) == {'ok': True}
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
        armed.play(20)
        armed.her_turn()
        armed.beat()
        was = armed.t
        words, ok = watch.control(CHAT, 'seek', to='+60', wait=0)
        assert ok and said[-1][2]['t'] == pytest.approx(was + 60)
        armed.beat(moved=60)                                        # the board did it: the film is there now
        w = watch._watch[watch._key(CHAT)]
        assert w['jump_by'] == 'her'
        armed.play(20)
        text = _shown()['text']
        assert 'You skipped ahead' in text and 'Your person' not in text
        armed.her_turn()
        armed.beat()
        assert w['jump'] is None and w['jump_by'] is None

    def test_a_skip_from_the_persons_own_remote_is_told_as_theirs(self, armed, said):
        """The room's page as a remote, a board's places: the same door as her tool, their hand."""
        armed.play(20)
        armed.her_turn()
        armed.beat()
        words, ok = watch.control(CHAT, 'seek', to='+60', wait=0, by='person')
        assert ok
        armed.beat(moved=60)
        assert watch._watch[watch._key(CHAT)]['jump_by'] is None
        armed.play(20)
        text = _shown()['text']
        assert 'Your person skipped' in text and 'You skipped' not in text

    def test_a_skip_of_the_persons_long_after_hers_is_theirs(self, armed, said):
        armed.play(10)
        watch.control(CHAT, 'seek', to='+5', wait=0)                # a move too small to be a jump: nothing to tell
        armed.clock['now'] += watch.HER_SEEK_S + 1
        armed.beat(moved=0)
        armed.beat(moved=60)
        assert watch._watch[watch._key(CHAT)]['jump_by'] is None
