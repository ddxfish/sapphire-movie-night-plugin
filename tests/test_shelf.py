"""The shelf in words, for her: what there is, what a word finds, the one film a
title means. Every answer is capped: a library can hold thousands."""
import os

import pytest

import shelf
import sources


def _file(path, age=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'x')
    os.utime(path, (1_700_000_000 - age, 1_700_000_000 - age))


@pytest.fixture
def library(tmp_path, store):
    movies, tv = tmp_path / 'Movies', tmp_path / 'TV'
    for i, name in enumerate(('Her.2013.1080p.mkv', 'The.Truman.Show.1998.mkv', 'There.Will.Be.Blood.2007.mkv',
                              'Brotherhood.of.the.Wolf.2001.mkv')):
        _file(movies / name, age=i)
    for e in (1, 2, 3):
        _file(tv / 'Some Show' / 'Season 1' / f'Some.Show.S01E0{e}.Part.{e}.mkv')
    _file(tv / 'Some Show' / 'Season 2' / 'Some.Show.S02E01.Back.Again.mkv')
    _file(tv / 'Other Show' / 'Other.Show.S01E01.Pilot.mkv')
    return sources.add_folder(str(movies)), sources.add_folder(str(tv))


class TestList:
    def test_it_says_how_much_there_is_and_names_it(self, library):
        said = shelf.overview()
        assert said.startswith('On the shelf: Movies 4 · TV 2 shows (5 episodes).')
        assert '- Her (2013)' in said and '- Some Show (TV show: 2 seasons, 4 episodes)' in said
        assert '- Other Show (TV show: 1 episode)' in said and 'S01E0' not in said        # a show is one line
        assert said.endswith('action "play" with its title.')

    def test_one_kind_alone(self, library):
        assert 'Her (2013)' not in shelf.overview('tv') and 'Some Show' in shelf.overview('tv')
        assert shelf.overview('sports') == 'Nothing on the shelf is marked Sports.'

    def test_an_empty_shelf_says_how_films_get_there(self, store):
        assert '+ Folder' in shelf.overview()

    def test_a_library_of_thousands_is_capped_to_the_newest(self, store, tmp_path):
        for i in range(shelf.LIST_MAX + 40):
            _file(tmp_path / 'big' / f'Film.Number.{i:03d}.2001.mkv', age=i)
        sources.add_folder(str(tmp_path / 'big'))
        said = shelf.overview()
        lines = [x for x in said.splitlines() if x.startswith('- ')]
        assert len(lines) == shelf.LIST_MAX and lines[0] == '- Film Number 000 (2001)'    # the newest first
        assert f'The {shelf.LIST_MAX} newest of {shelf.LIST_MAX + 40} titles' in said and 'action "search"' in said

    def test_the_same_film_in_two_folders_is_one_line_and_counted_once(self, library, tmp_path):
        _file(tmp_path / 'More' / 'Her.2013.720p.mkv')
        sources.add_folder(str(tmp_path / 'More'))
        sources.forget_scans()
        assert shelf.overview().count('- Her (2013)') == 1 and 'Movies 4 ·' in shelf.overview()

    def test_an_episode_in_a_folder_not_marked_tv_is_found_by_its_number(self, library, tmp_path):
        _file(tmp_path / 'Mixed' / 'Loose.Show.S01E02.mkv')
        _file(tmp_path / 'Mixed' / 'Loose.Show.S01E03.mkv')
        sources.add_folder(str(tmp_path / 'Mixed'), category='movies')
        sources.forget_scans()
        film, said = shelf.pick('loose show s01e02')
        assert film['name'] == 'Loose.Show.S01E02.mkv' and said == 'Loose Show S01E02'
        assert shelf.pick('loose show')[0] is None                      # two of them: she is offered both


