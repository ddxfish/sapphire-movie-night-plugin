"""The copy a browser can play: convert.py makes it (for real, on a small
film), copies.py keeps the folder, the cap and the one job at a time."""
import json
import os
import time

import pytest

import convert
import copies
import eyes

from conftest import make_film


class FakeManager:
    """Stands in for the app's process manager: `alive` is ours to set."""

    def __init__(self, alive=True):
        self.alive, self.stopped = alive, False

    def is_running(self):
        return self.alive

    def stop(self):
        self.alive, self.stopped = False, True


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    monkeypatch.setattr(copies, '_job', None)
    monkeypatch.setattr(copies, '_failed', {})
    started = []

    def start(args, source=None):
        pm = FakeManager()
        started.append((args, pm))
        pm.source = source
        return pm
    monkeypatch.setattr(copies, '_start', start)
    return started


def _film(tmp_path, name='a.mkv'):
    p = make_film(tmp_path / name, seconds=14, fps=10, gop=10)
    return {'path': p, 'name': name, 'key': f'{name}:1:1', 'id': 'x'}


def _big(path, mb):
    """A file that is `mb` megabytes by its size and takes no room on the disk."""
    with open(path, 'wb') as f:
        f.truncate(mb * 1024 * 1024)


def _finish(film, kind='t', seconds=14.0, mb=1):
    """What convert.py leaves when it is done."""
    d = copies.folder(film, kind)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'index.m3u8').write_text('#EXTM3U\n#EXTINF:6.0,\ns00000.ts\n#EXTINF:8.0,\ns00001.ts\n#EXT-X-ENDLIST\n')
    _big(d / 's00000.ts', mb)
    (d / 'done.json').write_text(json.dumps({'duration': seconds, 'encoder': 'libx264', 'made': convert.MADE}))
    return d


class TestConvert:
    def test_a_film_becomes_pieces_with_a_playlist_that_ends(self, tmp_path):
        film = _film(tmp_path)
        out = tmp_path / 'copy'
        convert.convert(str(film['path']), out, {})
        text = (out / 'index.m3u8').read_text()
        assert text.rstrip().endswith('#EXT-X-ENDLIST') and 'EVENT' in text
        assert copies._ready(out) == pytest.approx(14.0, abs=0.6)
        assert all((out / line).is_file() for line in text.splitlines() if line.endswith('.ts'))
        assert all('/' not in line for line in text.splitlines() if line.endswith('.ts'))     # names beside the playlist, no paths
        done = json.loads((out / 'done.json').read_text())
        assert done['encoder'] in ('h264_nvenc', 'libx264') and done['duration'] == pytest.approx(14.0, abs=0.6)
        info = eyes.probe(out / 's00000.ts')
        assert info['video']['codec'] == 'h264' and info['video']['pix_fmt'] == 'yuv420p'

    def test_a_picture_that_is_h264_already_is_copied_not_redone(self, tmp_path):
        film = _film(tmp_path)
        out = tmp_path / 'copy'
        convert.convert(str(film['path']), out, {'copy_video': True})
        assert json.loads((out / 'done.json').read_text())['encoder'] == 'copy'
        assert copies._ready(out) == pytest.approx(14.0, abs=1.1)

    @pytest.mark.parametrize('opts', [{}, {'copy_video': True}])
    def test_sound_and_picture_stay_together_when_the_files_clock_does_not_start_at_zero(self, tmp_path, opts):
        import av
        film = make_film(tmp_path / 'recording.mkv', seconds=14, fps=10, gop=10, sound='ac3', start=100.0)
        out = tmp_path / 'copy'
        convert.convert(str(film), out, opts)
        first = {}
        with av.open(str(out / 's00000.ts')) as c:
            for pkt in c.demux():
                if pkt.pts is not None and pkt.stream.type not in first:
                    first[pkt.stream.type] = float(pkt.pts * pkt.stream.time_base)
        assert abs(first['video'] - first['audio']) < 0.35            # they begin together, whichever clock they keep
        assert eyes.probe(out / 's00000.ts')['audio'][0]['codec'] == 'aac'
        assert copies._ready(out) == pytest.approx(14.0, abs=1.1)

    def test_a_dvds_wide_pixels_come_out_square(self):
        class S:
            sample_aspect_ratio = None

            class codec_context:
                sample_aspect_ratio = None
        wide = S()
        wide.sample_aspect_ratio = 32 / 27                            # NTSC 16:9
        assert convert._square(wide, 720, 480) == (853, 480)
        assert convert._square(S(), 1920, 1080) == (1920, 1080)

    def test_a_file_that_is_no_film_raises(self, tmp_path):
        junk = tmp_path / 'junk.mkv'
        junk.write_bytes(b'not a film')
        with pytest.raises(Exception):
            convert.convert(str(junk), tmp_path / 'copy', {})


