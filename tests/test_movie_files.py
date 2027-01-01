"""Movie Night, server half: a film by its name alone. The ids, the titles,
the subtitle file beside it, the walk of one folder, the engine's one verb."""
import importlib.util
import os
from pathlib import Path

import pytest

_ROOT = Path(__file__).absolute().parent.parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def films():
    import movie_files
    return movie_files


class TestIds:
    def test_roundtrip(self, films):
        vid = films.make_id('movies', 'Classics/Metropolis (1927).mp4')
        assert films.parse_id(vid) == ('movies', 'Classics/Metropolis (1927).mp4')
        assert '=' not in vid and '/' not in vid

    @pytest.mark.parametrize('raw', ['movies/../etc/passwd', 'movies//x.mp4', 'movies/./x.mp4', 'Books/x.mp4',
                                     'movies/', '/etc/passwd', 'movies/a\\b.mp4', 'movies/x\x00.mp4'])
    def test_bad_paths_are_refused(self, films, raw):
        import base64
        vid = base64.urlsafe_b64encode(raw.encode()).decode().rstrip('=')
        assert films.parse_id(vid) is None

    def test_junk_ids_are_refused(self, films):
        for junk in ('', None, 'not base64!!', 'a' * 2001, '../x'):
            assert films.parse_id(junk) is None

    def test_a_source_id_is_short_lowercase_letters_and_digits(self, films):
        assert films.parse_id(films.make_id('f1a2b3c4', 'x.mp4')) == ('f1a2b3c4', 'x.mp4')
        for sid in ('Movies', 'a b', 'x' * 25, 'a.b'):
            assert films.parse_id(films.make_id(sid, 'x.mp4')) is None

    def test_media_types(self, films):
        assert films.media_type('a.MP4') == 'video/mp4'
        assert films.media_type('a.mkv') == 'video/x-matroska'
        assert films.media_type('a.bin') == 'application/octet-stream'


class TestTitles:
    @pytest.mark.parametrize('name, want', [
        ('The.Thing.1982.1080p.BluRay.mkv', 'The Thing (1982)'),
        ('Metropolis (1927).mp4', 'Metropolis (1927)'),
        ('Blade Runner 2049 (2017).mkv', 'Blade Runner 2049 (2017)'),
        ('Show.S01E01.Pilot.mkv', 'Show S01E01 Pilot'),
        ('home_video.mp4', 'home video'),
        ('2001.A.Space.Odyssey.1968.mkv', '2001 A Space Odyssey (1968)'),
    ])
    def test_title_of(self, films, name, want):
        assert films.title_of(name) == want


SRT = """﻿1
00:00:01,000 --> 00:00:04,500
<i>Hello there.</i>

2
00:00:05,000 --> 00:00:06,000
{\\an8}Two lines
of a cue

3
01:02:03,4 --> 01:02:04.000
Odd stamps

broken block without times
"""


class TestSubs:
    def test_parse_srt_strips_tags_joins_lines_and_sorts(self, films):
        cues = films.parse_subs(SRT)
        assert cues == [
            {'start': 1.0, 'end': 4.5, 'text': 'Hello there.'},
            {'start': 5.0, 'end': 6.0, 'text': 'Two lines of a cue'},
            {'start': 3723.4, 'end': 3724.0, 'text': 'Odd stamps'},
        ]

    def test_parse_vtt_without_hours(self, films):
        cues = films.parse_subs('WEBVTT\n\n00:01.000 --> 00:02.000\nShort\n')
        assert cues == [{'start': 1.0, 'end': 2.0, 'text': 'Short'}]

    def test_to_vtt(self, films):
        vtt = films.to_vtt([{'start': 1.0, 'end': 4.5, 'text': 'A & B <ok>'}])
        assert vtt.startswith('WEBVTT\n\n00:00:01.000 --> 00:00:04.500\nA &amp; B &lt;ok>\n')

    def test_read_text_handles_bom_and_cp1252(self, films, tmp_path):
        p = tmp_path / 'a.srt'
        p.write_bytes('﻿café'.encode('utf-8'))
        assert films.read_text(p) == 'café'
        p.write_bytes('café — ok'.encode('cp1252'))
        assert films.read_text(p) == 'café — ok'

    def test_sub_path_prefers_exact_then_english(self, films, tmp_path):
        v = tmp_path / 'film.mkv'
        v.write_bytes(b'x')
        assert films.sub_path(v) is None
        (tmp_path / 'film.fr.srt').write_text('')
        assert films.sub_path(v).name == 'film.fr.srt'
        (tmp_path / 'film.en.srt').write_text('')
        assert films.sub_path(v).name == 'film.en.srt'
        (tmp_path / 'film.srt').write_text('')
        assert films.sub_path(v).name == 'film.srt'


