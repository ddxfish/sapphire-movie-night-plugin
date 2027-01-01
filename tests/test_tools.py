"""Her tool for the player: hidden, named by the game's own manifest, and of
no use outside a Movie Night session."""
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

import watch

ROOT = Path(__file__).parent.parent


@pytest.fixture
def tool(monkeypatch):
    spec = importlib.util.spec_from_file_location('mn_movie_tools_under_test', ROOT / 'tools' / 'movie_tools.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sessions = {'couch': 'movie-night', 'cards': 'poker'}
    monkeypatch.setitem(sys.modules, 'gameroom_core', types.SimpleNamespace(game_session=lambda chat: sessions.get(chat)))
    here = {'chat': 'couch'}
    monkeypatch.setattr(mod, '_chat', lambda: here['chat'])
    mod.here = here
    return mod


def test_the_tool_is_hidden_and_is_the_one_the_game_names(tool):
    meta = json.loads((ROOT / 'games' / 'movie-night' / 'meta.json').read_text(encoding='utf-8'))
    manifest = json.loads((ROOT / 'plugin.json').read_text(encoding='utf-8'))
    names = [t['function']['name'] for t in tool.TOOLS]
    assert names == tool.AVAILABLE_FUNCTIONS == meta['tools']['names'] == ['movie_control']
    assert all(t['hidden'] is True and t['is_local'] is True for t in tool.TOOLS)
    assert manifest['capabilities']['tools'] == ['tools/movie_tools.py']
    assert set(tool.TOOLS[0]['function']['parameters']['properties']['action']['enum']) == set(watch.ACTIONS)


def test_it_works_the_film_of_its_own_session(tool, monkeypatch):
    asked = []
    monkeypatch.setattr(watch, 'control', lambda chat, action, to=None, level=None: (asked.append((chat, action, to, level)), ('Paused.', True))[1])
    assert tool.execute('movie_control', {'action': 'seek', 'to': '+30'}, None) == ('Paused.', True)
    assert asked == [('couch', 'seek', '+30', None)]


@pytest.mark.parametrize('chat', ['cards', 'main', ''])
def test_outside_a_movie_night_session_it_says_so(tool, monkeypatch, chat):
    monkeypatch.setattr(watch, 'control', lambda *a, **k: pytest.fail('the player was reached'))
    tool.here['chat'] = chat
    words, ok = tool.execute('movie_control', {'action': 'pause'}, None)
    assert not ok and 'only while a film is on in Movie Night' in words


def test_a_broken_player_is_an_answer_not_a_crash(tool, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('no')
    monkeypatch.setattr(watch, 'control', boom)
    assert tool.execute('movie_control', {'action': 'pause'}, None) == ('The player could not be worked just now.', False)
    assert tool.execute('other', {}, None)[1] is False