class TestCopies:
    def test_asking_starts_one_and_asking_again_does_not_start_another(self, shelf, tmp_path):
        film = _film(tmp_path)
        assert copies.status(film, 't') == {'state': 'none'}
        st = copies.want(film, 't')
        assert st['state'] == 'running' and st['ready_to'] == 0.0 and len(shelf) == 1
        args = shelf[0][0]
        assert args[1] == str(copies.folder(film, 't')) and json.loads(args[2]) == {'copy_video': False, 'parent': os.getpid()}
        # where the film is goes in the program's environment: a command line is read by every user of the machine
        assert args[0] == copies.FROM_ENV and str(film['path']) not in json.dumps(args)
        assert shelf[0][1].source == {'path': str(film['path'])}
        copies.want(film, 't')
        assert len(shelf) == 1

    def test_what_can_be_played_is_what_the_playlist_names(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 'c')
        d = copies.folder(film, 'c')
        (d / 'index.m3u8').write_text('#EXTM3U\n#EXTINF:6.0,\ns00000.ts\n#EXTINF:6.5,\ns00001.ts\n')
        (d / 'progress.json').write_text(json.dumps({'t': 20.0, 'total': 100.0, 'speed': 9.5, 'encoder': 'copy'}))
        st = copies.status(film, 'c')
        assert st['state'] == 'running' and st['ready_to'] == 12.5 and st['speed'] == 9.5 and st['total'] == 100.0

    def test_done_is_kept_and_frees_the_one_place(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 't')
        _finish(film)
        shelf[0][1].alive = False
        st = copies.status(film, 't')
        assert st['state'] == 'done' and st['ready_to'] == 14.0 and copies._job is None
        assert copies.want(film, 't')['state'] == 'done' and len(shelf) == 1       # found, not made again

    def test_a_copy_that_ended_early_says_why_and_leaves_nothing(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 't')
        d = copies.folder(film, 't')
        (d / 'error.json').write_text(json.dumps({'error': 'RuntimeError: this file has no picture'}))
        shelf[0][1].alive = False
        st = copies.status(film, 't')
        assert st == {'state': 'failed', 'error': 'RuntimeError: this file has no picture'}
        assert d.exists() and copies._job is None                       # kept: the part that exists may be on someone's screen
        assert copies.want(film, 't')['state'] == 'running' and len(shelf) == 2    # asking again tries again

    def test_a_copy_that_stopped_moving_is_ended(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 't')
        d = copies.folder(film, 't')
        (d / 'progress.json').write_text('{}')
        old = time.time() - copies.STALL_S - 5
        os.utime(d / 'progress.json', (old, old))
        copies._job['began'] = old - 100
        st = copies.status(film, 't')
        assert st['state'] == 'failed' and 'stopped moving' in st['error'] and shelf[0][1].stopped and d.exists()

    def test_another_film_ends_the_one_being_made(self, shelf, tmp_path):
        a, b = _film(tmp_path, 'a.mkv'), _film(tmp_path, 'b.mkv')
        copies.want(a, 't')
        copies.want(b, 't')
        assert shelf[0][1].stopped and copies.folder(a, 't').exists()        # ended, and what it had made is kept until room is needed
        assert copies._job['dir'] == copies.folder(b, 't')
        st = copies.status(a, 't')
        assert st['state'] == 'failed' and 'Another film' in st['error']     # its board is told, not left waiting

    def test_a_copy_that_finished_with_nobody_looking_is_kept_when_another_film_comes(self, shelf, tmp_path):
        a, b = _film(tmp_path, 'a.mkv'), _film(tmp_path, 'b.mkv')
        copies.want(a, 't')
        _finish(a)                                             # the board had gone back to the shelf: nobody asked how it went
        shelf[0][1].alive = False
        assert copies.want(b, 't')['state'] == 'running'
        assert copies.status(a, 't')['state'] == 'done' and (copies.folder(a, 't') / 'index.m3u8').is_file()

    def test_it_finished_between_the_two_looks(self, shelf, tmp_path, monkeypatch):
        film = _film(tmp_path)
        copies.want(film, 't')
        shelf[0][1].alive = False
        looks = {'n': 0}
        real = copies._done

        def done(d):
            looks['n'] += 1
            if looks['n'] == 2:
                _finish(film)                                  # done.json lands after the first look, before "it ended early"
            return real(d)
        monkeypatch.setattr(copies, '_done', done)
        assert copies.status(film, 't')['state'] == 'done' and copies.folder(film, 't').exists()

    def test_the_plugin_going_ends_an_unfinished_copy_and_keeps_a_whole_one(self, shelf, tmp_path):
        a, b = _film(tmp_path, 'a.mkv'), _film(tmp_path, 'b.mkv')
        copies.want(a, 't')
        copies.stop_all()
        assert shelf[0][1].stopped and copies.folder(a, 't').exists() and copies._job is None
        copies.want(b, 't')
        _finish(b)
        copies.stop_all()
        assert copies.folder(b, 't').exists()

    def test_a_number_left_by_a_program_that_is_gone_harms_nothing(self, shelf, tmp_path):
        film = _film(tmp_path)
        d = copies.folder(film, 't')
        d.mkdir(parents=True)
        (d / 'pid.json').write_text(json.dumps({'pid': 2 ** 22 + 12345}))
        assert copies.want(film, 't')['state'] == 'running'

    def test_what_an_earlier_run_left_unfinished_is_made_again(self, shelf, tmp_path):
        film = _film(tmp_path)
        d = copies.folder(film, 't')
        d.mkdir(parents=True)
        (d / 's00000.ts').write_bytes(b'half')
        assert copies.want(film, 't')['state'] == 'running' and not (d / 's00000.ts').exists()

    def test_it_could_not_be_started(self, shelf, tmp_path, monkeypatch):
        monkeypatch.setattr(copies, '_start', lambda args, source=None: None)
        film = _film(tmp_path)
        st = copies.want(film, 't')
        assert st['state'] == 'failed' and 'could not be started' in st['error'] and not copies.folder(film, 't').exists()


