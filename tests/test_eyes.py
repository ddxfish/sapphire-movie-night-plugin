"""What is inside a film file: what it is, the sheet of frames she is shown,
the words of a subtitle track."""
import io

import pytest

import eyes

from conftest import make_film


def _brightness(jpg, cells, cols):
    """The grey of each cell of a sheet, read back: frame n was painted n*2."""
    from PIL import Image
    im = Image.open(io.BytesIO(jpg)).convert('L')
    w, h = im.size[0] // cols, im.size[1] // (-(-cells // cols))
    return [im.getpixel(((i % cols) * w + w - 12, (i // cols) * h + h - 12)) for i in range(cells)]


class TestProbe:
    def test_it_says_what_the_file_is(self, film_file):
        info = eyes.probe(film_file)
        assert info['video'] == {'codec': 'h264', 'width': 160, 'height': 90, 'pix_fmt': 'yuv420p', 'bits': 8, 'hdr': False, 'shuffled': False}
        assert 11 <= info['duration'] <= 13 and info['audio'] == [] and info['subs'] == []

    def test_a_file_that_is_no_film_raises(self, tmp_path):
        junk = tmp_path / 'junk.mkv'
        junk.write_bytes(b'not a film at all')
        with pytest.raises(Exception):
            eyes.probe(junk)


class TestSheet:
    def test_cells_close_together_are_the_very_moments_asked_for(self, film_file):
        jpg, got = eyes.sheet(film_file, [2.0, 4.0, 6.0, 8.0, 10.0, 11.0], cell_w=160)
        assert got == pytest.approx([2.0, 4.0, 6.0, 8.0, 10.0, 11.0], abs=0.11)
        seen = _brightness(jpg, 6, 3)
        assert seen == sorted(seen) and seen[0] == pytest.approx(40, abs=8) and seen[-1] == pytest.approx(220, abs=8)

    def test_far_apart_cells_are_keyframes_never_a_later_moment(self, tmp_path):
        film = make_film(tmp_path / 'long.mkv', seconds=120, fps=5, gop=50)      # a keyframe every 10 s
        asked = [25.0, 47.0, 69.0, 91.0, 118.0]
        _jpg, got = eyes.sheet(film, asked, cell_w=160)
        assert len(got) == 5 and got == sorted(got)
        assert all(g <= a + 0.11 for g, a in zip(got, asked))             # she is not shown what has not played yet
        assert got[:4] == pytest.approx([20.0, 40.0, 60.0, 90.0], abs=0.21)
        assert got[-1] == pytest.approx(118.0, abs=0.21)                  # the last cell is NOW, to the moment

    def test_one_moment_is_one_cell(self, film_file):
        jpg, got = eyes.sheet(film_file, [5.0], cell_w=160)
        from PIL import Image
        assert got == pytest.approx([5.0], abs=0.11) and Image.open(io.BytesIO(jpg)).size == (160, 90)

    def test_one_moment_whole_is_the_films_own_size_and_never_wider_than_full(self, film_file, monkeypatch):
        from PIL import Image
        v = eyes.probe(film_file)['video']
        jpg, got = eyes.sheet(film_file, [5.0], cell_w=0)
        assert got == pytest.approx([5.0], abs=0.11) and Image.open(io.BytesIO(jpg)).size == (v['width'], v['height'])
        monkeypatch.setattr(eyes, 'FULL_W', 100)
        jpg, _got = eyes.sheet(film_file, [5.0], cell_w=0)
        w, h = Image.open(io.BytesIO(jpg)).size
        assert w == 100 and h == pytest.approx(100 * v['height'] / v['width'], abs=2) and h % 2 == 0

    def test_nothing_asked_or_nothing_there_is_no_picture(self, film_file, tmp_path):
        assert eyes.sheet(film_file, []) == (None, [])
        junk = tmp_path / 'junk.mkv'
        junk.write_bytes(b'not a film at all')
        assert eyes.sheet_safely(junk, [1.0]) == (None, [])               # said in the log, not raised into the room

    def test_a_sheet_in_flight_means_no_second_one_and_a_stuck_one_is_given_up_on(self, film_file, monkeypatch):
        import time
        monkeypatch.setitem(eyes._sheet, 'since', time.time() - 5)       # one is being made
        assert eyes.sheet_safely(film_file, [1.0]) == (None, [])
        monkeypatch.setitem(eyes._sheet, 'since', time.time() - eyes.ABANDON_S - 1)   # ...and never came back
        assert eyes.sheet_safely(film_file, [1.0])[1]                    # she is not blind until a restart
        assert eyes._sheet['since'] is None

    def test_when_the_clock_runs_out_the_moment_kept_is_now(self, film_file, monkeypatch):
        monkeypatch.setattr(eyes, 'SHEET_BUDGET_S', -1.0)                 # out of time before the second cell
        _jpg, got = eyes.sheet(film_file, [2.0, 5.0, 8.0, 11.0], cell_w=160)
        assert len(got) == 1 and got[0] == pytest.approx(11.0, abs=0.2)

    def test_the_films_own_sound_is_first_and_hdr_is_said(self, tmp_path):
        info = eyes.probe(make_film(tmp_path / 'a.mkv', seconds=2, sound='ac3'))
        assert info['video']['hdr'] is False and info['audio'][0]['codec'] == 'ac3' and 'rank' not in info['audio'][0]
        rank = eyes.audio_rank
        tracks = sorted([('eng', 'disposition.comment', '', 1), ('eng', 'disposition.default', '', 2), ('jpn', 'disposition.default', '', 0),
                         ('eng', '0', 'Director Commentary', 3), ('', '0', '', 4)], key=lambda a: rank(*a))
        assert [t[3] for t in tracks] == [2, 4, 0, 1, 3]                  # the English default, then untagged, then other tongues; asides last


class TestSubtitleTracks:
    def test_the_words_of_a_packet(self):
        assert eyes._packet_text('subrip', b'<i>Hello</i>\nthere') == 'Hello there'
        assert eyes._packet_text('ass', b'12,0,Default,,0,0,0,,{\\an8\\i1}Two\\Nlines, with a comma') == 'Two lines, with a comma'
        assert eyes._packet_text('ass', b'3,0,Default,,0,0,0,,{\\p1}m 0 0 l 10 0{\\p0}') == ''
        assert eyes._packet_text('mov_text', b'\x00\x05Hello' + b'\x00\x00\x00\x0cstyl') == 'Hello'
        assert eyes._packet_text('mov_text', b'\x00') == ''

    def test_she_reads_the_full_english_track(self):
        subs = [{'index': 2, 'text': True, 'forced': True, 'lang': 'eng'},
                {'index': 3, 'text': True, 'forced': False, 'lang': 'fre'},
                {'index': 4, 'text': True, 'forced': False, 'lang': 'eng'},
                {'index': 5, 'text': False, 'forced': False, 'lang': 'eng'}]
        assert eyes.pick_sub({'subs': subs}) == 4
        assert eyes.pick_sub({'subs': subs[:2]}) == 3                      # a full foreign track before a forced one
        assert eyes.pick_sub({'subs': subs[3:]}) is None                   # pictures only: nothing she can read
        assert eyes.pick_sub({}) is None

    def test_cues_read_once_are_kept_beside_the_cache(self, tmp_path, monkeypatch):
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        assert eyes.cached_cues('film:10:20') is None
        cues = [{'start': 1.0, 'end': 2.0, 'text': 'Café'}]
        eyes.keep_cues('film:10:20', cues)
        assert eyes.cached_cues('film:10:20') == cues
        assert eyes.cached_cues('film:11:20') is None                      # the file changed: not its cues

    def test_clock(self):
        assert [eyes.clock(s) for s in (0, 59, 61, 3600, 3725.9, None, -4)] == ['0:00', '0:59', '1:01', '1:00:00', '1:02:05', '0:00', '0:00']
