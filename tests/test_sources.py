"""Where the films are: the sources a person added, the films under them, the
id that resolves only inside its source, and the folder picker."""
import json
import os
from pathlib import Path

import pytest

import movie_files as films
import sources


@pytest.fixture
def library(tmp_path, store):
    movies = tmp_path / 'movies'
    (movies / 'Classics').mkdir(parents=True)
    (movies / 'The.Thing.1982.1080p.mkv').write_bytes(b'x' * 10)
    (movies / 'The.Thing.1982.1080p.en.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\nHi\n')
    (movies / 'Classics' / 'Metropolis (1927).mp4').write_bytes(b'x' * 20)
    (movies / 'notes.txt').write_text('not a film')
    (movies / '.hidden.mp4').write_bytes(b'x')
    deep = movies / 'a' / 'b' / 'c' / 'd' / 'e' / 'f'
    deep.mkdir(parents=True)
    (deep / 'too-deep.mp4').write_bytes(b'x')
    return sources.add_folder(str(movies))


class TestAdding:
    def test_a_folder_becomes_a_source_named_after_itself(self, library, tmp_path):
        assert library['kind'] == 'folder' and library['label'] == 'movies'
        assert library['path'] == str(tmp_path / 'movies')
        assert films.parse_id(films.make_id(library['id'], 'x.mp4'))        # its id can name a film
        assert sources.listed() == [library]

    def test_what_is_refused_says_why(self, library, tmp_path):
        for bad, word in (('', 'Pick a folder'), ('relative/path', 'Pick a folder'),
                          (str(tmp_path / 'nope'), 'not a folder'), (library['path'], 'already')):
            with pytest.raises(ValueError, match=word):
                sources.add_folder(bad)
        assert len(sources.listed()) == 1

    def test_a_folder_sapphire_cannot_list_is_refused(self, store, tmp_path):
        locked = tmp_path / 'locked'
        locked.mkdir()
        os.chmod(locked, 0)
        try:
            if os.access(locked, os.R_OK):
                pytest.skip('running as a user no folder is closed to')
            with pytest.raises(ValueError, match='may not read'):
                sources.add_folder(str(locked))
        finally:
            os.chmod(locked, 0o700)

    def test_the_whole_machine_is_not_a_source(self, store):
        if os.name == 'nt':
            pytest.skip('a drive is a fair source on Windows')
        with pytest.raises(ValueError, match='whole machine'):
            sources.add_folder('/')

    def test_a_scan_ends_on_a_source_with_endless_folders(self, library, monkeypatch):
        for n in range(30):
            (Path(library['path']) / f'd{n:02d}').mkdir()
        (Path(library['path']) / 'zz').mkdir()
        (Path(library['path']) / 'zz' / 'Late.mp4').write_bytes(b'x')
        monkeypatch.setattr(films, 'MAX_FOLDERS', 10)
        sources.forget_scans()
        assert not any(e['name'] == 'Late.mp4' for e in sources.scan())    # it stopped opening folders: a short shelf, not a hang

    def test_removing_a_source_leaves_its_films(self, library):
        assert sources.remove(library['id']) is True
        assert sources.listed() == [] and sources.scan() == []
        assert (Path(library['path']) / 'The.Thing.1982.1080p.mkv').exists()
        assert sources.remove(library['id']) is False

    def test_the_two_folders_of_0_2_are_taken_over_once(self, store, tmp_path, monkeypatch):
        store.data.pop(sources.STATE_KEY)                                  # an install that never had sources
        old = [{'id': 'movies', 'kind': 'folder', 'label': 'Movies', 'path': str(tmp_path)}]
        monkeypatch.setattr(sources, '_old_folders', lambda: old)
        assert sources.listed() == [dict(old[0], category='movies')]
        sources.remove('movies')
        assert sources.listed() == []                                      # removed stays removed: not seeded twice


class TestShelf:
    def test_scan_lists_the_films_of_a_source(self, library):
        got = {e['name']: e for e in sources.scan()}
        assert sorted(got) == ['Metropolis (1927).mp4', 'The.Thing.1982.1080p.mkv']       # no text file, no hidden one, not six deep
        thing = got['The.Thing.1982.1080p.mkv']
        assert thing['title'] == 'The Thing (1982)' and thing['source'] == library['id'] and thing['subs'] is True
        assert got['Metropolis (1927).mp4']['folder'] == 'Classics' and got['Metropolis (1927).mp4']['subs'] is None

    def test_scan_is_kept_a_moment_and_forgettable(self, library):
        sources.scan()
        (Path(library['path']) / 'New.mp4').write_bytes(b'x')
        assert not any(e['name'] == 'New.mp4' for e in sources.scan())
        sources.forget_scans()
        assert any(e['name'] == 'New.mp4' for e in sources.scan())

    def test_a_source_whose_folder_is_gone_is_said_and_skipped(self, library, tmp_path):
        os.rename(library['path'], tmp_path / 'moved')
        assert sources.state_of(library) == ('missing', '') and sources.scan() == []

    def test_a_name_that_cannot_be_an_id_is_skipped_not_fatal(self, library):
        try:
            (Path(library['path']) / 'caf\udce9.mp4').write_bytes(b'x')    # a latin-1 name on a utf-8 disk
        except (OSError, UnicodeError):
            pytest.skip('this filesystem refuses such names')
        assert len(sources.scan()) == 2


