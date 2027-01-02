"""Her tool for the shelf: list, search, and a film put on beside her chat."""
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

import sources
import watch

ROOT = Path(__file__).parent.parent
CHAT = 'main'


@pytest.fixture
def tool(monkeypatch, tmp_path, store):
    spec = importlib.util.spec_from_file_location('mn_library_tools_under_test', ROOT / 'tools' / 'library_tools.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / 'Movies').mkdir()
    for name in ('The.Truman.Show.1998.mkv', 'Truman.Capote.2005.mkv'):
        (tmp_path / 'Movies' / name).write_bytes(b'x')
    sources.add_folder(str(tmp_path / 'Movies'))
    mod.here = {'chat': CHAT, 'why': '', 'room': False}
    mod.opened = []
    monkeypatch.setattr(mod, '_chat', lambda: mod.here['chat'])
    monkeypatch.setattr(mod, '_room', lambda chat: mod.here['room'])
    monkeypatch.setattr(mod, '_beside', lambda chat: (mod.here['why'], '' if mod.here['why'] else '<<APPVIEW>>'))
    monkeypatch.setattr(mod, '_watching', lambda chat: None)
    monkeypatch.setattr(watch, 'open_film', lambda chat, vid, **k: mod.opened.append((chat, vid)) or 'asked')
    return mod


def test_the_tool_is_one_with_an_action_and_the_manifest_names_its_file(tool):
    manifest = json.loads((ROOT / 'plugin.json').read_text(encoding='utf-8'))
    assert manifest['capabilities']['tools'] == ['tools/movie_tools.py', 'tools/library_tools.py']
    (t,) = tool.TOOLS
    assert [t['function']['name']] == tool.AVAILABLE_FUNCTIONS == ['movie_library']
    assert t['is_local'] is True and t['class'] == 'files' and not t.get('hidden')
    props = t['function']['parameters']['properties']
    assert props['action']['enum'] == ['list', 'search', 'play', 'stop'] and 'on' in props
    assert tuple(props['kind']['enum']) == tuple(k for k, _label in sources.CATEGORIES)


def test_list_and_search_say_the_shelf(tool):
    said, ok = tool.execute('movie_library', {'action': 'list'})
    assert ok and 'Movies 2' in said and '- The Truman Show (1998)' in said
    said, ok = tool.execute('movie_library', {'action': 'search', 'title': 'capote'})
    assert ok and '- Truman Capote (2005)' in said and 'Truman Show' not in said
    assert tool.opened == []                                   # looking starts nothing


def test_play_hands_the_film_to_the_chats_board_and_opens_movie_night_beside_it(tool):
    said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show'})
    assert ok and said.startswith('Putting "The Truman Show (1998)" on') and said.endswith('\n<<APPVIEW>>')
    # she is told how it is opened again and where else it can play, as something for later, not to do now
    assert 'Nothing more is needed now.' in said and 'your app_view tool opens it again (app "movie night")' in said
    assert 'on a speaker with a screen: play it again with `on`' in said
    ((chat, vid),) = tool.opened
    assert chat == CHAT and sources.resolve(vid)['name'] == 'The.Truman.Show.1998.mkv'


def test_a_film_already_on_is_said_so(tool, monkeypatch):
    monkeypatch.setattr(watch, 'open_film', lambda chat, vid, **k: 'on')
    said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show'})
    assert ok and said.startswith('"The Truman Show (1998)" is on now in Movie Night beside the chat.')
    assert 'app_view' in said and '`on`' in said


def test_a_title_that_means_two_starts_nothing(tool):
    said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman'})
    assert not ok and 'could be several' in said and tool.opened == []


def test_a_chat_no_film_can_be_beside_says_why_and_starts_nothing(tool):
    tool.here['why'] = 'a private chat has no App View'
    said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show'})
    assert not ok and 'a private chat has no App View' in said and tool.opened == []
    assert tool.execute('movie_library', {'action': 'list'})[1] is True            # the shelf is still hers to read


def test_in_the_game_rooms_own_session_no_app_is_opened(tool):
    tool.here.update(room=True, why='a game\'s own chat keeps no activity')
    said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show'})
    assert ok and 'APPVIEW' not in said and len(tool.opened) == 1


def test_what_is_missing_or_unknown_is_an_answer(tool, monkeypatch):
    assert tool.execute('movie_library', {'action': 'play'}) == ('Say which with `title`: a word or two of it.', False)
    assert tool.execute('movie_library', {'action': 'burn'})[1] is False
    assert tool.execute('movie_library', None)[1] is False
    assert tool.execute('other', {})[1] is False
    import shelf
    monkeypatch.setattr(shelf, 'overview', lambda kind='': 1 / 0)
    assert tool.execute('movie_library', {'action': 'list'}) == ('The shelf could not be read just now.', False)


def test_beside_a_plain_chat_core_is_told_the_film_is_on_this_plugins_own_app(tool, monkeypatch):
    """core/app_view.open_mine: core itself writes the marker, as her own open of this plugin's own app."""
    spec = importlib.util.spec_from_file_location('mn_library_tools_mine', ROOT / 'tools' / 'library_tools.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from core import activity, app_view, ui_markers
    if not hasattr(app_view, 'open_mine'):
        pytest.skip('a core before open_mine')
    monkeypatch.setattr(app_view, 'private_turn', lambda: False)
    monkeypatch.setattr(activity, 'refusal', lambda chat: '')
    monkeypatch.setattr(ui_markers, 'no_surface', lambda: '')
    monkeypatch.setattr(app_view, 'view_apps', lambda: {mod.PLUGIN: {'label': 'Movie Night', 'icon': '🎬', 'strip': False, 'follows': False}})
    with app_view.watching() as call:
        assert mod._beside(CHAT) == ('', '') and call.mine is True
    out = app_view.follow('Putting it on.', [mod.PLUGIN], mine=mod.PLUGIN)
    assert app_view.cards_for('movie_library', out, owner=mod.PLUGIN) == [
        {'app': mod.PLUGIN, 'label': 'Movie Night', 'icon': '🎬', 'by': mod.PLUGIN}]
    with app_view.watching() as call:
        monkeypatch.setattr(app_view, 'private_turn', lambda: True)
        assert mod._beside(CHAT)[0] == 'a private chat has no App View' and call.mine is False


def test_on_a_core_before_open_mine_the_marker_is_this_plugins_own_and_follows(tool, monkeypatch):
    """That core opens an app for a plugin's tool only when the marker names that plugin's own app and is
    a follow-marker (core/app_view.cards_for): never in another app's place."""
    spec = importlib.util.spec_from_file_location('mn_library_tools_beside', ROOT / 'tools' / 'library_tools.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from core import activity, app_view, ui_markers
    monkeypatch.setattr(app_view, 'private_turn', lambda: False)
    monkeypatch.setattr(activity, 'refusal', lambda chat: '')
    monkeypatch.setattr(ui_markers, 'no_surface', lambda: '')
    monkeypatch.setattr(app_view, 'view_apps', lambda: {mod.PLUGIN: {'label': 'Movie Night', 'icon': '🎬', 'strip': False, 'follows': False}})
    monkeypatch.delattr(app_view, 'open_mine', raising=False)
    why, marker = mod._beside(CHAT)
    assert why == ''
    assert app_view.cards_for('movie_library', 'words\n' + marker, owner=mod.PLUGIN) == [
        {'app': mod.PLUGIN, 'label': 'Movie Night', 'icon': '🎬', 'follow': True}]
    assert app_view.cards_for('movie_library', 'words\n' + marker, owner='another-plugin') == []
    monkeypatch.setattr(app_view, 'private_turn', lambda: True)
    assert mod._beside(CHAT) == ('a private chat has no App View', '')


class TestOnABoard:
    """play with `on`: the film goes to a speaker's glass (the server is the player: no page is needed)."""

    @pytest.fixture
    def house(self, tool, monkeypatch):
        import cast
        h = types.SimpleNamespace(boards=['ai-speaker-mic'], started=[], stopped=[], asked=[], closed=[], on=None,
                                  private=False, refuse=None)

        def start(chat, device, vid, film, t=0.0):
            if h.refuse:
                raise h.refuse
            h.started.append((chat, device, film['name'], t))
            h.on = {'device': device, 'id': vid, 'film': film['title'], 't': t, 'dur': 6000.0, 'ended': False}

        def stop(chat):
            was, h.on = h.on, None
            h.stopped.append(chat)
            return 754.0 if was else None
        monkeypatch.setattr(cast, 'boards', lambda: [{'id': b, 'w': 320, 'h': 240, 'fps': 12} for b in h.boards])
        monkeypatch.setattr(cast, 'start', start)
        monkeypatch.setattr(cast, 'stop', stop)
        monkeypatch.setattr(cast, 'status', lambda chat: h.on)
        monkeypatch.setattr(watch, '_private', lambda chat: {'private_chat': h.private})
        monkeypatch.setattr(watch, 'ask_page', lambda chat, vid: h.asked.append((chat, vid)))
        monkeypatch.setattr(watch, 'close_film', lambda chat: h.closed.append(chat) or False)
        monkeypatch.setattr(watch, 'off', lambda chat: h.closed.append('off:' + chat))
        monkeypatch.setattr(tool, '_remember', lambda chat, was, t: h.__setattr__('kept', (chat, was['id'], t)))
        from core import activity
        monkeypatch.setattr(activity, 'refusal', lambda chat: '')
        return h

    def test_she_sends_a_film_to_the_speaker_in_her_own_words(self, tool, house):
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'the AI speaker mic'})
        assert ok and said.startswith('"The Truman Show (1998)" is playing on ai-speaker-mic.') and 'action "stop"' in said
        assert 'To watch it in their browser instead' in said and 'app_view' in said
        assert house.started == [(CHAT, 'ai-speaker-mic', 'The.Truman.Show.1998.mkv', 0.0)]
        assert tool.opened == []                               # not started on the page as well
        assert len(house.asked) == 1                           # a page of this chat that is open becomes its remote
        assert said.endswith('<<APPVIEW>>')                    # and one in front opens as it

    def test_it_needs_no_chat_page(self, tool, house):
        tool.here['why'] = 'there is no chat page'             # she was spoken to from the speaker itself
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})
        assert ok and len(house.started) == 1 and 'APPVIEW' not in said

    def test_it_goes_on_where_they_were_in_it(self, tool, house, monkeypatch):
        vid = sources.scan()[0]['id']
        name = sources.resolve(vid)['title']
        monkeypatch.setattr(tool, '_watching', lambda chat: {'id': vid, 't': 754.0, 'done': False})
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': name, 'on': 'speaker'})
        assert ok and house.started[0][3] == 754.0 and 'from 12:34 where you two were' in said

    def test_a_board_she_did_not_name_well_is_offered_back(self, tool, house):
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'the bedroom tv'})
        assert not ok and 'ai-speaker-mic' in said and house.started == []
        house.boards = ['kitchen-speaker', 'bedroom-speaker']
        assert tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})[1] is False      # two fit
        assert tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'bedroom speaker'})[1] is True
        assert house.started[0][1] == 'bedroom-speaker'
        house.boards = []
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})
        assert not ok and 'No speaker with a screen is on' in said

    def test_a_private_chat_or_a_busy_board_says_why(self, tool, house):
        house.private = True
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})
        assert not ok and 'private' in said and house.started == []
        house.private, house.refuse = False, RuntimeError('that board is showing a film for another session')
        said, ok = tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})
        assert not ok and 'another session' in said and house.asked == []
        house.refuse = LookupError('it takes no picture')
        assert 'cannot show a film' in tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})[0]

    def test_stop_takes_it_off_the_board_and_keeps_the_place(self, tool, house):
        tool.execute('movie_library', {'action': 'play', 'title': 'truman show', 'on': 'speaker'})
        said, ok = tool.execute('movie_library', {'action': 'stop'})
        assert ok and said == 'The film is off ai-speaker-mic, stopped at 12:34.'
        assert house.kept[0] == CHAT and house.kept[2] == 754.0 and house.closed == [CHAT, 'off:' + CHAT]

    def test_stop_with_a_film_on_the_page_sends_it_to_the_shelf_and_with_none_says_so(self, tool, house, monkeypatch):
        assert tool.execute('movie_library', {'action': 'stop'}) == ('No film is on.', False)
        monkeypatch.setattr(watch, 'close_film', lambda chat: True)
        assert tool.execute('movie_library', {'action': 'stop'}) == ('The film is put away: Movie Night is back on its shelf.', True)
