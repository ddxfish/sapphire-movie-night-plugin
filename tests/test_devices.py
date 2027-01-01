"""Films on a device (a share on a NAS): a source that is a folder of a
device's door, the picker walking it, a film read through a file object and
passed on to the browser by its Range, and a copy made by a program that
opens the film by the door's own recipe. The door is a fake over a folder:
no network, and the device layer of core is not loaded."""
import io
import json
import os
import sys
from pathlib import Path

import pytest

import convert
import copies
import eyes
import movie_files as films
import sources
from conftest import make_film

_OPENER = Path(__file__).absolute().parent / '_opener.py'


class Door:
    """What core/devices/files.py hands a plugin, over a folder of this disk.
    `down` = the device stopped answering."""
    id, label = 'nas', 'The NAS'

    def __init__(self, root):
        self.root, self.down, self.asked = Path(root), False, 0

    def _p(self, path):
        self.asked += 1
        if self.down:
            raise OSError('Could not reach nas. Is it on?')
        if '..' in str(path).split('/'):
            raise ValueError('That is not a path on this device.')
        return self.root / path if path else self.root

    def list(self, path=''):
        return [{'name': f.name, 'dir': f.is_dir(), 'size': 0 if f.is_dir() else f.stat().st_size,
                 'mtime': int(f.stat().st_mtime)} for f in os.scandir(self._p(path))]

    def stat(self, path):
        p = self._p(path)
        st = p.stat()
        return {'dir': p.is_dir(), 'size': st.st_size, 'mtime': int(st.st_mtime)}

    def open(self, path):
        return open(self._p(path), 'rb')

    def reopen(self, path):
        return {'module': str(_OPENER), 'call': 'open_file', 'args': {'path': str(self._p(path)), 'password': 'hunter2'}}


@pytest.fixture
def nas(tmp_path, store, monkeypatch):
    share = tmp_path / 'nas' / 'movies'
    (share / 'Old').mkdir(parents=True)
    make_film(share / 'Border.Run.1999.mkv', seconds=12)
    (share / 'Border.Run.1999.en.srt').write_text('1\n00:00:01,000 --> 00:00:02,000\nRun.\n', encoding='utf-8')
    (share / 'Old' / 'Metropolis (1927).mp4').write_bytes(b'x' * 20)
    (tmp_path / 'nas' / 'backups').mkdir()
    door = Door(tmp_path / 'nas')
    monkeypatch.setattr(sources, '_door', lambda device_id: door if device_id == 'nas' else (_ for _ in ()).throw(OSError(f"There is no device named '{device_id}'.")))
    return door