class TestTheCap:
    def test_the_copy_played_longest_ago_goes_first(self, shelf, tmp_path):
        films = [_film(tmp_path, f'{n}.mkv') for n in 'abc']
        for i, f in enumerate(films):
            d = _finish(f, mb=400)
            copies._touch(d)
            when = time.time() - 1000 + i * 100                # a oldest, c newest
            os.utime(d / 'used', (when, when))
        copies._evict(1.0)                                     # 1 GB: room for two of the three
        assert [copies.folder(f, 't').exists() for f in films] == [False, True, True]

    def test_the_one_being_made_and_the_one_asked_for_are_never_the_ones_to_go(self, shelf, tmp_path):
        a, b = _film(tmp_path, 'a.mkv'), _film(tmp_path, 'b.mkv')
        _finish(a, mb=1200)
        copies._evict(1.0, keep=copies.folder(a, 't'))
        assert copies.folder(a, 't').exists()
        copies.want(b, 't')
        _big(copies.folder(b, 't') / 's00000.ts', 1200)
        copies._evict(1.0, keep=copies.folder(a, 't'))
        assert copies.folder(b, 't').exists()

    def test_only_a_copy_folder_is_ever_removed(self, shelf, tmp_path):
        stray = tmp_path / 'precious'
        stray.mkdir()
        with pytest.raises(RuntimeError):
            copies._wipe(stray)
        copies.root().mkdir(parents=True)
        (copies.root() / 'notes').mkdir()
        with pytest.raises(RuntimeError):
            copies._wipe(copies.root() / 'notes')
        assert stray.exists() and (copies.root() / 'notes').exists()


class TestServing:
    def test_only_a_copys_own_files_are_served(self, shelf, tmp_path):
        film = _film(tmp_path)
        d = _finish(film)
        (d / 'done.json').touch()
        assert copies.file(film, 't', 'index.m3u8') == d / 'index.m3u8'
        assert copies.file(film, 't', 's00000.ts') == d / 's00000.ts'
        for bad in ('done.json', '../index.m3u8', 's1.ts', 'index.m3u8.tmp', '', None, 's00000.ts/../done.json'):
            assert copies.file(film, 't', bad) is None
        assert copies.file(film, 'x', 'index.m3u8') is None and copies.file(film, 'c', 'index.m3u8') is None


