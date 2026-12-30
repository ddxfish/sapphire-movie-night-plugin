# games/movie-night/engine.py — Movie Night, server half of the GAME.
# The film plays CLIENT-side in a <video> (app/movie-night.js, a free-mount
# board). This side is the least the Game Room asks of a game: a session to
# sit in, the settings behind the gear, and one silent verb that remembers
# where you are in which film so the shelf can offer to continue.
#
# She has no seat. Her part is watch.py: the board reports where the film is,
# and the server shows her the film and pokes the room's clock (the manifest
# declares event mode: she has no timer of the room's that could run with
# nothing playing). Where the films are is sources.py, not a setting here.

SETTINGS = [
    {"key": "gap_min", "label": "Her own lines: at least this far apart (seconds of film)", "type": "number",
     "min": 20, "max": 3600, "step": 10, "tab": "Her", "default": 120,
     "help": "She speaks on her own after a random stretch of film between this and the next number. "
             "Only film that actually played counts: paused, she waits."},
    {"key": "gap_max", "label": "...and at most this far apart", "type": "number",
     "min": 20, "max": 7200, "step": 10, "tab": "Her", "default": 420},
    {"key": "cells", "label": "Frames on the sheet she is shown", "type": "number",
     "min": 0, "max": 12, "step": 1, "tab": "Her", "default": 6,
     "help": "Each of her lines comes with ONE picture: this many frames of the film, spread over the "
             "stretch since her last line, each with its film time. 0 = no picture, the dialogue only."},
    {"key": "listen", "label": "A film with no subtitles", "type": "select", "tab": "Her", "default": "local",
     "options": [{"value": "local", "label": "she listens, with speech-to-text on this machine"},
                 {"value": "any", "label": "she listens, with whatever speech-to-text is set (may be a paid service)"},
                 {"value": "off", "label": "she goes by the picture alone"}],
     "help": "Her dialogue comes from, in this order: a subtitle file you gave for that film (CC on the stage), "
             "a text track inside the file, a subtitle file beside it. A film with none of those (or a Blu-ray's "
             "picture subtitles, which can't be read) is listened to: its sound goes through Sapphire's "
             "speech-to-text (Settings > STT), a stretch at a time, and what was heard is kept for next time."},
    {"key": "cache_gb", "label": "Room for copies (GB)", "type": "number",
     "min": 2, "max": 4000, "step": 1, "tab": "Copies", "default": 20,
     "help": "A film your browser can't play as it is gets a copy made that it can, kept for next time on the "
             "Sapphire machine (never in a backup). When the copies together pass this size, the one played "
             "longest ago is removed. A two-hour film is about 4 to 7 GB."},
    {"key": "duck", "label": "Film volume while she speaks (%)", "type": "range", "min": 0, "max": 100,
     "step": 5, "tab": "Her", "default": 30,
     "help": "The film's volume while her voice plays and while you hold the talk button, as a share of "
             "where you had it. 0 is silence, 100 is no ducking."},
]


# ── Engine contract ───────────────────────────────────────────────────────────

def new_session(player_name="Player", ai_name="Sapphire", cfg=None):
    return {
        "session": {"player_name": player_name, "ai_name": ai_name},
        "talk": [], "talk_seq": 0,
        "round": {"phase": "idle"},
        "watching": None,
    }


def can_start(state):
    return None


def start_round(state):
    state["round"] = {"phase": "idle"}


def whose_turn(state):
    return "player"


def apply_action(state, who, action, args):
    # The host strips the silent-verb '_' prefix before this is called.
    if action == "noop":
        return
    if action == "at":
        state["watching"] = _watching(args)
        return
    raise IllegalActionShim(f"unknown action '{action}'")


def _watching(args):
    """Where you are: {id, title, t, dur, done}; None when no film is named."""
    a = args if isinstance(args, dict) else {}
    vid = str(a.get("id") or "")[:2000]
    if not vid:
        return None
    try:
        t = max(0.0, float(a.get("t") or 0))
        dur = max(0.0, float(a.get("dur") or 0))
    except (TypeError, ValueError):
        raise IllegalActionShim("where you are must be a number of seconds")
    return {"id": vid, "title": str(a.get("title") or "")[:200], "t": t, "dur": dur,
            "done": bool(a.get("done"))}


class IllegalActionShim(Exception):
    """Swapped for gameroom_core.IllegalAction once the host is importable
    (the Dark Horse pattern): the host catches by its own class."""


def _wire():
    try:
        import gameroom_core
        global IllegalActionShim
        IllegalActionShim = gameroom_core.IllegalAction
    except Exception:
        pass


_wire()


def redact(state):
    """Nothing is hidden: the whole session is the player's."""
    return {k: v for k, v in state.items()}
