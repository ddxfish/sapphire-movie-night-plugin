# routes/files.py — the board's doors. Login and the rate limit are the
# framework's (the two file doors are `media` routes: a seeking <video> is not
# metered like an API call).
#
#   GET    library          {sources: [{id, kind, label, path, state, why, files}], files: [...]}
#   GET    devices          the devices films can be added from (a NAS under Devices)   (browser only)
#   GET    browse?path=&device=   one folder for the picker: of the Sapphire machine, or of a device   (browser only)
#   POST   sources          add a folder {path, label} or a device's folder {device, path, label}   (browser only)
#   DELETE sources/{sid}    take a source off the shelf                           (browser only)
#   GET    film/{vid}       what the file is: codecs, length, its subtitle tracks, and what she reads
#   GET    video/{vid}      the film itself, with HTTP Range so seeking works: a FileResponse for a
#                           file here, the bytes passed on for a film on a device
#   GET    subs/{vid}       its subtitles as WebVTT for the <track> (beside it, or from inside it)
#   POST   prepare          make (or find) a copy this browser can play {id, copy_video} -> its state and playlist
#   GET    copy/{kind}/{vid}        how far that copy is
#   GET    hls/{kind}/{vid}/{name}  the copy itself: its playlist and its pieces (HLS)
#   POST   beat             where the film is {session, id, t, dur, paused, ended} -> her part (watch.py)
#   POST   look             the frame sheet of this moment {session}, for a spoken turn
import re
import sys
from pathlib import Path

_PLUGIN_ROOT = str(Path(__file__).absolute().parent.parent)   # .absolute(), never .resolve()
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

import copies  # noqa: E402
import eyes  # noqa: E402
import movie_files as films  # noqa: E402
import sources  # noqa: E402
import watch  # noqa: E402

GAME = 'movie-night'


def library(**_):
    files = sources.scan()
    count = {}
    for f in files:
        count[f['source']] = count.get(f['source'], 0) + 1
    srcs = []
    for s in sources.listed():
        state, why = sources.state_of(s)
        srcs.append({'id': s['id'], 'kind': s['kind'], 'label': s['label'], 'path': s.get('path', ''),
                     'device': s.get('device', ''), 'state': state, 'why': why, 'files': count.get(s['id'], 0),
                     'category': s['category']})
    return {'sources': srcs, 'files': files, 'categories': [{'id': k, 'label': v} for k, v in sources.CATEGORIES]}


def progress(**_):
    """A folder or a NAS being read for the shelf right now: how far each walk is."""
    return {'reading': sources.progress()}


def devices(**_):
    return sources.devices()


def browse(query=None, **_):
    query = query or {}
    try:
        return sources.browse(query.get('path') or '', str(query.get('device') or ''))
    except ValueError as e:
        return {'error': str(e)}, 400


def source_add(body=None, **_):
    body = body or {}
    try:
        if body.get('device'):
            src = sources.add_device(str(body['device']), body.get('path'), body.get('label'), body.get('category'))
        else:
            src = sources.add_folder(body.get('path'), body.get('label'), body.get('category'))
    except ValueError as e:
        return {'error': str(e)}, 400
    return {'status': 'ok', 'source': src}


def source_set(sid=None, body=None, **_):
    """What a source holds (its category on the shelf), changed by the person."""
    try:
        return {'status': 'ok', 'source': sources.set_category(str(sid or ''), (body or {}).get('category'))}
    except ValueError as e:
        return {'error': str(e)}, 400


def source_remove(sid=None, **_):
    """Off the shelf, and what was kept for its films with it: read subtitle
    tracks, files a person gave, what was heard, and their copies. The films
    themselves are never touched."""
    sid = str(sid or '')
    keys = sources.film_keys(sid)                       # as last listed: read before the source is gone
    if not sources.remove(sid):
        return {'error': 'No such source.'}, 404
    try:
        watch.forget_source(sid)
        names = eyes.forget_source(sid, keys)
        copies.forget_source(names, keys)
        for k in [k for k in _dirs if (sources.films.parse_id(k[1]) or ('',))[0] == sid]:
            _dirs.pop(k, None)
    except Exception as e:
        watch.logger.warning(f"[MOVIE] a source was removed, but not all that was kept for its films: {e}")
    return {'status': 'ok'}


