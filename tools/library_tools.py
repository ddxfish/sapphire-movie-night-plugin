# tools/library_tools.py - her own look at the shelf, and her hand on what goes on.
#
# movie_control (tools/movie_tools.py) works a film that is already on. This
# is what comes before it: what there is to watch (list), a title found by a
# word or two (search), and one put on (play). She names a film by its title;
# shelf.py turns titles into the shelf and a title back into one film.
#
# play beside a plain chat: the film plays on the chat page's own board. The
# tool tells core it put something on its own app (core/app_view.open_mine),
# and core opens Movie Night beside the chat as HER open: it takes the column
# as a person's click would (never from another app that has something on),
# on the tab that ran her turn, and every other screen painting the chat gets
# the "Open beside the chat" card. watch.open_film hands the film to that
# board: at once when it is open, else when Movie Night opens there within a
# few minutes. (A core before open_mine: a marker of the plugin's own, which
# opens only a free column and draws no card.) In a Movie Night session of
# the Game Room the room's board is open already and takes it from the bus.
#
# play with `on`: the film goes to a board's glass with its sound (cast.py: the
# server is the player, so no page has to be open; "I'm sending it to the
# speaker by your bed"). She names the board in her own words and _board finds
# the one she means among those that can show a film now, or offers them back.
# A chat page of this chat that is open becomes the film's remote. stop takes
# a film off: off its board, or off the page (back to the shelf).
#
# One tool with an `action`: its text never changes (the tool list is the
# front of what the model caches), and every answer is capped (shelf.py).
# Not hidden: a person ticks it into her toolset like any other tool. Class
# `files`: an API key that may not read this machine's files does not get the
# titles of its films through her either.
import logging
import re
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
PLUGIN = 'game-movie-night'
KINDS = ('movies', 'tv', 'sports', 'home', 'ambient', 'other')        # sources.CATEGORIES, as the schema names them
AVAILABLE_FUNCTIONS = ['movie_library']

TOOLS = [{
    "type": "function",
    "is_local": True,
    "class": "files",
    "writes": True,
    "function": {
        "name": "movie_library",
        "description": (
            "Your person's own films and shows on Movie Night. list: what is on the shelf. search: find a title "
            "by a word or two of it. play: put one on, which opens Movie Night beside this chat and starts it for "
            "the two of you to watch together; with `on` it plays on a speaker with a screen in the house "
            "instead, and nobody has to be at the computer. stop: take the film off. Use it when your person "
            "asks what you could watch, asks for a film or an episode, or agrees to one you suggest."),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "search", "play", "stop"]},
                "title": {"type": "string",
                          "description": ("search and play: words of the title, e.g. \"truman show\". "
                                          "An episode: the show and its number, \"some show S01E03\".")},
                "kind": {"type": "string", "enum": list(KINDS),
                         "description": "list and search: only this kind of video."},
                "on": {"type": "string",
                       "description": ("play only: the speaker with a screen to play it on, by its name or a word "
                                       "of it, e.g. \"bedroom speaker\". Leave out to play beside the chat.")},
            },
            "required": ["action"],
        },
    },
}]


# Where the film can be watched, said to her with every film she starts: she is the one who can open it
# for her person and move it (Krem, 2027-01-01). OPEN: no board has the film yet, so she is told to open
# Movie Night herself with app_view. Core opens it too when it can (open_mine); her own call is what
# makes it sure, on any core and whatever the page made of the first. (Told "nothing more is needed now",
# she never opened it, and on a night the page did not open it by itself no film of hers was seen.)
WHERE_ELSE = {
    'open': ('Now call your app_view tool with app "movie night": it opens Movie Night beside the chat for your '
             'person, and the film starts as it opens. It can also play on a speaker with a screen: play it again '
             'with `on`.'),
    'page': ('If your person says they cannot see it, your app_view tool opens it again (app "movie night"). It can '
             'also play on a speaker with a screen: play it again with `on`.'),
    'board': ('To watch it in their browser instead: action "stop", then play it again without `on`. Your app_view '
              'tool (app "movie night") opens its remote beside the chat.'),
}


def _chat():
    try:
        from core.chat.function_manager import tool_context
        return (tool_context.get() or {}).get('chat') or ''
    except Exception:
        return ''


def _watching(chat):
    """Where this chat's person is in what they last watched: {id, done} or None."""
    try:
        import gameroom_core as gc
        w = (gc.load_state(GAME, chat) or {}).get('watching')
        return w if isinstance(w, dict) else None
    except Exception:
        return None


def _room(chat):
    try:
        import gameroom_core as gc
        return gc.game_session(chat) == GAME
    except Exception:
        return False


def _beside(chat):
    """(why a film cannot be put on beside this chat or '', a marker for a core before open_mine).
    With no reason why not, Movie Night is asked to open beside the chat as her own open."""
    try:
        from core import activity, app_view
        from core.ui_markers import no_surface
    except ImportError:
        return 'this Sapphire is too old to open an app beside a chat', ''
    if app_view.private_turn():
        return 'a private chat has no App View', ''
    why = activity.refusal(chat) or no_surface()
    if why:
        return why, ''
    app = app_view.view_apps().get(PLUGIN)
    if not app:
        return 'Movie Night cannot open beside the chat on this Sapphire', ''
    if hasattr(app_view, 'open_mine'):
        app_view.open_mine()                            # core adds its own marker to this call's result
        return '', ''
    return '', app_view.marker(PLUGIN, app, follow=True)


def _words(text):
    return set(re.sub(r'[^a-z0-9]+', ' ', str(text or '').lower()).split())