class TestEngine:
    def test_at_remembers_where_you_are_and_refuses_junk(self):
        eng = _load('movie_engine_under_test', _ROOT / 'games' / 'movie-night' / 'engine.py')
        st = eng.new_session(cfg={})
        assert st['watching'] is None and eng.whose_turn(st) == 'player'
        eng.apply_action(st, 'player', 'at', {'id': 'abc', 'title': 'T', 't': '42.7', 'dur': 100})
        assert st['watching'] == {'id': 'abc', 'title': 'T', 't': 42.7, 'dur': 100.0, 'done': False}
        eng.apply_action(st, 'player', 'at', {'id': 'abc', 't': 5, 'began': 1798690000000})
        assert st['watching']['began'] == 1798690000000                  # when the film was first started: its token report counts from there
        eng.apply_action(st, 'player', 'at', {'id': 'abc', 't': 5, 'began': 'soon'})
        assert 'began' not in st['watching']
        eng.apply_action(st, 'player', 'at', {'id': 'abc', 't': 0, 'done': True})
        assert st['watching']['done'] is True
        eng.apply_action(st, 'player', 'at', {})
        assert st['watching'] is None
        with pytest.raises(Exception):
            eng.apply_action(st, 'player', 'at', {'id': 'abc', 't': 'soon'})
        with pytest.raises(Exception):
            eng.apply_action(st, 'player', 'dance', {})
        assert eng.redact(st) == st


class TestSubtitleMatching:
    def _film(self, tmp_path, *subs):
        video = tmp_path / 'Alien.mp4'
        video.write_bytes(b'x')
        for name in subs:
            (tmp_path / name).write_text('1\n00:00:01,000 --> 00:00:02,000\nHi\n')
        return video

    def test_the_full_track_beats_a_forced_one(self, films, tmp_path):
        video = self._film(tmp_path, 'Alien.en.forced.srt', 'Alien.en.srt')
        assert films.sub_path(video).name == 'Alien.en.srt'

    def test_another_films_subtitles_are_not_this_films(self, films, tmp_path):
        video = self._film(tmp_path, 'Alien.Resurrection.srt', 'Alien.Covenant.2017.en.srt', 'Aliens.srt')
        assert films.sub_path(video) is None
        out = []
        films.walk(films.Local(tmp_path), '', 'f1', 0, out)
        assert out[0]['subs'] is None            # none beside it: not known yet, a track may be inside the file

    def test_plain_name_first_then_english_then_the_rest(self, films, tmp_path):
        video = self._film(tmp_path, 'Alien.fr.srt', 'Alien.eng.sdh.srt')
        assert films.sub_path(video).name == 'Alien.eng.sdh.srt'
        (tmp_path / 'ALIEN.SRT').write_text('x')
        assert films.sub_path(video).name == 'ALIEN.SRT'
        other = tmp_path / 'b'
        other.mkdir()
        assert films.sub_path(self._film(other, 'Alien.pt-br.vtt')).name == 'Alien.pt-br.vtt'


class TestSubtitleText:
    def test_utf16_is_read_by_its_bom(self, films, tmp_path):
        p = tmp_path / 'a.srt'
        p.write_bytes('1\r\n00:00:01,000 --> 00:00:02,000\r\nCafé\r\n'.encode('utf-16'))
        assert films.parse_subs(films.read_text(p)) == [{'start': 1.0, 'end': 2.0, 'text': 'Café'}]

    def test_two_cues_with_no_blank_line_between_are_two_cues(self, films):
        cues = films.parse_subs('3\n00:00:03,000 --> 00:00:04,000\nrun on\n4\n00:00:05,000 --> 00:00:06,000\nnext\n')
        assert [c['text'] for c in cues] == ['run on', 'next']

    def test_an_arrow_in_the_words_does_not_reach_the_browser_as_a_timing_line(self, films):
        cues = films.parse_subs('1\n00:00:01,000 --> 00:00:02,000\nGo --> there\n')
        assert cues[0]['text'] == 'Go --> there'
        body = films.to_vtt(cues).split('\n')
        assert sum('-->' in line for line in body) == 1 and 'Go → there' in body

    def test_a_long_font_tag_is_stripped(self, films):
        cues = films.parse_subs('1\n00:00:01,000 --> 00:00:02,000\n<font face="Arial" size="20" color="#ffffff">Hello</font>\n')
        assert cues[0]['text'] == 'Hello'