class TestDeviceSource:
    def test_the_picker_walks_shares_then_folders_and_names_no_file(self, nas):
        top = sources.browse('', 'nas')
        assert [d['name'] for d in top['dirs']] == ['backups', 'movies'] and top['addable'] is False and top['label'] == 'The NAS'
        inside = sources.browse('movies', 'nas')
        assert inside['videos'] == 1 and inside['parent'] == '' and inside['addable'] is True
        assert inside['dirs'] == [{'name': 'Old', 'path': 'movies/Old'}]
        assert 'Border' not in json.dumps(inside)
        assert sources.browse('movies/Old', 'nas')['parent'] == 'movies'
        with pytest.raises(ValueError, match='no device named'):
            sources.browse('', 'gone')

    def test_a_folder_of_it_becomes_a_source_and_its_top_does_not(self, nas):
        with pytest.raises(ValueError, match='whole device'):
            sources.add_device('nas', '')
        src = sources.add_device('nas', '/movies/')
        assert src == {'id': src['id'], 'kind': 'device', 'device': 'nas', 'label': 'movies', 'path': 'movies', 'category': 'movies'}
        assert src['id'].startswith('n') and sources.listed() == [src]
        with pytest.raises(ValueError, match='already'):
            sources.add_device('nas', 'movies')
        with pytest.raises(ValueError):
            sources.add_device('nas', 'nope')

    def test_its_films_are_on_the_shelf_with_the_subtitle_beside_them(self, nas):
        src = sources.add_device('nas', 'movies')
        got = {f['name']: f for f in sources.scan()}
        assert sorted(got) == ['Border.Run.1999.mkv', 'Metropolis (1927).mp4']
        assert got['Border.Run.1999.mkv']['subs'] is True and got['Metropolis (1927).mp4']['folder'] == 'Old'
        assert sources.state_of(src) == ('ok', '')
        asked = nas.asked
        sources.scan()
        assert nas.asked == asked                              # kept: not every folder asked again at once

    def test_a_device_that_does_not_answer_is_said_and_leaves_the_shelf_alive(self, nas, tmp_path):
        local = tmp_path / 'here'
        local.mkdir()
        (local / 'Home.Film.2001.mp4').write_bytes(b'x')
        sources.add_folder(str(local))
        src = sources.add_device('nas', 'movies')
        nas.down = True
        assert [f['name'] for f in sources.scan()] == ['Home.Film.2001.mp4']
        assert sources.state_of(src) == ('offline', 'Could not reach nas. Is it on?')
        vid = films.make_id(src['id'], 'Border.Run.1999.mkv')
        assert sources.resolve(vid) is None and sources.why_not(vid) == 'Could not reach nas. Is it on?'
        nas.down = False
        assert sources.why_not(films.make_id(src['id'], 'nope.mkv')) == 'No such film.'
        assert sources.why_not('junk') == 'No such film.'

    def test_a_film_resolves_to_a_file_to_read_not_a_path(self, nas):
        src = sources.add_device('nas', 'movies')
        vid = films.make_id(src['id'], 'Border.Run.1999.mkv')
        film = sources.resolve(vid)
        assert film['path'] is None and callable(film['src']) and film['rel'] == 'Border.Run.1999.mkv'
        assert film['size'] == (nas.root / 'movies' / 'Border.Run.1999.mkv').stat().st_size
        asked = nas.asked
        assert sources.resolve(vid) is film and nas.asked == asked          # every piece of a film is not a question to the NAS
        assert sources.resolve(films.make_id(src['id'], 'nope.mkv')) is None
        assert sources.resolve(films.make_id(src['id'], 'Old')) is None     # a folder is no film
        assert sources.resolve(films.make_id(src['id'], 'Border.Run.1999.en.srt')) is None
        assert sources.resolve(films.make_id(src['id'], '../backups/x.mkv')) is None
        sources.remove(src['id'])
        assert sources.resolve(vid) is None

    def test_she_reads_and_sees_it_through_the_door(self, nas, monkeypatch, tmp_path):
        import watch
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(watch, '_cues', {})
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Border.Run.1999.mkv'))
        assert eyes.probe(film['src'])['video']['codec'] == 'h264'
        jpg, got = eyes.sheet(film['src'], [2.0, 6.0, 10.0], cell_w=160)
        assert jpg[:2] == b'\xff\xd8' and len(got) == 3
        cues, state = watch.cues_of(film)
        assert state == 'file' and cues[0]['text'] == 'Run.'

    def test_no_door_in_this_sapphire_is_said(self, store, monkeypatch):
        monkeypatch.setitem(sys.modules, 'core.devices.files', None)        # an older core: the import fails
        assert sources.devices() == {'ready': False, 'devices': []}
        with pytest.raises(ValueError, match='too old'):
            sources.browse('', 'nas')


