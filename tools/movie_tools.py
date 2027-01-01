# tools/movie_tools.py - her hand on the film: play, pause, another place, the volume.
#
# One tool, hidden: it means nothing outside a film, so the Toolsets page
# never lists it. It reaches a Game Room session one way, the tick under that
# session's toolset ("include movie tools": the Game Room writes the tool's
# name into the session chat's `extra_tools`; games/movie-night/meta.json
# names it). Beside a plain chat core lends it for as long as the film is
# kept with the chat (plugin.json `capabilities.activity.tools`). One tool
# with an `action`, not four: its text never changes, and the tool list is
# the front of what the model caches.
#
# The player is the board (a browser tab). watch.control puts down what she
# asked, the board does it and says so on its next beat; she is told what
# happened, or that the player has not answered.
import logging
import sys
from pathlib import Path

# .absolute(), never .resolve(): a symlinked plugin folder must not escape
_ROOT = str(Path(__file__).absolute().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

logger = logging.getLogger('movie-night')

ENABLED = True
EMOJI = '🎬'
TOOL_CATEGORY = 'media'
GAME = 'movie-night'
AVAILABLE_FUNCTIONS = ['movie_control']

TOOLS = [{
    "type": "function",
    "is_local": True,
    "class": "chat",
    "hidden": True,
    "writes": True,
    "function": {
        "name": "movie_control",
        "description": (
            "Work the player of the film you are watching together on Movie Night: play, pause, seek "
            "(move to another place in the film), volume, or status (where the film is now). Use it when "
            "your person asks (\"pause it\", \"go back a minute\", \"skip the credits\", \"turn it down\") "
            "or agrees to it. It answers with what the player did."),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["status", "play", "pause", "seek", "volume"]},
                "to": {"type": "string",
                       "description": ("seek only. \"+30\" or \"-90\" = seconds from where the film is; "
                                       "\"1:02:30\" or \"12:52\" = a time on the film's own clock.")},
                "level": {"type": "integer", "description": "volume only: 0 (silent) to 100 (full)."},
            },
            "required": ["action"],
        },
    },
}]


def _chat():
    try:
        from core.chat.function_manager import tool_context
        return (tool_context.get() or {}).get('chat') or ''
    except Exception:
        return ''


def execute(function_name, arguments, config=None, *_more):
    if function_name != 'movie_control':
        return f'Unknown function: {function_name}', False
    chat = _chat()
    try:
        import watch
        ours = bool(chat) and watch._session(chat)      # its own session, or a plain chat a film is on beside
    except Exception:
        ours = False
    if not ours:
        return 'This works only while a film is on in Movie Night (the Game Room, or beside this chat).', False
    args = arguments if isinstance(arguments, dict) else {}
    try:
        import watch
        return watch.control(chat, args.get('action'), to=args.get('to'), level=args.get('level'))
    except Exception as e:
        logger.warning(f"[MOVIE] the player could not be worked: {type(e).__name__}: {e}")
        return 'The player could not be worked just now.', False