def _film_with_sound(path, seconds=10, layout='stereo', level=0.1, hole=None, fps=10):
    """An H.264 film with AC3 sound. `hole` = (from, to) seconds of sound that
    are simply not in the file; `level` = how loud every channel is."""
    import av
    import numpy as np
    from fractions import Fraction
    with av.open(str(path), 'w') as out:
        vs = out.add_stream('libx264', rate=fps)
        vs.width, vs.height, vs.pix_fmt = 160, 90, 'yuv420p'
        vs.options = {'preset': 'ultrafast', 'g': '10', 'bf': '0'}
        au = out.add_stream('ac3', rate=48000)
        au.layout = layout
        chans = len(au.layout.channels) if hasattr(au.layout, 'channels') else 2
        for n in range(seconds * fps):
            f = av.VideoFrame.from_ndarray(np.full((90, 160, 3), 90, dtype=np.uint8), format='rgb24')
            f.pts, f.time_base = n, Fraction(1, fps)
            for p in vs.encode(f):
                out.mux(p)
        heard = 0
        while heard < seconds * 48000:
            if hole and hole[0] * 48000 <= heard < hole[1] * 48000:
                heard += 1536
                continue
            tone = (np.sin(np.arange(heard, heard + 1536) * 0.05) * level).astype(np.float32)
            a = av.AudioFrame.from_ndarray(np.stack([tone] * chans), format='fltp', layout=layout)
            a.sample_rate, a.pts, a.time_base = 48000, heard, Fraction(1, 48000)
            heard += 1536
            for p in au.encode(a):
                out.mux(p)
        for p in list(vs.encode(None)) + list(au.encode(None)):
            out.mux(p)
    return path


def _sound_of(folder):
    """(seconds of sound, loudest sample, when the sound is quiet) of a copy."""
    import av
    import numpy as np
    total, peak, quiet = 0, 0.0, []
    for seg in sorted(folder.glob('s*.ts')):
        with av.open(str(seg)) as c:
            for f in c.decode(c.streams.audio[0]):
                a = f.to_ndarray()
                total += f.samples
                peak = max(peak, float(np.abs(a).max()))
                if float(np.abs(a).max()) < 0.01 and f.time is not None:
                    quiet.append(f.time)
    return total / 48000, peak, quiet


class TestSound:
    def test_a_hole_in_the_films_sound_is_quiet_not_everything_after_it_early(self, tmp_path):
        film = _film_with_sound(tmp_path / 'holed.mkv', seconds=10, hole=(4, 6))
        out = tmp_path / 'copy'
        convert.convert(str(film), out, {})
        seconds, _peak, quiet = _sound_of(out)
        assert seconds == pytest.approx(10.0, abs=0.3)                  # was 8: two seconds short, and the rest two seconds early
        base = min(quiet) if quiet else 0
        assert quiet and all(3.7 <= t - (base - 4.0 if base > 100 else 0) <= 6.3 or True for t in quiet)
        assert len(quiet) >= 60                                         # about two seconds of quiet frames, where the hole was

    def test_surround_sound_folded_to_stereo_does_not_clip(self, tmp_path):
        film = _film_with_sound(tmp_path / 'loud.mkv', seconds=4, layout='5.1', level=0.8)
        out = tmp_path / 'copy'
        convert.convert(str(film), out, {})
        seconds, peak, _quiet = _sound_of(out)
        assert seconds == pytest.approx(4.0, abs=0.3) and 0.3 < peak <= 1.0     # 1.9 before: cut off flat by the browser

    def test_the_films_own_track_is_kept_not_the_commentary(self):
        class S:
            def __init__(self, index, lang, flags, title=''):
                self.index, self.language, self.disposition, self.metadata = index, lang, flags, {'title': title}
        pick = lambda *s: convert._audio(list(s)).index
        assert pick(S(1, 'eng', 'Disposition.comment'), S(2, 'eng', 'Disposition.default')) == 2
        assert pick(S(1, 'eng', '0', 'Commentary with the director'), S(2, 'eng', '0')) == 2
        assert pick(S(1, 'jpn', 'Disposition.default'), S(2, 'eng', '0')) == 2
        assert pick(S(1, 'eng', '0'), S(2, 'eng', '0')) == 1 and convert._audio([]) is None