class TestWalkOfADevice:
    def test_a_nas_own_folders_are_passed_over_and_a_film_named_like_one_is_not(self, nas):
        share = nas.root / 'movies'
        for junk in ('#recycle', '@eaDir', '$RECYCLE.BIN', '#snapshot'):
            (share / junk).mkdir()
            (share / junk / 'Deleted.Film.2001.mkv').write_bytes(b'x')
        (share / '#Alive (2020)').mkdir()
        (share / '#Alive (2020)' / '#Alive.2020.mkv').write_bytes(b'x')
        (share / '$9.99 (2008).mkv').write_bytes(b'x')
        src = sources.add_device('nas', 'movies')
        names = sorted(f['name'] for f in sources.scan())
        assert names == ['#Alive.2020.mkv', '$9.99 (2008).mkv', 'Border.Run.1999.mkv', 'Metropolis (1927).mp4']
        assert [d['name'] for d in sources.browse('movies', 'nas')['dirs']] == ['#Alive (2020)', 'Old']
        assert sources.state_of(src) == ('ok', '')

    def test_a_slow_first_walk_is_not_waited_for_and_what_was_found_is_kept_while_the_next_runs(self, nas, monkeypatch):
        import threading
        import time
        gate, real = threading.Event(), nas.list

        def slow(path=''):
            gate.wait(5)
            return real(path)
        src = sources.add_device('nas', 'movies')
        monkeypatch.setattr(sources, 'FIRST_WAIT', 0.2)
        nas.list = slow
        t = time.time()
        assert sources.scan() == [] and time.time() - t < 2          # the shelf answers; the NAS is still being walked
        assert sources.state_of(src) == ('reading', '')
        assert sources.scan() == []                                   # a second asker starts no second walk and does not wait
        gate.set()
        for _ in range(100):
            if sources.state_of(src) == ('ok', ''):
                break
            time.sleep(0.02)
        assert len(sources.scan()) == 2
        # stale: the last walk's films are given at once, and a new walk runs behind them
        monkeypatch.setattr(sources, 'DEVICE_TTL', 0.0)
        with sources._lock:
            sources._scans[src['id']] = (0.0,) + sources._scans[src['id']][1:]
        gate.clear()
        t = time.time()
        assert len(sources.scan()) == 2 and time.time() - t < 1 and sources.state_of(src) == ('ok', '')
        gate.set()
        for _ in range(100):
            if src['id'] not in sources._busy:
                break
            time.sleep(0.02)

    def test_a_film_kept_open_reads_through_the_device_as_it_is_now(self, nas, tmp_path, monkeypatch):
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Border.Run.1999.mkv'))
        other = Door(tmp_path / 'nas')
        monkeypatch.setattr(sources, '_door', lambda device_id: other)     # the device was saved again under Devices
        with film['src']() as f:
            f.read(10)
        assert other.asked == 1


class TestSubtitlesThroughABadMoment:
    def test_a_read_that_fails_is_tried_again_and_never_sticks_at_reading(self, nas, monkeypatch, tmp_path):
        import watch
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(watch, '_cues', {})
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Border.Run.1999.mkv'))
        real = film['fs'].open

        class Lib(Exception):
            pass

        def broken(rel):
            raise Lib('the connection closed')
        film['fs'].open = broken
        clock = {'now': 1000.0}
        monkeypatch.setattr(watch, '_now', lambda: clock['now'])
        assert watch.cues_of(film) == (None, 'unread')        # "could not be read", never "this film has none"
        film['fs'].open = real
        assert watch.cues_of(film) == (None, 'unread')        # not asked of a NAS in a bad moment at every beat
        assert watch.said_of('any-session', film) == (None, 'unread')   # ...and a film WITH subtitles is not sent to her ears for it
        clock['now'] += watch.SUBS_RETRY_S + 1
        cues, state = watch.cues_of(film)
        assert state == 'file' and cues[0]['text'] == 'Run.'   # ...and not kept as "none" until Sapphire restarts


