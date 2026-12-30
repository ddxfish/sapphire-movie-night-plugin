# daemon.py — nothing runs here. It exists for stop(): when the plugin is
# unloaded, reloaded or Sapphire shuts down, the copy being made is ended, so
# no convert.py is left writing a folder the next load knows nothing about.
import sys
from pathlib import Path

_PLUGIN_ROOT = str(Path(__file__).absolute().parent)          # .absolute(), never .resolve()
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)


def start(plugin_loader, settings):
    return None


def stop():
    try:
        import copies
        copies.stop_all()
    except Exception:
        pass