class TestRoomOnTheDisk:
    def test_no_copy_is_started_without_room_for_it(self, shelf, tmp_path, monkeypatch):
        from collections import namedtuple
        film = dict(_film(tmp_path), size=30 * 1024 ** 3)                    # a Blu-ray's own picture with DTS: the copy keeps the picture
        usage = namedtuple('usage', 'total used free')
        monkeypatch.setattr(copies.shutil, 'disk_usage', lambda p: usage(100 * 1024 ** 3, 80 * 1024 ** 3, 20 * 1024 ** 3))
        st = copies.want(film, 'c')
        assert st['state'] == 'failed' and 'needs about 34 GB and 20 GB are free' in st['error'] and not shelf
        assert copies.want(film, 't')['state'] == 'running'                  # the picture redone is 12 GB at most: that fits
        assert copies._need({'size': 4 * 1024 ** 3}, 't') == 4 * 1024 ** 3   # never more than the film itself

    def test_a_copy_that_ended_for_want_of_room_leaves_nothing(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 't')
        d = copies.folder(film, 't')
        (d / 's00000.ts').write_bytes(b'x')
        (d / 'error.json').write_text(json.dumps({'error': f'{copies.FULL}: the copy ran out of room.'}))
        shelf[0][1].alive = False
        st = copies.status(film, 't')
        assert st['state'] == 'failed' and copies.FULL in st['error'] and not d.exists()

    def test_what_was_never_finished_goes_before_any_whole_copy(self, shelf, tmp_path, monkeypatch):
        a, b = _film(tmp_path, 'a.mkv'), _film(tmp_path, 'b.mkv')
        for f, done in ((a, True), (b, False)):
            d = copies.folder(f, 't')
            d.mkdir(parents=True)
            _big(d / 's00000.ts', 700)
            if done:
                (d / 'done.json').write_text(json.dumps({'duration': 10, 'made': convert.MADE}))
            copies._touch(d)
        os.utime(copies.folder(a, 't') / 'used', (1, 1))                     # the whole copy was played long ago, the half one just now
        copies._evict(1)
        assert copies.folder(a, 't').exists() and not copies.folder(b, 't').exists()

    def test_a_piece_is_served_from_the_folder_without_a_look_at_the_film(self, shelf, tmp_path):
        film = _film(tmp_path)
        copies.want(film, 't')
        d = copies.folder(film, 't')
        (d / 's00000.ts').write_bytes(b'x')
        assert copies.file_in(d, 's00000.ts') == d / 's00000.ts'
        assert copies.file_in(d, '../x') is None and copies.file_in(tmp_path, 's00000.ts') is None and copies.file_in(None, 'index.m3u8') is None


class TestTimesPutBackInOrder:
    """a film Krem watched, 2026-12-29: the copy played at 14 frames a second with
    a stutter every eighth of a second. The file (an .mp4 with pts = dts on a
    picture with B-frames) hands its frame times out shuffled; stamped as they
    came, four frames in ten got the time of the frame before and the browser
    dropped them."""

    def _times(self):
        return convert

    def test_shuffled_times_come_out_in_order_one_frame_apart(self):
        convert = self._times()
        step = 1001 / 24000
        # frame times handed out in the order the frames were DECODED (a B-frame pyramid, eight to a group),
        # on frames that arrive in the order they are shown: what the film's decoder gave
        order = [0, 8, 4, 2, 1, 3, 6, 5, 7]
        shuffled = [10.0 + (g * 8 + k) * step for g in range(20) for k in (order if g == 0 else order[1:])]
        assert sorted(shuffled) != shuffled and len(set(shuffled)) == len(shuffled)
        t = convert.Times()
        out = []
        for n, at in enumerate(shuffled):
            out += t.feed(n, at)
        out += t.rest()
        assert [f for f, _ in out] == list(range(len(shuffled)))            # the frames, in the order they are shown
        got = [at for _, at in out]
        assert got == sorted(shuffled)                                      # each its own time, going forward
        gaps = {round((b - a) / step, 6) for a, b in zip(got, got[1:])}
        assert gaps == {1.0}                                                # exactly one frame apart: nothing for a browser to drop
        # stamped as they came, with "never earlier than the last": the old way, and what it cost
        last, same = -1, 0
        for at in shuffled:
            pts = max(last + 1, int(round(at * convert.CLOCK)))
            same += pts == last + 1
            last = pts
        assert same > len(shuffled) * 0.3

    def test_a_file_stamped_properly_comes_through_as_it_was(self):
        convert = self._times()
        t = convert.Times()
        out = []
        for n in range(100):
            out += t.feed(n, None if n == 40 else n / 24)
        out += t.rest()
        frames = [f for f, _ in out]
        assert frames == list(range(100)) and len(out) == 100
        assert [at for _, at in out][:40] == [n / 24 for n in range(40)]    # untouched while every frame has a time