def test_a_releases_subs_folder_is_found(tmp_path):
    """A film Krem watched, 2026-12-29: `Film.mp4` with `Subs/2_English.srt` beside
    it is how a release ships subtitles, and nothing was found there. The
    folder is read: a season's `Subs/<episode>/`, a file with the film's own
    name, or, when the film is the only video in its folder, the best file by
    its own name. A file beside the film with its name still wins."""
    import movie_files as films
    solo = tmp_path / 'Night.Harbor.1983'
    (solo / 'Subs').mkdir(parents=True)
    (solo / 'Night.Harbor.1983.mp4').write_bytes(b'x')
    for name in ('4_French.srt', '3_English.srt', '2_English.srt', '5_Forced.English.srt', 'readme.txt', '6_fr.srt'):
        (solo / 'Subs' / name).write_text('1\n00:00:01,000 --> 00:00:02,000\nHi.\n')
    fs = films.Local(solo)
    assert films.sub_beside(fs, 'Night.Harbor.1983.mp4') == 'Subs/2_English.srt'           # English, full, first by name
    assert films._free_rank('6_fr.srt')[1] == 2 and films._free_rank('Do.It.Right.srt')[1] == 1 and films._free_rank('2_English.srt')[1] == 0
    assert films._free_rank('readme.txt') is None
    (solo / 'Night.Harbor.1983.en.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\nBeside.\n')
    assert films.sub_beside(fs, 'Night.Harbor.1983.mp4') == 'Night.Harbor.1983.en.srt'         # its own, beside it: first
    # several films share a folder: a loose file in Subs is nobody's, one with a film's name is that film's
    many = tmp_path / 'films'
    (many / 'Subtitles').mkdir(parents=True)
    for name in ('Alien.mkv', 'Aliens.mkv'):
        (many / name).write_bytes(b'x')
    (many / 'Subtitles' / '2_English.srt').write_text('x')
    fs = films.Local(many)
    assert films.sub_beside(fs, 'Alien.mkv') is None
    (many / 'Subtitles' / 'Aliens.eng.srt').write_text('x')
    assert films.sub_beside(fs, 'Aliens.mkv') == 'Subtitles/Aliens.eng.srt' and films.sub_beside(fs, 'Alien.mkv') is None
    # a season: Subs/<episode>/
    season = tmp_path / 'Show.S01'
    (season / 'Subs' / 'Show.S01E02').mkdir(parents=True)
    for name in ('Show.S01E01.mkv', 'Show.S01E02.mkv'):
        (season / name).write_bytes(b'x')
    (season / 'Subs' / 'Show.S01E02' / '2_English.srt').write_text('x')
    fs = films.Local(season)
    assert films.sub_beside(fs, 'Show.S01E02.mkv') == 'Subs/Show.S01E02/2_English.srt'
    assert films.sub_beside(fs, 'Show.S01E01.mkv') is None
    # in a sub-folder of the source, the rel carries the folder
    fs = films.Local(tmp_path)
    assert films.sub_beside(fs, 'Night.Harbor.1983/Night.Harbor.1983.mp4') == 'Night.Harbor.1983/Night.Harbor.1983.en.srt'


def test_a_named_english_file_wins_over_one_whose_language_is_not_known(tmp_path):
    """`1_Bulgarian.srt` came before `2_English.srt`: a language this did not
    know counted as "no language", which tied with English."""
    import movie_files as films
    d = tmp_path / 'Film.1990'
    (d / 'Subs').mkdir(parents=True)
    (d / 'Film.1990.mkv').write_bytes(b'x')
    for name in ('1_Bulgarian.srt', '2_Klingon.srt', '7_English.srt', '9_French.srt'):
        (d / 'Subs' / name).write_text('x')
    assert films.sub_beside(films.Local(d), 'Film.1990.mkv') == 'Subs/7_English.srt'
    (d / 'Subs' / '7_English.srt').unlink()
    assert films.sub_beside(films.Local(d), 'Film.1990.mkv') == 'Subs/2_Klingon.srt'      # unknown before a known other language


def test_a_sample_beside_the_film_is_not_a_second_film(tmp_path):
    import movie_files as films
    d = tmp_path / 'Film.1990'
    (d / 'Subs').mkdir(parents=True)
    for name in ('Film.1990.mkv', 'sample.mkv', 'Film.1990-trailer.mp4'):
        (d / name).write_bytes(b'x')
    (d / 'Subs' / '2_English.srt').write_text('x')
    assert films.sub_beside(films.Local(d), 'Film.1990.mkv') == 'Subs/2_English.srt'
    (d / 'Other.Film.1991.mkv').write_bytes(b'x')
    assert films.sub_beside(films.Local(d), 'Film.1990.mkv') is None
    assert films._aside('Sample.mkv') and films._aside('film-sample.mkv') and not films._aside('The.Sampler.2001.mkv')