class TestResolve:
    def test_an_id_resolves_only_to_a_video_inside_its_source(self, library, tmp_path):
        sid = library['id']
        f = sources.resolve(films.make_id(sid, 'Classics/Metropolis (1927).mp4'))
        assert f['path'] == Path(library['path']) / 'Classics' / 'Metropolis (1927).mp4'
        assert f['title'] == 'Metropolis (1927)' and f['source'] == sid and f['path'] == Path(library['path']) / 'Classics' / 'Metropolis (1927).mp4'
        assert sources.resolve(films.make_id(sid, 'notes.txt')) is None             # not a video
        assert sources.resolve(films.make_id(sid, 'gone.mp4')) is None              # gone
        assert sources.resolve(films.make_id('f0000000', 'The.Thing.1982.1080p.mkv')) is None   # no such source
        assert sources.resolve('not an id') is None

    def test_a_link_out_of_the_source_is_refused_and_not_listed(self, library, tmp_path):
        outside = tmp_path / 'outside.mp4'
        outside.write_bytes(b'x')
        try:
            os.symlink(outside, Path(library['path']) / 'link.mp4')
        except OSError:
            pytest.skip('no symlinks here')
        assert sources.resolve(films.make_id(library['id'], 'link.mp4')) is None
        assert not any(e['name'] == 'link.mp4' for e in sources.scan())

    def test_the_key_changes_when_the_file_does(self, library):
        vid = films.make_id(library['id'], 'The.Thing.1982.1080p.mkv')
        before = sources.resolve(vid)['key']
        (Path(library['path']) / 'The.Thing.1982.1080p.mkv').write_bytes(b'x' * 99)
        assert sources.resolve(vid)['key'] != before


class TestPicker:
    def test_no_path_gives_the_starting_places(self):
        got = sources.browse('')
        assert got['path'] == '' and got['dirs'] and all(os.path.isdir(d['path']) for d in got['dirs'])

    def test_a_folder_lists_its_folders_and_counts_its_videos(self, library):
        got = sources.browse(library['path'])
        assert [d['name'] for d in got['dirs']] == ['a', 'Classics']       # A to Z, any case; nothing hidden
        assert got['videos'] == 1 and got['parent'] == str(Path(library['path']).parent)
        assert 'files' not in got                                          # folders and a count: no file is named

    def test_what_is_not_a_folder_says_so(self, tmp_path):
        for bad in (str(tmp_path / 'nope'), 'relative'):
            with pytest.raises(ValueError, match='not a folder'):
                sources.browse(bad)


def test_windows_drives_are_listed_not_asked_one_letter_at_a_time(monkeypatch):
    """26 letters each asked "are you a folder": an empty card reader or a
    network drive that is away holds that question for seconds."""
    import os
    asked = []
    monkeypatch.setattr(os, 'listdrives', lambda: ['D:\\', 'C:\\'], raising=False)
    monkeypatch.setattr(os.path, 'isdir', lambda p: asked.append(p) or True)
    assert sources._drives() == ['C:\\', 'D:\\'] and asked == []