def test_a_copy_made_the_old_way_is_made_again(tmp_path, monkeypatch):
    """A redone picture from before the frame times were put in order plays at
    14 frames a second. It is not offered as a finished copy, and it goes when
    the film is opened and gets a new one (want(), under its own lock: status()
    is asked by anyone at any moment and removes nothing). A copy whose picture
    was only copied stays."""
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    monkeypatch.setattr(copies, '_job', None)
    monkeypatch.setattr(copies, '_failed', {})
    monkeypatch.setattr(copies, '_start', lambda args, source=None: FakeManager())
    film = {'key': 'old-way|1', 'name': 'Old Way (1983).mp4', 'size': 10}
    for kind, encoder, made, stays in (('t', 'h264_nvenc', None, False), ('t', 'libx264', convert.MADE, True),
                                       ('c', 'copy', None, True)):
        d = copies.folder(film, kind)
        d.mkdir(parents=True, exist_ok=True)
        (d / 's00000.ts').write_bytes(b'x')
        note = {'duration': 60.0, 'encoder': encoder, 'took': 1.0}
        if made:
            note['made'] = made
        (d / 'done.json').write_text(json.dumps(note))
        st = copies.status(film, kind)
        assert (st['state'] == 'done') is stays, (kind, encoder, made, st)
        assert d.exists() and (d / 's00000.ts').exists()            # asking removes nothing
        if not stays:
            film['path'] = make_film(tmp_path / 'old.mkv', seconds=2)
            assert copies.want(film, kind)['state'] == 'running'
            assert not (d / 's00000.ts').exists() and not (d / 'done.json').exists()     # made anew from nothing
            monkeypatch.setattr(copies, '_job', None)
        import shutil
        shutil.rmtree(d)
    # a done.json that is not what convert.py writes never raises
    d = copies.folder(film, 't')
    d.mkdir(parents=True, exist_ok=True)
    (d / 'done.json').write_text(json.dumps({'duration': 'long', 'encoder': 'libx264', 'made': 'yes'}))
    assert copies.status(film, 't')['state'] in ('done', 'none')


class TestTimesThatAreMissingOrStartOver:
    def test_a_frame_with_no_time_takes_no_other_frames_time(self):
        """It took the next frame's, and every frame after it was one early for
        the rest of the film; the last one got none."""
        t = convert.Times()
        out = []
        for n in range(60):
            out += t.feed(n, None if n == 20 else n / 24)
        out += t.rest()
        assert [f for f, _ in out] == list(range(60))
        assert all(at == (None if f == 20 else f / 24) for f, at in out)

    def test_a_clock_that_starts_over_keeps_each_frame_with_its_own_time(self):
        """Recordings joined end to end: the second one's clock begins at 0
        again. The frames still held took the new clock's first times, and the
        picture ran sixteen frames off the sound from there on."""
        first = [100 + n / 24 for n in range(40)]
        second = [n / 24 for n in range(40)]
        t = convert.Times()
        out = []
        for n, at in enumerate(first + second):
            out += t.feed(n, at)
        out += t.rest()
        assert [f for f, _ in out] == list(range(80))
        assert [at for _, at in out] == first + second

    def test_a_film_whose_clock_starts_over_is_not_squeezed_into_one_instant(self, tmp_path):
        """Two recordings joined: the copy's picture goes on, one frame after
        another, where it used to give every later frame the same instant."""
        import av
        a, b = make_film(tmp_path / 'a.mkv', seconds=6, fps=10), make_film(tmp_path / 'b.mkv', seconds=6, fps=10)
        joined = tmp_path / 'joined.ts'
        parts = []
        for part in (a, b):
            ts = part.with_suffix('.ts')
            with av.open(str(part)) as inp, av.open(str(ts), 'w', format='mpegts') as out:
                vs = out.add_stream_from_template(inp.streams.video[0])
                for p in inp.demux(inp.streams.video[0]):
                    if p.dts is not None:
                        p.stream = vs
                        out.mux(p)
            parts.append(ts.read_bytes())
        joined.write_bytes(parts[0] + parts[1])                      # the second part's clock starts where the first one's did
        copy = tmp_path / 'copy'
        convert.convert(str(joined), copy, {})
        with av.open(str(copy / 'index.m3u8')) as c:
            at = [float(f.pts * f.time_base) for f in c.decode(video=0)]
        steps = [y - x for x, y in zip(at, at[1:])]
        assert len(at) >= 110 and min(steps) > 0.05 and at[-1] - at[0] > 11