def film(vid=None, query=None, **_):
    f = sources.resolve(vid)
    if not f:
        return {'error': sources.why_not(vid)}, 404
    try:
        info = eyes.probe(f['src'])
    except ImportError:
        return {'error': "Sapphire's film reader (the Python package av, PyAV) is not installed here: she cannot see films or make copies. It comes with speech-to-text (install/requirements-stt.txt), or: pip install av"}, 422
    except Exception as e:
        watch.logger.info(f"[MOVIE] {f['name']} could not be opened: {e}")     # the reason holds the file's full path: the log's, not the reply's
        return {'error': 'Sapphire could not open this file as a film.'}, 422
    session = str((query or {}).get('session') or '')[:200] if isinstance(query, dict) else ''
    _cues, subs = watch.said_of(session, f, info)
    given = eyes.given_kept(f['key']) if subs == 'given' else None
    # `subs` = what she follows the dialogue by ('given', 'inside', 'file', 'reading', 'unread', 'heard', 'pictures', 'none');
    # `tracks` = the file's own list; `deaf` = why her ears are no help with a film that has no words written
    return {'id': f['id'], 'title': f['title'], 'name': f['name'], 'subs': subs,
            'subs_name': (given or {}).get('name', ''),
            'deaf': watch.cannot_listen(session) if session and subs in ('none', 'pictures') else '',
            'duration': info['duration'], 'container': info['container'],
            'video': info['video'], 'audio': info['audio'], 'tracks': info['subs']}


CHUNK = 1 << 20
_RANGE = re.compile(r'bytes=(\d*)-(\d*)')


def _span(header, size):
    """(first byte, last byte, partial) a Range header asks for of `size`
    bytes; None when it asks for what is not there."""
    m = _RANGE.fullmatch(str(header or '').strip())
    if not m or not (m.group(1) or m.group(2)):
        return 0, size - 1, False
    if m.group(1):
        start = int(m.group(1))
        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        if m.group(2) and int(m.group(2)) < start:
            return 0, size - 1, False                                  # not a range at all (RFC 9110): the whole file
    else:
        start, end = max(0, size - int(m.group(2))), size - 1          # the last N bytes
    return (start, end, True) if start <= end and start < size else None


def _passed_on(request, f):
    """A film on a device, to the browser, the way a FileResponse sends a
    file here: the part the Range header asks for, read from the device as it
    is sent. Nothing of it is kept on this machine."""
    import asyncio
    from fastapi.responses import Response, StreamingResponse
    try:
        size = int(f['fs'].stat(f['rel'])['size'])      # asked now: the length promised is the file's own, and a NAS that is gone says so before any header
    except (OSError, ValueError) as e:
        return {'error': str(e) or 'The device did not answer.'}, 502
    span = _span(request.headers.get('range') if request is not None else '', size)
    if span is None or size <= 0:
        return Response(status_code=416, headers={'Content-Range': f'bytes */{size}'})
    start, end, partial = span

    def close(src):
        try:
            src.close()
        except Exception:
            pass

    async def body():
        # every touch of the device is on a worker thread, the close too: a browser that hangs up
        # mid-film (every seek does) ends this on the event loop, which must not wait on a NAS
        src = None
        try:
            src = await asyncio.to_thread(f['fs'].open, f['rel'])
            await asyncio.to_thread(src.seek, start)
            left = end - start + 1
            while left > 0:
                piece = await asyncio.to_thread(src.read, min(CHUNK, left))
                if not piece:
                    break
                left -= len(piece)
                yield piece
        except (OSError, ValueError) as e:
            watch.logger.info(f"[MOVIE] {f['name']} stopped coming from its device: {e}")
        finally:
            if src is not None:
                asyncio.get_running_loop().run_in_executor(None, close, src)

    headers = {'Accept-Ranges': 'bytes', 'Content-Length': str(end - start + 1), 'Cache-Control': 'private, no-cache'}
    if partial:
        headers['Content-Range'] = f'bytes {start}-{end}/{size}'
    return StreamingResponse(body(), status_code=206 if partial else 200, media_type=films.media_type(f['name']), headers=headers)


def video(vid=None, request=None, **_):
    from fastapi.responses import FileResponse
    f = sources.resolve(vid)
    if not f:
        return {'error': 'No such film.'}, 404
    if f['path'] is None:
        return _passed_on(request, f)
    return FileResponse(str(f['path']), media_type=films.media_type(f['path']),
                        headers={'Cache-Control': 'private, no-cache'})


