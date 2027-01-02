"""The board's script, read as text: the few rules a film on a board's glass
rests on in the browser (the page is the remote, the server is the player)."""
from pathlib import Path

JS = (Path(__file__).parent.parent / 'app' / 'movie-night.js').read_text(encoding='utf-8')


def body(name):
    at = JS.index(f'function {name}(')
    return JS[at:JS.index('\n}\n', at)]


def test_a_film_on_a_board_is_not_reported_by_the_page():
    """Two players saying where one film is: the server's own player holds it, the page says nothing."""
    beat = body('sendBeat')
    assert beat.index('run.cast) return') < beat.index('run.beating')


def test_the_room_asks_what_is_on_a_board_before_it_shows_the_shelf():
    at = JS.index('async mount(el, ctx)')
    mount = JS[at:JS.index('unmount()', at)]
    assert mount.index('castState()') < mount.index('shelf(); sendBeat(null)')
    assert 'play(G.cast.id)' in mount


def test_the_page_does_not_play_a_film_that_is_on_a_board():
    assert JS.count("if (!run.cast) video.play()") == 1 and "if (!run.cast) v.play()" in JS


def test_what_she_asks_of_the_player_is_not_done_twice():
    assert 'run.cast) return' in body('doThese')


def test_the_shelf_button_takes_the_film_off_the_board_and_leaving_the_room_does_not():
    assert "if (run.cast) await castStop(run, false);" in JS
    assert 'castStop' not in body('teardown') and 'castStop' not in body('shut')


def test_the_place_saved_is_the_boards():
    assert 'run.cast ? run.cast.t : v.currentTime' in body('checkpoint')


def test_the_film_brings_its_own_way_onto_a_board():
    """The room's own cast grabs a canvas; a film is a <video>: the room is told not to offer it."""
    at = JS.index('export const game = {')
    assert 'ownCast: true' in JS[at:at + 200]


def test_a_poll_that_got_no_answer_is_not_the_film_leaving_the_board():
    """One failed look took the page out of remote mode while the board played on (scouts 2026-12-30)."""
    state = JS[JS.index('async function castState()'):JS.index('function castPaint(')]
    assert 'cast: null' not in state and state.count('return null') >= 2 and 'AbortController' in state
    poll = JS[JS.index('async function castPoll('):JS.index('// ── her hand on the player')]
    assert poll.index('|| !c) return') < poll.index('castLeft(')


def test_another_films_cast_is_not_this_pages():
    poll = JS[JS.index('async function castPoll('):JS.index('// ── her hand on the player')]
    assert 'c.cast.id !== run.id' in poll


def test_an_error_on_the_board_is_said_once():
    poll = JS[JS.index('async function castPoll('):JS.index('// ── her hand on the player')]
    assert 'c.cast.error !== run.castErr' in poll


def test_a_film_that_ended_on_the_board_is_not_played_again_here():
    left = body('castLeft')
    assert left.index('k?.ended') < left.index('v.currentTime') and 'done: true' in left


def test_a_media_key_does_not_play_a_film_that_is_on_a_board():
    assert "if (run.cast) { video.pause(); return; }" in JS


def test_a_film_put_away_while_the_board_was_asked_comes_off_the_board():
    start = JS[JS.index('async function castStart('):JS.index('// The film comes off the board.')]
    assert "'DELETE'" in start


# ── beside a plain chat (App View) ──────────────────────────────────────────

def test_beside_a_plain_chat_the_board_never_asks_the_room_for_a_session():
    """new-session writes a "sit down" pair into the chat: never into a plain chat."""
    assert "if ((!st || !st.round) && !ctx.beside) st = await ctx.api(`play/${GAME}/new-session`" in JS
    index = (Path(__file__).parent.parent / 'app' / 'index.js').read_text(encoding='utf-8')
    assert "API + 'state?session='" in index and 'new-session' not in index.replace('a "sit down"', '')
    assert "checkpoint: (args, leaving) => fetch(API + 'at'," in index
    assert "if (G.ctx.checkpoint) { try { G.ctx.checkpoint(args, leaving); }" in body('checkpoint')


def test_typed_lines_are_taken_only_in_the_chat_the_film_is_beside():
    take = JS[JS.index('const take = (e) => {'):JS.index('e.stopImmediatePropagation();')]
    assert "if (G.ctx.beside && (document.getElementById('chat-select')?.value || '') !== G.ctx.session()) return;" in take


def test_the_host_is_told_when_a_film_is_on():
    assert "G.ctx.film?.({ key: run.id, title: run.title });" in JS and "G?.ctx.film?.(null);" in body('teardown')


def test_a_row_of_a_scrolling_list_keeps_its_height():
    """A flex column squeezes a row whose overflow is hidden once the rows are taller than the list: with
    forty folders on a NAS each name was a sliver (2027-01-01)."""
    assert '.mn-pick-list > *, .mn-list > * { flex:none; }' in JS


def test_a_library_being_read_is_not_called_empty():
    shelf = body('shelf')
    assert shelf.index('reading().length) && !G.files.length') < shelf.index('No video files in those folders')
    assert 'id="mn-scan"' in shelf and "call('progress')" in body('scanWatch')


def test_the_first_shelf_holds_no_film_until_the_boards_are_asked():
    at = JS.index('async mount(el, ctx)')
    mount = JS[at:JS.index('unmount()', at)]
    assert mount.index('shelf(); scanWatch();') < mount.index('await refresh()') < mount.index('castState()') < mount.index("G.busy = '';")


def test_the_shelf_paints_a_capped_list():
    rows = body('rowsHtml')
    assert 'MAX_ROWS' in rows and 'moreHtml(' in rows and 'const MAX_ROWS = 300;' in JS


def test_a_film_she_asked_for_is_played_once_and_from_either_door():
    """Her movie_library tool: the bus word for an open board, a beat's reply for one that just opened."""
    do, asked, beat = body('doThese'), body('openAsked'), body('sendBeat')
    assert do.index("c?.action === 'open'") < do.index('const run = P;')            # taken on the shelf too, where no film is on
    assert 'chat === G.ctx.session()' in do[:do.index('const run = P;')]            # and only for the chat this board is beside
    assert 'n <= (G.opened || 0)' in asked and 'play(c.id)' in asked
    assert 'd.open' in beat and 'openAsked(d.open)' in beat


def test_a_typed_lines_frames_are_a_glance_not_a_pasted_picture():
    """As her own lines' frames are: hers for the turn. Pasted, each stayed in the chat and rode three more turns."""
    assert 'queue: true, glance: true });' in body('sendTalk')


def test_a_film_she_put_on_a_board_is_not_played_by_the_page_as_well():
    """Her tool's `on`: the board is asked what is on a glass before it plays anything, and a page that was
    playing the film itself lets go of it without taking it off the board she just put it on."""
    asked = body('openAsked')
    assert asked.index('await castState()') < asked.index('play(c.id)')
    assert asked.index('if (onBoard) run.cast = null;') < asked.index('teardown();')
    assert "c?.action === 'shelf'" in body('doThese') and 'teardown();' in body('shelfAsked')


def test_beside_a_chat_the_board_names_its_game_so_the_host_draws_its_cadence_strip():
    index = (Path(__file__).parent.parent / 'app' / 'index.js').read_text(encoding='utf-8')
    assert "game: 'movie-night'," in index[index.index('const room = beside(el, {'):]
    assert 'G.ctx.clock?.(d.clock)' in body('sendBeat')            # her clock as the server left it: the strip's "next in"