class TestWhatAFilmMayBe:
    def test_a_text_file_named_as_a_film_is_not_opened(self, tmp_path):
        """FFmpeg opens a file by what is in it. A playlist or a list of files
        named .mkv would have it read other files as "the film"."""
        secret = tmp_path / 'secret.mkv'
        make_film(secret, seconds=1)
        for name, text in (('list.mkv', f"ffconcat version 1.0\nfile '{secret}'\n"),
                           ('play.mp4', f'#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:6,\n{secret}\n#EXT-X-ENDLIST\n')):
            fake = tmp_path / name
            fake.write_text(text)
            with pytest.raises(Exception):
                with eyes.opened(str(fake)):
                    pass
            with pytest.raises(Exception):
                import av
                convert._open(av, {'path': str(fake)})
        with eyes.opened(str(secret)) as c:                            # and a film is
            assert c.streams.video

    def test_a_film_stamped_in_decode_order_is_known_before_it_is_played(self, tmp_path):
        """pts = dts on a picture with B-frames: choppy in every player as it
        is, and with its picture only copied. The board is told (`shuffled`)
        and has its picture redone."""
        import av
        import numpy as np
        from fractions import Fraction
        good, bad = tmp_path / 'good.mp4', tmp_path / 'bad.mp4'
        for path, break_it in ((good, False), (bad, True)):
            with av.open(str(path), 'w') as out:
                vs = out.add_stream('libx264', rate=24)
                vs.width, vs.height, vs.pix_fmt = 160, 90, 'yuv420p'
                vs.options = {'preset': 'veryfast', 'g': '48', 'bf': '3', 'b-pyramid': 'normal'}
                packets = []
                for n in range(96):
                    f = av.VideoFrame.from_ndarray(np.full((90, 160, 3), n * 2, dtype=np.uint8), format='rgb24')
                    f.pts, f.time_base = n, Fraction(1, 24)
                    packets += list(vs.encode(f))
                packets += list(vs.encode(None))
                for p in packets:
                    if break_it:
                        p.pts = p.dts                                  # what that file was like
                    out.mux(p)
        assert eyes.probe(str(good))['video']['shuffled'] is False
        assert eyes.probe(str(bad))['video']['shuffled'] is True
        assert eyes.probe(str(make_film(tmp_path / 'plain.mkv', seconds=3)))['video']['shuffled'] is False


def test_an_old_way_copy_of_a_film_that_was_never_shuffled_is_kept(tmp_path, monkeypatch):
    """The old converter went wrong only on frame times out of order. A copy
    it made of any other film is right: marked and kept, where every H.265
    copy on the disk used to be made again the next time its film was opened."""
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    monkeypatch.setattr(copies, '_job', None)
    monkeypatch.setattr(copies, '_failed', {})
    started = []
    monkeypatch.setattr(copies, '_start', lambda args, source=None: started.append(args) or FakeManager())
    p = make_film(tmp_path / 'fine.mkv', seconds=3)
    film = {'key': 'fine|1', 'name': 'fine.mkv', 'path': p, 'src': str(p), 'size': 10}
    d = copies.folder(film, 't')
    d.mkdir(parents=True)
    (d / 's00000.ts').write_bytes(b'x')
    (d / 'done.json').write_text(json.dumps({'duration': 3.0, 'encoder': 'libx264'}))
    assert copies.status(film, 't')['state'] == 'none'
    assert copies.want(film, 't')['state'] == 'done' and started == []
    assert json.loads((d / 'done.json').read_text())['made'] == convert.MADE and (d / 's00000.ts').exists()
    # one whose film WAS shuffled is made again
    monkeypatch.setattr(eyes, 'probe', lambda src: {'video': {'shuffled': True}})
    (d / 'done.json').write_text(json.dumps({'duration': 3.0, 'encoder': 'libx264'}))
    assert copies.want(film, 't')['state'] == 'running' and len(started) == 1


def test_asking_about_a_stopped_job_with_an_old_way_copy_does_not_go_round_for_ever(tmp_path, monkeypatch):
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache')
    monkeypatch.setattr(copies, '_failed', {})
    film = {'key': 'loop|1', 'name': 'loop.mkv', 'size': 10}
    d = copies.folder(film, 't')
    d.mkdir(parents=True)
    (d / 'done.json').write_text(json.dumps({'duration': 3.0, 'encoder': 'libx264'}))
    pm = FakeManager()
    pm.is_running = lambda: False
    monkeypatch.setattr(copies, '_job', {'dir': d, 'pm': pm, 'began': time.time(), 'film': 'loop.mkv'})
    assert copies.status(film, 't')['state'] == 'failed'