class TestPassedOn:
    def _routes(self):
        sys.path.insert(0, str(Path(__file__).absolute().parent.parent / 'routes'))
        import files as routes
        return routes

    def test_what_a_range_asks_for(self):
        span = self._routes()._span
        assert span('', 100) == (0, 99, False) and span(None, 100) == (0, 99, False)
        assert span('bytes=0-', 100) == (0, 99, True) and span('bytes=10-19', 100) == (10, 19, True)
        assert span('bytes=90-500', 100) == (90, 99, True) and span('bytes=-10', 100) == (90, 99, True)
        assert span('bytes=100-', 100) is None
        assert span('bytes=50-40', 100) == (0, 99, False)               # not a range: the whole file, as the RFC says
        assert span('items=0-5', 100) == (0, 99, False) and span('bytes=-', 100) == (0, 99, False)

    def test_the_part_asked_for_is_read_from_the_device_and_the_file_is_closed(self, nas):
        import asyncio
        from types import SimpleNamespace
        routes = self._routes()
        (nas.root / 'movies' / 'Bytes.Film.2000.mp4').write_bytes(bytes(range(256)) * 40)
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Bytes.Film.2000.mp4'))
        opened = []
        real = film['fs'].open
        film['fs'].open = lambda rel: opened.append(real(rel)) or opened[-1]

        def ask(rng):
            resp = routes._passed_on(SimpleNamespace(headers={'range': rng} if rng else {}), film)

            async def read():
                got = b''.join([c async for c in resp.body_iterator])
                await asyncio.sleep(0.05)                      # the close is handed to a worker thread
                return got
            return resp, asyncio.run(read())

        resp, body = ask('bytes=250-259')
        assert resp.status_code == 206 and body == bytes([250, 251, 252, 253, 254, 255, 0, 1, 2, 3])
        assert resp.headers['content-range'] == 'bytes 250-259/10240' and resp.headers['content-length'] == '10'
        resp, body = ask('')
        assert resp.status_code == 200 and len(body) == 10240 and resp.headers['accept-ranges'] == 'bytes'
        assert all(f.closed for f in opened) and len(opened) == 2
        assert routes._passed_on(SimpleNamespace(headers={'range': 'bytes=99999-'}), film).status_code == 416
        # the length promised is the file's own now, not what a look half a minute ago found
        (nas.root / 'movies' / 'Bytes.Film.2000.mp4').write_bytes(b'x' * 100)
        resp, body = ask('')
        assert resp.headers['content-length'] == '100' and body == b'x' * 100
        nas.down = True
        assert routes._passed_on(SimpleNamespace(headers={}), film) == ({'error': 'Could not reach nas. Is it on?'}, 502)


class TestCopyOfAFilmOnADevice:
    def test_the_copy_program_is_told_how_to_open_it_outside_its_command_line(self, nas, monkeypatch, tmp_path):
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(copies, '_job', None)
        monkeypatch.setattr(copies, '_failed', {})
        started = []

        class Pm:
            def is_running(self):
                return True

            def stop(self):
                pass
        monkeypatch.setattr(copies, '_start', lambda args, source=None: started.append((args, source)) or Pm())
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Border.Run.1999.mkv'))
        assert copies.want(film, 't')['state'] == 'running'
        args, source = started[0]
        assert args[0] == copies.FROM_ENV and 'hunter2' not in json.dumps(args)
        assert source['call'] == 'open_file' and source['args']['password'] == 'hunter2'

    def test_a_door_with_no_way_in_for_another_program_says_so(self, nas, monkeypatch, tmp_path):
        monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
        monkeypatch.setattr(copies, '_job', None)
        monkeypatch.setattr(copies, '_failed', {})
        monkeypatch.setattr(copies, '_start', lambda *a, **k: pytest.fail('nothing to start'))
        nas.reopen = lambda path: None
        src = sources.add_device('nas', 'movies')
        film = sources.resolve(films.make_id(src['id'], 'Border.Run.1999.mkv'))
        st = copies.want(film, 't')
        assert st['state'] == 'failed' and "can't be made" in st['error']

    def test_a_real_copy_is_made_from_what_the_door_gave(self, nas, tmp_path):
        out = tmp_path / 'copy'
        convert.convert(nas.reopen('movies/Border.Run.1999.mkv'), out, {})
        done = json.loads((out / 'done.json').read_text())
        assert done['duration'] == pytest.approx(12.0, abs=0.6)
        assert eyes.probe(out / 's00000.ts')['video']['codec'] == 'h264'

    def test_the_program_reads_its_film_from_the_environment(self, nas, tmp_path):
        import subprocess
        out = tmp_path / 'copy'
        script = Path(convert.__file__)
        env = {**os.environ, convert.SOURCE_ENV: json.dumps(nas.reopen('movies/Border.Run.1999.mkv'))}
        r = subprocess.run([sys.executable, str(script), '-', str(out), '{}'], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-400:]
        assert (out / 'done.json').is_file() and (out / 'index.m3u8').is_file()
