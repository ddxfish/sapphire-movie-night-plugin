# daemon.py — nothing runs here. start() tells core that watch.py is asked
# what she sees at her own turns on a film. stop(): when the plugin is
# unloaded, reloaded or Sapphire shuts down, a film on a board is taken off it
# (its player would go on streaming from the old code, with the board still
# lent to it and no page able to stop it), her clock and the film's record
# beside a chat are let go (nothing would be left to say what she sees), and
# the copy being made is ended, so no convert.py is left writing a folder the
# next load knows nothing about.
import sys
from pathlib import Path

_PLUGIN_ROOT = str(Path(__file__).absolute().parent)          # .absolute(), never .resolve()
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)


def start(plugin_loader, settings):
    try:
        import eyes
        eyes.drop_old_cache()
    except Exception:
        pass
    try:
        import watch
        watch.listen()
        watch.carry_over()
    except Exception:
        pass
    return None


def stop():
    # a film on a board first: its player beats by itself, and a beat of its own must not land after
    # what follows has been let go
    try:
        import cast
        cast.stop_all()
    except Exception:
        pass
    try:
        import watch
        watch.let_go()
        watch.listen(False)
    except Exception:
        pass
    try:
        import copies
        copies.stop_all()
    except Exception:
        pass