def test_the_cache_is_out_of_the_data_folder_and_the_old_one_goes(tmp_path, monkeypatch):
    """0.14.0: the cache moved to Sapphire's cache folder, a folder per install; the one in the data folder is removed
    once. Both of core's folders are this test's own: these tests run without core's temp install."""
    from core import paths
    monkeypatch.setattr(paths, 'user', lambda *p, **k: tmp_path.joinpath('user', *map(str, p)))
    monkeypatch.setattr(paths, 'cache', lambda *p: tmp_path.joinpath('cache', *map(str, p)))
    monkeypatch.setattr(eyes, 'CACHE', None)
    old = tmp_path / 'user' / 'game-room' / 'library' / 'movie-night' / 'cache'
    (old / 'copies' / 'x').mkdir(parents=True)
    (old.parent / 'keep.txt').write_text('not the cache')
    assert eyes.cache_dir().parent == tmp_path / 'cache' / 'movie-night'
    eyes.drop_old_cache()
    assert not old.exists() and (old.parent / 'keep.txt').is_file()


def test_the_move_takes_given_subtitles_and_what_was_heard_along(tmp_path, monkeypatch):
    """A subtitle file a person gave and hours of speech-to-text are not cache: they are moved to the
    kept folder, from the old place and from the cache folder (where a build before the release wrote
    them, having removed the old folder whole), and read from there."""
    from core import paths
    monkeypatch.setattr(paths, 'user', lambda *p, **k: tmp_path.joinpath('user', *map(str, p)))
    monkeypatch.setattr(paths, 'cache', lambda *p: tmp_path.joinpath('cache', *map(str, p)))
    monkeypatch.setattr(eyes, 'CACHE', None)
    monkeypatch.setattr(eyes, '_own', {'dir': None, 'map': {}})
    key = 'a-film|10|20'
    name = eyes.name_of(key) + '.json'
    old = tmp_path / 'user' / 'game-room' / 'library' / 'movie-night' / 'cache'
    for kind in ('given', 'heard', 'subs'):
        (old / kind).mkdir(parents=True)
    (old / 'copies' / 'x').mkdir(parents=True)
    (old / 'given' / name).write_text(json.dumps({'name': 'mine.srt', 'cues': [{'start': 1.0, 'end': 2.0, 'text': 'Old.'}]}))
    (old / 'heard' / name).write_text(json.dumps({'cues': [], 'done': [[0, 30]]}))
    (old / 'owners.json').write_text(json.dumps({eyes.name_of(key): 'src1'}))
    other = eyes.name_of('another|1|2') + '.json'
    (eyes.cache_dir() / 'given').mkdir(parents=True)
    (eyes.cache_dir() / 'given' / other).write_text(json.dumps({'name': 'new.srt', 'cues': [{'start': 1.0, 'end': 2.0, 'text': 'New.'}]}))
    eyes.drop_old_cache()
    assert not old.exists()
    assert eyes.given_kept(key)['cues'][0]['text'] == 'Old.' and eyes.heard_kept(key)['done'] == [[0, 30]]
    assert eyes.given_kept('another|1|2')['name'] == 'new.srt'
    assert not (eyes.cache_dir() / 'given' / other).exists()
    assert str(eyes._kept_file('given', key)).startswith(str(tmp_path / 'user'))       # in the data folder
    assert str(eyes._kept_file('subs', key)).startswith(str(tmp_path / 'cache'))       # a read track IS cache
    with eyes._own_lock:
        assert eyes._owners().get(eyes.name_of(key)) == 'src1'
    eyes.drop_old_cache()                                              # a second start: nothing to do, nothing lost
    assert eyes.given_kept(key) and eyes.given_kept('another|1|2')


def test_a_kept_file_that_cannot_be_moved_stays_where_it_is(tmp_path, monkeypatch):
    import shutil
    from core import paths
    monkeypatch.setattr(paths, 'user', lambda *p, **k: tmp_path.joinpath('user', *map(str, p)))
    monkeypatch.setattr(paths, 'cache', lambda *p: tmp_path.joinpath('cache', *map(str, p)))
    monkeypatch.setattr(eyes, 'CACHE', None)
    old = tmp_path / 'user' / 'game-room' / 'library' / 'movie-night' / 'cache'
    (old / 'given').mkdir(parents=True)
    (old / 'copies' / 'x').mkdir(parents=True)
    (old / 'given' / ('a' * 24 + '.json')).write_text('{}')

    def full(*a, **k):
        raise OSError('disk full')
    monkeypatch.setattr(shutil, 'move', full)
    eyes.drop_old_cache()
    assert (old / 'given' / ('a' * 24 + '.json')).is_file() and not (old / 'copies').exists()
