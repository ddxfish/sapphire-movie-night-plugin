# hooks/ghost.py — a turn the PERSON sends on a Movie Night session knows the
# film: its title, where it is, and the lines since her last line, on the
# ghost rail (never saved; the next turn of her own carries those lines into
# the chat). Her own turns get nothing here: their cue is the scene.
import logging
import sys
from pathlib import Path

_PLUGIN_ROOT = str(Path(__file__).absolute().parent.parent)   # .absolute(), never .resolve()
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

logger = logging.getLogger(__name__)


def ghost_inject(event):
    chat = getattr(event, 'chat_name', None)
    if not chat:
        return
    if getattr(event, 'by_person', True) is False:
        return                                          # a reminder, a task, an outside ask: nobody is "talking to you now"
    try:
        import watch
        text = watch.ghost(chat, getattr(event, 'input', '') or '')
    except Exception as e:
        logger.warning(f"[MOVIE] no film line for this turn: {e}")
        return
    if text:
        event.ghost_text = text


handle = ghost_inject