def subs_give(vid=None, body=None, **_):
    """A subtitle file a person gives for this one film: {name, text}. SRT,
    WebVTT, ASS or SSA. It is kept for this very file (its name, size and
    date) and wins over what the film came with."""
    f = sources.resolve(vid)
    if not f:
        return {'error': 'No such film.'}, 404
    body = body if isinstance(body, dict) else {}
    text, name = body.get('text'), str(body.get('name') or 'subtitles')[:120]
    if not isinstance(text, str) or not text.strip():
        return {'error': 'That file is empty.'}, 422
    if len(text) > films.MAX_SUB_BYTES:
        return {'error': 'That file is too big to be subtitles (over 4 MB).'}, 413
    cues = films.parse_any(name, text)
    if not cues:
        return {'error': 'No timed lines were found in that file. SRT, WebVTT, ASS and SSA are read.'}, 422
    if not eyes.keep_given(f['key'], name, cues):
        return {'error': 'The file could not be kept on the Sapphire machine.'}, 500
    watch.forget_cues(f['key'])
    watch.logger.info(f"[MOVIE] {f['name']}: {len(cues)} subtitle lines given by a person")
    return {'ok': True, 'subs': 'given', 'subs_name': name, 'lines': len(cues)}


def subs_take(vid=None, query=None, **_):
    """The person takes their subtitle file back: the film's own are found
    again. `?session=`: the answer is what SHE follows it by on that session
    then (her ears, for a film with nothing written), as every beat says it."""
    f = sources.resolve(vid)
    if not f:
        return {'error': 'No such film.'}, 404
    if not eyes.drop_given(f['key']):
        return {'error': 'The file could not be removed on the Sapphire machine: it is still in use. Try again in a moment.'}, 500
    watch.forget_cues(f['key'])
    session = str((query or {}).get('session') or '')[:200] if isinstance(query, dict) else ''
    subs = watch.said_of(session, f)[1]
    return {'ok': True, 'subs': subs,
            'deaf': watch.cannot_listen(session) if session and subs in ('none', 'pictures') else ''}


def subs(vid=None, **_):
    from fastapi.responses import Response
    f = sources.resolve(vid)
    if not f:
        return {'error': 'No such film.'}, 404
    cues, state = watch.cues_of(f)
    if not cues:
        return {'error': 'No subtitles to show for this film.', 'subs': state}, 404
    return Response(films.to_vtt(cues), media_type='text/vtt; charset=utf-8',
                    headers={'Cache-Control': 'private, no-cache'})


_dirs = {}                  # (kind, film id) -> its copy's folder, as last asked: the pieces are served from it


def _copy_state(f, kind):
    if len(_dirs) > 200:
        _dirs.clear()
    _dirs[(kind, f['id'])] = copies.folder(f, kind)
    st = copies.status(f, kind)
    st['kind'] = kind
    st['playlist'] = f"hls/{kind}/{f['id']}/index.m3u8"
    st['playable'] = st['state'] == 'done' or st.get('ready_to', 0) >= copies.PLAYABLE_S
    return st


def prepare(body=None, **_):
    """A copy the person's browser can play, made on this machine while they
    watch its beginning. `copy_video`: their browser plays the picture as it
    is (H.264), only the sound is redone."""
    body = body or {}
    f = sources.resolve(body.get('id'))
    if not f:
        return {'error': 'No such film.'}, 404
    kind = 'c' if body.get('copy_video') else 't'
    try:
        import gameroom_core as gc
        cap = (gc.game_settings(GAME) or {}).get('cache_gb') or 20
    except Exception:
        cap = 20
    copies.want(f, kind, cap)
    return _copy_state(f, kind)


def copy_state(kind=None, vid=None, **_):
    f = sources.resolve(vid)
    if not f or kind not in copies.KINDS:
        return {'error': 'No such film.'}, 404
    return _copy_state(f, kind)


def hls(kind=None, vid=None, name=None, **_):
    from fastapi.responses import FileResponse
    # the folder the board was told of, when it was: a piece of a copy on this disk does not ask the film's
    # NAS anything (one slow answer from it, and the player counted a lost piece against a film that was fine)
    d = _dirs.get((kind, str(vid)))
    if d is not None:
        p = copies.file_in(d, name)
    else:
        f = sources.resolve(vid)
        p = copies.file(f, kind, name) if f else None
    if not p:
        return {'error': 'No such piece.'}, 404
    if p.suffix == '.m3u8':
        copies._touch(p.parent)                         # played now: the last to go when the cap is reached
        return FileResponse(str(p), media_type='application/vnd.apple.mpegurl', headers={'Cache-Control': 'no-store'})
    # checked with the server each time (cheap): a copy made again has new pieces under the same names
    return FileResponse(str(p), media_type='video/mp2t', headers={'Cache-Control': 'private, no-cache'})


