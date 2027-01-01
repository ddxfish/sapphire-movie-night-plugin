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