def test_a_file_that_is_not_subtitles_costs_nothing_to_find_out():
    """A megabyte of digits on one line: the timing pattern tried every digit
    as the start of a time. Minutes of processor for one upload."""
    import time
    import movie_files as films
    junk = '1' * 1_000_000
    began = time.time()
    assert films.parse_subs(junk) == [] and films.parse_ass('[Events]\nFormat: Start, End, Text\nDialogue: ' + junk) == []
    assert films.parse_any('x.srt', junk + ' --> ' + junk) == []
    assert time.time() - began < 2.0
    many = ''.join(f'{n}\n00:00:01,000 --> 00:00:02,000\nLine.\n\n' for n in range(films.MAX_CUES + 500))
    assert len(films.parse_subs(many)) == films.MAX_CUES


def test_a_long_ass_override_block_is_not_read_out_as_dialogue():
    import movie_files as films
    block = '{\\fad(200,200)\\blur3\\pos(640,360)\\c&HFFFFFF&\\3c&H000000&\\fnArial\\fs48\\b1\\bord3\\shad2\\an8\\q2}'
    assert len(block) > 60
    text = f'[Events]\nFormat: Layer, Start, End, Style, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,{block}Hello there.\n'
    assert films.parse_ass(text)[0]['text'] == 'Hello there.'


class TestEpisodes:
    """A TV source is grouped by show and season, and the shelf knows what comes next (Krem, 2026-12-31)."""

    def test_the_files_own_name_says_show_season_and_episode(self, films):
        ep = films.episode_of('Star.Trek.The.Next.Generation.S01E02.Encounter.at.Farpoint.1080p.BluRay.x265.mkv')
        assert ep == {'show': 'Star Trek The Next Generation', 'season': 1, 'episode': 2, 'title': 'Encounter at Farpoint'}
        assert films.episode_of('some show - s03e11 - the long night.mp4') == {
            'show': 'some show', 'season': 3, 'episode': 11, 'title': 'the long night'}
        assert films.episode_of('Show 2x07 Title.mkv')['season'] == 2 and films.episode_of('Show 2x07 Title.mkv')['episode'] == 7
        assert films.episode_of('Show.S01E01E02.Pilot.mkv')['episode'] == 1          # a double episode is its first

    def test_the_folders_say_it_when_the_name_does_not(self, films):
        assert films.episode_of('S01E03 - The Naked Now.mkv', 'Star Trek TNG/Season 1') == {
            'show': 'Star Trek TNG', 'season': 1, 'episode': 3, 'title': 'The Naked Now'}
        assert films.episode_of('Datalore.mkv', 'Star Trek TNG/Season 01') == {
            'show': 'Star Trek TNG', 'season': 1, 'episode': None, 'title': 'Datalore'}
        # the source itself is the show: its folders are the seasons
        assert films.episode_of('1x04 Code of Honor.mkv', 'Season 1') == {'show': '', 'season': 1, 'episode': 4, 'title': 'Code of Honor'}
        assert films.episode_of('Blooper Reel.mkv', 'Star Trek TNG/Specials')['season'] == 0
        # a folder that only holds shows does not become one: the name's own show wins
        assert films.episode_of('Some.Show.S01E02.mkv', 'Shows')['show'] == 'Some Show'

    def test_a_film_is_not_an_episode(self, films):
        for name in ('The.Thing.1982.1080p.BluRay.mkv', 'Se7en (1995).mkv', '2001 A Space Odyssey 1968.mkv',
                     'Blade Runner 2049 (2017).mkv', 'x264 sample.mkv', 'Catch-22 1970.mkv'):
            assert films.episode_of(name) is None, name
            assert films.shown_title(name) == films.title_of(name)

    def test_an_episode_is_called_by_show_number_and_title(self, films):
        assert films.shown_title('Some.Show.S01E02.The.Long.Night.720p.HDTV.x264-GRP.mkv') == 'Some Show S01E02 The Long Night'
        assert films.shown_title('S01E03 - The Naked Now.mkv', 'Star Trek TNG/Season 1') == 'Star Trek TNG S01E03 The Naked Now'
        assert films.shown_title('Datalore.mkv', 'Star Trek TNG/Season 1') == 'Datalore'      # not numbered: its own name