class TestSearch:
    def test_a_word_inside_other_words_is_not_a_find_when_something_is_named(self, library):
        lines = lambda q: [x for x in shelf.find(q).splitlines() if x.startswith('- ')]
        assert lines('her') == ['- Her (2013)']                     # not There Will Be Blood, Brotherhood, Other Show
        assert lines('trum') == ['- The Truman Show (1998)']        # how a word begins is a find
        assert set(lines('ther')) == {'- There Will Be Blood (2007)'}
        assert set(lines('rother')) == {'- Brotherhood of the Wolf (2001)'}      # only inside a word: given when nothing is better

    def test_a_show_is_one_line_and_an_episode_is_found_by_its_number_or_its_name(self, library):
        assert '- Some Show (TV show: 2 seasons, 4 episodes)' in shelf.find('some show')
        assert [x for x in shelf.find('some show s01e02').splitlines() if x.startswith('- ')] == ['- Some Show S01E02: Part 2']
        assert '- Some Show S02E01: Back Again' in shelf.find('back again')
        assert '- Some Show S02E01: Back Again' in shelf.find('some show season 2 episode 1')

    def test_nothing_found_says_so(self, library):
        assert shelf.find('zardoz').startswith('Nothing on the shelf matches "zardoz".')

    def test_a_search_is_capped_and_says_of_how_many(self, store, tmp_path):
        for i in range(shelf.FIND_MAX + 15):
            _file(tmp_path / 'big' / f'Night.Shift.{i:03d}.2001.mkv')
        sources.add_folder(str(tmp_path / 'big'))
        said = shelf.find('night')
        assert len([x for x in said.splitlines() if x.startswith('- ')]) == shelf.FIND_MAX
        assert f'{shelf.FIND_MAX} of {shelf.FIND_MAX + 15} shown' in said

    def test_a_long_or_odd_title_is_an_answer_not_a_crash(self, library):
        assert shelf.find('x' * 5000).startswith('Nothing on the shelf')
        assert shelf.find('***') .startswith('Nothing on the shelf')


class TestPick:
    def test_a_title_means_one_film(self, library):
        film, said = shelf.pick('truman show')
        assert film['name'] == 'The.Truman.Show.1998.mkv' and said == 'The Truman Show (1998)'
        assert shelf.pick('Her')[0]['name'] == 'Her.2013.1080p.mkv'          # the title itself, not every word that holds "her"
        assert shelf.pick('her (2013)')[0]['name'] == 'Her.2013.1080p.mkv'

    def test_a_title_that_means_several_offers_them_back(self, library):
        film, said = shelf.pick('the')
        assert film is None and said.startswith('"the" could be several:') and '- The Truman Show (1998)' in said

    def test_several_are_capped_too(self, store, tmp_path):
        for i in range(shelf.PICK_MAX + 5):
            _file(tmp_path / 'big' / f'Night.Shift.{i:03d}.2001.mkv')
        sources.add_folder(str(tmp_path / 'big'))
        film, said = shelf.pick('night shift')
        assert film is None and len([x for x in said.splitlines() if x.startswith('- ')]) == shelf.PICK_MAX and '(and 5 more)' in said

    def test_an_episode_by_its_number(self, library):
        film, said = shelf.pick('some show s01e03')
        assert film['name'] == 'Some.Show.S01E03.Part.3.mkv' and said == 'Some Show S01E03: Part 3'
        assert shelf.pick('some show s09e09')[0] is None

    def test_a_show_goes_on_where_its_person_is_in_it(self, library):
        first, said = shelf.pick('some show')
        assert first['name'] == 'Some.Show.S01E01.Part.1.mkv' and said == 'Some Show S01E01: Part 1'
        second = shelf.pick('some show s01e02')[0]
        assert shelf.pick('some show', {'id': second['id'], 'done': False})[0]['id'] == second['id']
        assert shelf.pick('some show', {'id': second['id'], 'done': True})[0]['name'] == 'Some.Show.S01E03.Part.3.mkv'
        last = shelf.pick('some show s02e01')[0]
        assert shelf.pick('some show', {'id': last['id'], 'done': True})[0]['id'] == first['id']     # all watched: from the top
        assert shelf.pick('some show', {'id': 'another film', 'done': True})[0]['id'] == first['id']

    def test_the_same_film_in_two_folders_is_not_several(self, library, tmp_path):
        _file(tmp_path / 'More' / 'Her.2013.720p.mkv')
        sources.add_folder(str(tmp_path / 'More'))
        sources.forget_scans()
        assert shelf.pick('her')[0] is not None