def _board(said):
    """(the board she means, '') or (None, words for her): by its name, by all her words, or by the one
    board that shares a word with what she said."""
    import cast
    boards = [b['id'] for b in cast.boards()]
    if not boards:
        return None, ('No speaker with a screen is on right now, so it cannot be sent to one. '
                      'It can play beside the chat: play without `on`.')
    asked = _words(said)
    near = ([b for b in boards if b == str(said).strip().lower() or _words(b) == asked]
            or [b for b in boards if asked and asked <= _words(b)]
            or [b for b in boards if asked & _words(b)])
    if len(near) == 1:
        return near[0], ''
    return None, f'Which one? These can show a film now: {", ".join(boards)}. Say one of them with `on`.'


def _cast(chat, film, said, on):
    """The film on a board's glass, for this chat. No page is needed: the server plays it."""
    import cast
    import eyes
    import sources
    import watch
    device, why = _board(on)
    if not device:
        return why, False
    if watch._private(chat).get('private_chat'):
        return 'A private chat\'s film is not sent to a speaker: its picture and sound would cross the house unencrypted.', False
    room = _room(chat)
    if not room:
        try:
            from core import activity
            why = activity.refusal(chat)
        except ImportError:
            why = 'this Sapphire is too old to keep a film with a chat'
        if why:
            return f'"{said}" cannot be put on for this chat: {why}.', False
    real = sources.resolve(film['id'])
    if not real:
        return f'"{said}" is on the shelf, but its file cannot be opened right now.', False
    w = _watching(chat) or {}
    try:
        t = float(w.get('t') or 0) if w.get('id') == film['id'] and not w.get('done') else 0.0
    except (TypeError, ValueError):
        t = 0.0
    t = t if t > 5 else 0.0
    try:
        cast.start(chat, device, film['id'], real, t)
    except LookupError as e:
        return f'{device} cannot show a film: {e}', False
    except RuntimeError as e:
        return f'"{said}" could not be put on {device}: {e}', False
    marker = ''
    if not room:
        _why, marker = _beside(chat)                    # a chat page in front opens Movie Night as the film's remote
    watch.ask_page(chat, film['id'])                    # a page of this chat that is open becomes its remote (and stops playing it itself)
    words = (f'"{said}" is playing on {device}' + (f', from {eyes.clock(t)} where you two were' if t else '')
             + '. Its picture and sound are there. While it is on you can work it with movie_control '
             '(pause, play, seek, volume), and action "stop" here takes it off. ' + WHERE_ELSE['board'])
    return words + ('\n' + marker if marker else ''), True


def _stop():
    import cast
    import eyes
    import watch
    chat = _chat()
    if not chat:
        return 'No film is on.', False
    was = cast.status(chat)
    t = cast.stop(chat)
    if t is not None:
        if was and not _room(chat):
            _remember(chat, was, t)
        watch.close_film(chat)                          # its remote on a chat page closes too
        watch.off(chat)                                 # and with no page open, nobody else says the film is over
        return f'The film is off {(was or {}).get("device") or "the speaker"}, stopped at {eyes.clock(t)}.', True
    if watch.close_film(chat):
        return 'The film is put away: Movie Night is back on its shelf.', True
    return 'No film is on.', False


def _remember(chat, was, t):
    """Beside a plain chat nobody else keeps the place of a film that played with no page open."""
    try:
        import gameroom_core as gc
        _meta, engine = gc.get_game(GAME)
        where = engine._watching({'id': was['id'], 'title': was['film'], 't': t, 'dur': was.get('dur') or 0,
                                  'done': bool(was.get('ended'))})
        with gc.session_lock(GAME, chat):
            st = gc.load_state(GAME, chat) or engine.new_session()
            st['watching'] = where
            gc.save_state(GAME, st, chat)
    except Exception as e:
        logger.info(f"[MOVIE] where the film was on its board was not kept ({type(e).__name__}: {e})")


def _play(title, on=''):
    import shelf
    import watch
    chat = _chat()
    if not chat:
        return 'There is no chat to put a film on beside.', False
    film, said = shelf.pick(title, _watching(chat))
    if not film:
        return said, False
    if on:
        return _cast(chat, film, said, on)
    marker = ''
    if not _room(chat):
        why, marker = _beside(chat)
        if why:
            return (f'"{said}" is on the shelf, but it cannot be put on here: {why}. '
                    'Your person can start it from Movie Night.'), False
    if watch.open_film(chat, film['id']) == 'on':
        words = f'"{said}" is on now in Movie Night beside the chat. ' + WHERE_ELSE['page']
    else:
        words = f'"{said}" is ready to play. ' + WHERE_ELSE['open']
    return words + ('\n' + marker if marker else ''), True


def execute(function_name, arguments, config=None, *_more):
    if function_name != 'movie_library':
        return f'Unknown function: {function_name}', False
    args = arguments if isinstance(arguments, dict) else {}
    action = str(args.get('action') or '').strip().lower()
    title = str(args.get('title') or '').strip()
    kind = str(args.get('kind') or '').strip().lower()
    kind = kind if kind in KINDS else ''
    try:
        import shelf
        if action == 'list':
            return shelf.overview(kind), True
        if action in ('search', 'play') and not title:
            return 'Say which with `title`: a word or two of it.', False
        if action == 'search':
            return shelf.find(title, kind), True
        if action == 'play':
            return _play(title, str(args.get('on') or '').strip()[:80])
        if action == 'stop':
            return _stop()
        return f'There is no "{action}" here. It takes: list, search, play, stop.', False
    except Exception as e:
        logger.warning(f"[MOVIE] the shelf could not be read for her: {type(e).__name__}: {e}")
        return 'The shelf could not be read just now.', False
