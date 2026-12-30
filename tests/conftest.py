"""Movie Night's own tests: the plugin's modules by their own names, a stand-in
for the plugin's state file, and small films made here with PyAV. Nothing in
these tests reads or writes the install's own state."""
import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

import pytest

# The app's own data folder for this run is a temp one, set before anything of core is imported
# (core/paths.py reads SAPPHIRE_TEST_BASE once, at import; Sapphire's root conftest does the same for
# the app's tests, and it is not in force here: these run with --confcutdir=.). Whatever a test
# reaches core for by mistake (plugin state, settings, a chat) is then not the install's.
if not os.environ.get('SAPPHIRE_TEST_BASE'):
    import atexit
    import shutil
    os.environ['SAPPHIRE_TEST_BASE'] = tempfile.mkdtemp(prefix='movie-night-tests-')
    atexit.register(shutil.rmtree, os.environ['SAPPHIRE_TEST_BASE'], True)

_ROOT = Path(__file__).absolute().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


class FakeStore:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def save(self, key, value):
        self.data[key] = value


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    """sources.py on a state of its own, seeded as an install with no sources,
    and eyes.py's cache in a folder of the test's. For EVERY test here, asked
    for or not: two tests that added a source without asking for this wrote
    their folders onto the real install's shelf (2026-12-29). A test that
    wants another cache folder sets eyes.CACHE itself, after this."""
    import eyes
    import sources
    fake = FakeStore({sources.STATE_KEY: []})
    monkeypatch.setattr(sources, '_store', lambda: fake)
    monkeypatch.setattr(eyes, 'CACHE', tmp_path / 'cache-of-the-test')
    monkeypatch.setattr(eyes, '_gone', set())
    sources.forget_scans()
    yield fake
    sources.forget_scans()


def make_film(path, seconds=12, fps=10, size=(160, 90), gop=10, sound=None, start=0.0):
    """A real little H.264 film: frame n is a grey of brightness n, so a frame
    read back says which moment it is. `sound` = a codec for a sound track
    ('ac3'); `start` = where the file's own clock begins, in seconds."""
    import av
    import numpy as np
    with av.open(str(path), 'w') as out:
        vs = out.add_stream('libx264', rate=fps)
        vs.width, vs.height, vs.pix_fmt = size[0], size[1], 'yuv420p'
        vs.options = {'preset': 'ultrafast', 'g': str(gop), 'bf': '0'}
        au = fifo = None
        if sound:
            au = out.add_stream(sound, rate=48000)
            au.layout = 'stereo'
            fifo, heard = av.AudioFifo(), int(start * 48000)
            size_a = 1536 if sound == 'ac3' else 1024
        for n in range(seconds * fps):
            arr = np.full((size[1], size[0], 3), min(255, n * 2), dtype=np.uint8)
            f = av.VideoFrame.from_ndarray(arr, format='rgb24')
            f.pts, f.time_base = n + int(start * fps), Fraction(1, fps)
            for p in vs.encode(f):
                out.mux(p)
            if au is not None and n % fps == 0:
                tone = (np.sin(np.arange(48000) * 0.05) * 0.1).astype(np.float32)
                a = av.AudioFrame.from_ndarray(np.stack([tone, tone]), format='fltp', layout='stereo')
                a.sample_rate = 48000
                fifo.write(a)
                while fifo.samples >= size_a:
                    chunk = fifo.read(size_a)
                    chunk.pts, chunk.time_base = heard, Fraction(1, 48000)
                    heard += size_a
                    for p in au.encode(chunk):
                        out.mux(p)
        for p in vs.encode(None):
            out.mux(p)
        if au is not None:
            for p in au.encode(None):
                out.mux(p)
    return path


@pytest.fixture
def film_file(tmp_path):
    folder = tmp_path / 'films'
    folder.mkdir()
    return make_film(folder / 'Border.Run.1999.mkv')