class TestWhatWasKeptGoesWithItsSource:
    def test_removing_a_source_removes_what_was_kept_for_its_films_and_nothing_else(self, tmp_path, monkeypatch):
        """Read tracks, a file a person gave, what was heard and the copies
        were named by a hash and stayed for good after their source was gone."""
        import sys
        import copies
        import eyes
        sys.path.insert(0, str(Path(__file__).absolute().parent.parent / 'routes'))
        import files as routes
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(eyes, '_gone', set())
        monkeypatch.setattr(copies, '_job', None)
        monkeypatch.setattr(copies, '_failed', {})
        made = []
        for n in ('one', 'two'):
            d = tmp_path / n
            d.mkdir()
            (d / f'{n}.mkv').write_bytes(b'x' * 10)
            src = sources.add_folder(str(d))
            film = sources.resolve(films.make_id(src['id'], f'{n}.mkv'))
            cue = [{'start': 1.0, 'end': 2.0, 'text': n}]
            assert eyes.keep_given(film['key'], 'mine.srt', cue) and eyes.keep_heard(film['key'], {'cues': cue, 'done': [[0, 30]]})
            eyes.keep_cues(film['key'], cue)
            copy = copies.folder(film, 't')
            copy.mkdir(parents=True)
            (copy / 's00000.ts').write_bytes(b'x')
            eyes.owned(copy.name, film['key'])
            made.append((src, film, copy))
        (src1, film1, copy1), (src2, film2, copy2) = made
        assert eyes.source_of(film1['key']) == src1['id'] and eyes.source_of('talkie|9') == ''
        assert routes.source_remove(src1['id']) == {'status': 'ok'}
        assert eyes.given_kept(film1['key']) is None and eyes.heard_kept(film1['key']) is None and eyes.cached_cues(film1['key']) is None
        assert not copy1.exists()
        assert eyes.given_kept(film2['key']) and eyes.heard_kept(film2['key']) and eyes.cached_cues(film2['key']) and copy2.exists()
        assert (tmp_path / 'one' / 'one.mkv').exists()                # the film itself: never touched
        owners = json.loads((tmp_path / 'cache' / 'owners.json').read_text())
        assert owners and set(owners.values()) == {src2['id']}
        # a stretch of listening that ends after the source is gone writes nothing back
        assert eyes.keep_heard(film1['key'], {'cues': [], 'done': []}) is False and eyes.heard_kept(film1['key']) is None
        assert routes.source_remove('nope') == ({'error': 'No such source.'}, 404)

    def test_what_was_kept_before_owners_were_noted_goes_by_the_last_listing(self, tmp_path, monkeypatch):
        import eyes
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(eyes, '_gone', set())
        d = tmp_path / 'old'
        d.mkdir()
        (d / 'old.mkv').write_bytes(b'x' * 10)
        src = sources.add_folder(str(d))
        film = sources.resolve(films.make_id(src['id'], 'old.mkv'))
        assert eyes.keep_heard(film['key'], {'cues': [], 'done': [[0, 30]]})
        (tmp_path / 'cache' / 'owners.json').unlink()                 # as an install from before tonight has it
        monkeypatch.setattr(eyes, '_own', {'dir': None, 'map': {}})
        sources.forget_scans()                                        # and nothing listed since the start: the folder is walked
        assert film['key'] in sources.film_keys(src['id'])
        eyes.forget_source(src['id'], sources.film_keys(src['id']))
        assert eyes.heard_kept(film['key']) is None


def test_no_test_here_can_reach_the_real_shelf_or_cache(tmp_path):
    """Asked for or not (conftest's `store` is for every test): two tests of
    2026-12-29 added a source without it and wrote onto the real install's shelf."""
    import eyes
    from conftest import FakeStore
    assert isinstance(sources._store(), FakeStore)
    assert str(eyes.cache_dir()).startswith(str(tmp_path))
    try:
        from core import paths
    except ImportError:
        return
    here = Path(__file__).absolute().parents[4]                        # the install these files sit in
    assert not str(paths.user('x')).startswith(str(here / 'user')), 'core is on the real install'


class TestCategories:
    """What a source holds is its tab on the shelf (Krem, 2026-12-31: folders called Movies, films and
    movies were three tabs for one thing)."""

    def test_a_folder_is_guessed_from_its_own_name(self):
        for name, cat in (('Movies', 'movies'), ('films', 'movies'), ('movies', 'movies'), ('Videos', 'movies'),
                          ('TV', 'tv'), ('TV Shows', 'tv'), ('tv_shows', 'tv'), ('Series', 'tv'), ('Anime', 'tv'),
                          ('Sports', 'sports'), ('NFL 2026', 'sports'), ('Home Videos', 'home'), ('family', 'home'),
                          ('Fireplace', 'ambient'), ('ambient', 'ambient'), ('', 'movies'), ('outvie', 'movies')):
            assert sources.category_of(name) == cat, name

    def test_a_source_is_given_one_when_added_and_the_person_can_say(self, store, tmp_path):
        (tmp_path / 'Star Trek').mkdir()
        (tmp_path / 'Shows').mkdir()
        (tmp_path / 'films').mkdir()
        said = sources.add_folder(str(tmp_path / 'Star Trek'), category='tv')      # the name says nothing: the person did
        guessed = sources.add_folder(str(tmp_path / 'Shows'))
        plain = sources.add_folder(str(tmp_path / 'films'), category='no-such-thing')
        assert (said['category'], guessed['category'], plain['category']) == ('tv', 'tv', 'movies')
        assert [s['category'] for s in sources.listed()] == ['tv', 'tv', 'movies']
        assert sources.set_category(plain['id'], 'Ambient')['category'] == 'ambient'
        assert [s['category'] for s in sources.listed()] == ['tv', 'tv', 'ambient']
        for sid, cat, word in ((plain['id'], 'westerns', 'not one of'), ('nope', 'tv', 'No such source')):
            with pytest.raises(ValueError, match=word):
                sources.set_category(sid, cat)

    def test_a_source_saved_before_categories_reads_as_what_its_name_says(self, store, tmp_path):
        old = [{'id': 'tv', 'kind': 'folder', 'label': 'TV', 'path': str(tmp_path)},
               {'id': 'f1234', 'kind': 'folder', 'label': 'films', 'path': str(tmp_path)}]
        store.save(sources.STATE_KEY, old)
        assert [s['category'] for s in sources.listed()] == ['tv', 'movies']
        assert 'category' not in store.get(sources.STATE_KEY)[0]            # reading it writes nothing

    def test_the_library_says_each_sources_category_and_the_shelfs_own_list(self, library):
        import importlib
        routes = importlib.import_module('routes.files')
        lib = routes.library()
        assert [s['category'] for s in lib['sources']] == ['movies']
        assert [c['id'] for c in lib['categories']] == ['movies', 'tv', 'sports', 'home', 'ambient', 'other']
        assert routes.source_set(sid=library['id'], body={'category': 'tv'})['source']['category'] == 'tv'
        assert routes.source_set(sid=library['id'], body={'category': 'x'})[1] == 400
        assert routes.library()['sources'][0]['category'] == 'tv'

    def test_the_picker_offers_a_guess_for_the_folder_it_shows(self, tmp_path):
        (tmp_path / 'TV Shows').mkdir()
        assert sources.browse(str(tmp_path / 'TV Shows'))['category'] == 'tv'