def _session(body):
    """The chat a board names: a Movie Night session of the Game Room, or a plain chat the board is open
    beside (App View). None for any other: a private chat, a chat room, another game's session."""
    chat = str((body or {}).get('session') or '').strip()
    if not chat:
        return None
    try:
        import gameroom_core as gc
        if gc.game_session(chat) == GAME:
            return chat
        from core import activity
        return chat if not activity.refusal(chat) else None
    except Exception:
        return None


def _plain(body):
    """The PLAIN chat a board beside it names (never a Game Room session: the room keeps that state)."""
    chat = _session(body)
    try:
        import gameroom_core as gc
        return chat if chat and gc.game_session(chat) != GAME else None
    except Exception:
        return None


def state(query=None, **_):
    """Beside a plain chat: where you were in which film (Continue). The room's own state route and its
    new-session are a session's: new-session writes a "sit down" pair into the chat, which a plain chat
    must never get."""
    chat = _plain(query)
    if not chat:
        return {'error': 'not a chat a film can be open beside'}, 400
    import gameroom_core as gc
    st = gc.load_state(GAME, chat) or {}
    return {'round': {'phase': 'idle'}, 'watching': st.get('watching')}


def at(body=None, **_):
    """Beside a plain chat: remember where you are ({id, title, t, dur, began, done})."""
    chat = _plain(body)
    if not chat:
        return {'error': 'not a chat a film can be open beside'}, 400
    import gameroom_core as gc
    _meta, engine = gc.get_game(GAME)
    try:
        where = engine._watching((body or {}).get('args') or {})
    except Exception as e:
        return {'error': str(e)}, 400
    with gc.session_lock(GAME, chat):
        st = gc.load_state(GAME, chat) or engine.new_session()
        st['watching'] = where
        gc.save_state(GAME, st, chat)
    return {'ok': True}


def beat(body=None, **_):
    chat = _session(body)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    return watch.beat(chat, body)


def look(body=None, **_):
    chat = _session(body)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    still = (body or {}).get('still')
    if still is None:
        import cast
        still = cast.still(chat)                        # the film is on a board: the server knows where it stands
    return {'frames': watch.look(chat, still=still)}


# ── the film on a board's glass (cast.py, first stage) ──

def cast_get(query=None, **_):
    """The boards a film can be shown on, and what this session's board is doing."""
    import cast
    chat = _session(query)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    return {'boards': cast.boards(), 'cast': cast.status(chat)}


def cast_start(body=None, **_):
    import cast
    body = body or {}
    chat = _session(body)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    if watch._private(chat).get('private_chat'):
        # as a Game Room table on a glass: the picture and the sound cross the house's WiFi unencrypted
        return {'error': 'A private session is not shown on a board.'}, 403
    vid = str(body.get('id') or '')
    film = sources.resolve(vid)
    if not film:
        return {'error': 'No such film.'}, 404
    try:
        t = max(0.0, float(body.get('t') or 0))
        if t != t or t == float('inf'):
            raise ValueError(t)
    except (TypeError, ValueError):
        return {'error': 'where the film starts must be a number of seconds'}, 400
    try:
        cast.start(chat, body.get('device'), vid, film, t)
    except LookupError as e:
        return {'error': f'That board cannot show a film: {e}'}, 400
    except RuntimeError as e:
        return {'error': str(e)}, 409
    return {'ok': True, 'cast': cast.status(chat)}


def cast_stop(body=None, query=None, **_):
    import cast
    chat = _session(body) or _session(query)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    t = cast.stop(chat)
    return {'ok': True, 'stopped': t is not None, 't': t}       # where the film was: a browser goes on from there


def cast_do(body=None, **_):
    """The room's page as the remote of a film on a board: play, pause, seek, volume (watch.control)."""
    body = body or {}
    chat = _session(body)
    if not chat:
        return {'error': 'not a Movie Night session'}, 400
    import cast
    if cast.status(chat) is None:
        return {'error': 'No film of this session is on a board.'}, 409
    said, ok = watch.control(chat, body.get('action'), to=body.get('to'), level=body.get('level'), by='person')
    return {'ok': bool(ok), 'said': said, 'cast': cast.status(chat)}