class TestReading:
    """A folder or a NAS being read says how far it is: the shelf's bar."""

    def _told_at_each(self, src, monkeypatch, deep):
        seen, real = [], films.Local.list

        def listed(place, folder):
            if folder.count('/') == deep - 1 and folder:      # about to open a folder of that level: what the shelf is told now
                seen.append(sources.progress()[src['id']])
            return real(place, folder)
        monkeypatch.setattr(films.Local, 'list', listed)
        return seen

    def test_a_walk_says_what_it_has_found_and_how_far_it_is(self, store, tmp_path, monkeypatch):
        for n in 'abcd':
            (tmp_path / 'lib' / n).mkdir(parents=True)
            (tmp_path / 'lib' / n / f'{n}.mp4').write_bytes(b'x')
        src = sources.add_folder(str(tmp_path / 'lib'))
        seen = self._told_at_each(src, monkeypatch, 1)
        assert len(sources.scan()) == 4
        assert [p['part'] for p in seen] == [0.0, 0.25, 0.5, 0.75]
        assert [p['videos'] for p in seen] == [0, 1, 2, 3]
        assert seen[-1]['folders'] == 5 and seen[0]['label'] == 'lib'
        assert sources.progress() == {}                       # over: nothing is being read

    def test_the_second_level_of_folders_moves_the_bar_too(self, store, tmp_path, monkeypatch):
        for top, names in (('Movies', 'ab'), ('TV', 'cd')):    # a share added whole: its two folders alone would be two steps
            for n in names:
                (tmp_path / 'lib' / top / n).mkdir(parents=True)
                (tmp_path / 'lib' / top / n / f'{n}.mp4').write_bytes(b'x')
        src = sources.add_folder(str(tmp_path / 'lib'))
        seen = self._told_at_each(src, monkeypatch, 2)
        sources.scan()
        assert [p['part'] for p in seen] == [0.0, 0.25, 0.5, 0.75]

    def test_a_folder_of_files_alone_has_no_part_to_say(self, library):
        track = [[0, 0], [0, 0]]
        films.walk(films.Local(Path(library['path']) / 'Classics'), '', 'f1', 0, [], None, track)
        assert track == [[0, 0], [0, 0]]                      # no folders in it: the shelf shows the moving stripe

    def test_a_walk_that_fails_is_not_left_as_being_read(self, store, monkeypatch):
        def down(src):
            raise OSError('It did not answer.')
        monkeypatch.setattr(sources, 'place', down)
        assert sources._scan_one({'id': 'n1', 'kind': 'device', 'label': 'nas'}) == ([], 'It did not answer.')
        assert sources.progress() == {}

    def test_the_route_gives_counts_and_labels_and_no_file_name(self, library, monkeypatch):
        import importlib
        routes = importlib.import_module('routes.files')
        assert routes.progress() == {'reading': {}}
        seen, real = [], films.Local.list

        def listed(place, folder):
            if folder == 'Classics':
                seen.append(routes.progress())
            return real(place, folder)
        monkeypatch.setattr(films.Local, 'list', listed)
        sources.forget_scans()
        sources.scan()
        (row,) = seen[0]['reading'].values()
        assert set(row) == {'label', 'videos', 'folders', 'part'} and row['label'] == 'movies'
