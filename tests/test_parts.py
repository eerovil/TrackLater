"""Who may use whom, the AI call, the settings, and that the descriptions have their tests."""
import ast
import json
import re
import stat
from pathlib import Path

import pytest
from conftest import FRIDAY, PROJECT, SETTINGS, at

from tracklater import ai, config
from tracklater.store import Trace
from tracklater.times import Clock

ROOT = Path(__file__).parent.parent
MAY_USE = {
    'config': set(), 'times': set(), 'store': set(),
    'sources.chats': {'config', 'store'}, 'sources.git': {'config', 'store'},
    'sources.mac': {'config', 'store', 'times'},
    'kimai': {'config', 'store', 'times'}, 'checks': {'config', 'store', 'times'},
    'ai': {'config', 'store', 'times'}, 'edits': {'config', 'store', 'times'},
    'sending': {'checks', 'config', 'kimai', 'store', 'times'},
    'jobs': {'ai', 'checks', 'config', 'kimai', 'sending', 'sources', 'store', 'times'},
    'web': {'checks', 'config', 'edits', 'jobs', 'kimai', 'sending', 'store', 'times'},
}


def test_the_parts_only_use_the_parts_below_them():
    found = {}
    for path in (ROOT / 'tracklater').rglob('*.py'):
        name = '.'.join(path.relative_to(ROOT / 'tracklater').with_suffix('').parts)
        if name.endswith('__init__'):
            continue
        used = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level:
                used |= {node.module} if node.module else {a.name for a in node.names}
        found[name] = used
    assert found == MAY_USE


def test_every_description_names_tests_that_exist():
    named = 0
    for path in (ROOT / 'docs/features').glob('*.feature'):
        lines = path.read_text().splitlines()
        for number, line in enumerate(lines):
            if line.strip().startswith('Scenario:'):
                notes = '\n'.join(lines[max(0, number - 3):number])
                assert '# Old: ' in notes and '# Test: ' in notes, (path.name, line)
                for file, test in re.findall(r'(test_\w+)\.py::(\w+)', notes):
                    assert f'def {test}(' in (ROOT / f'tests/{file}.py').read_text(), test
                    named += 1
    assert named


def test_todays_settings_file_still_works():
    settings = config.parse({
        'ENABLED_MODULES': ['kimai'], 'TOGGL': {'global': {'API_KEY': 'x'}}, **SETTINGS,
        'GIT': {'global': {'EMAILS': ['Me@Example.com']}, 'acme': {'REPOS': ['/r/shop']},
                'umbra': {'REPOS': ['/r/site']}},
        'CLAUDE': {'acme': {'DIRS': ['/r/shop/deep', '/r']}}})
    assert [p.id for p in settings.projects] == [PROJECT, 'acme:Care', 'umbra:Site']
    assert settings.projects[0].activity == 7 and settings.kimai_url == 'https://kimai.test'
    assert settings.emails == {'me@example.com'}
    assert settings.chat_groups == (('/r/shop/deep', 'acme'), ('/r/site', 'umbra'),
                                    ('/r', 'acme'))


@pytest.fixture
def codex(tmp_path):
    """A stand-in for the codex program that keeps what it was given."""
    program = tmp_path / 'codex'

    def make(body):
        program.write_text('#!/usr/bin/env python3\nimport sys, json, pathlib\n'
                           'args = sys.argv\n'
                           'out = pathlib.Path(args[args.index("--output-last-message") + 1])\n'
                           + body)
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        return config.parse({**SETTINGS, 'CODEX': {'global': {
            'BIN': str(program), 'TIMEOUT': 5}}})
    return make


def test_codex_runs_alone_and_gives_its_last_message(codex):
    settings = codex('out.write_text(json.dumps([args[1:], sys.stdin.read()]))')
    args, given = json.loads(ai.ask(settings, 'the day'))
    assert given == 'the day' and args[0] == 'exec'
    assert {'--ephemeral', '--ignore-user-config', '--ignore-rules'} <= set(args)
    assert args[args.index('--sandbox') + 1] == 'read-only'


def test_a_codex_that_fails_or_is_missing_is_told(codex):
    with pytest.raises(ai.AiError, match='Codex failed: no luck'):
        ai.ask(codex('sys.exit("no luck")'), '')
    with pytest.raises(ai.AiError, match='not installed'):
        ai.ask(config.parse({'CODEX': {'global': {'BIN': '/nowhere/codex'}}}), '')


def test_the_answer_is_put_on_half_hours_without_overlaps():
    def entry(start, end, title):
        return {'start': start, 'end': end, 'project': PROJECT, 'title': title,
                'project_options': ['nobody:Unknown', 'acme:Care'], 'title_options': ['Other']}
    clock = Clock('Europe/Helsinki')
    drafts = ai.entries(config.parse(SETTINGS), clock, FRIDAY, json.dumps({'entries': [
        entry('22:10', '00:00', 'Late'), entry('08:10', '09:20', 'A'),
        entry('09:00', '11:00', 'B')]}))
    assert [(clock.shown(FRIDAY, d.start), clock.shown(FRIDAY, d.end), d.title)
            for d in drafts] == [('08:00', '09:30', 'A'), ('09:30', '11:00', 'B'),
                                 ('22:00', '24:00', 'Late')]
    assert drafts[0].options == {'projects': [PROJECT, 'acme:Care'], 'titles': ['A', 'Other']}


def signal(*traces):
    return ai.signal(Clock('Europe/Helsinki'), FRIDAY, [
        Trace(source, clock, at(FRIDAY, clock), at(FRIDAY, clock) + 300, group, text)
        for source, clock, group, text in traces]).splitlines()[0]


def test_commits_make_sessions_only_on_a_day_without_chats():
    night = ('git', '03:00', 'acme', 'shop [main] - By an agent')
    assert signal(night, ('chats', '09:00', 'acme', 'x'), ('chats', '09:20', 'umbra', 'x')) == (
        'WORK SESSIONS (typed chat messages and computer use): 09:00-09:22')
    assert signal(night).endswith('no chat messages this day): 02:55-03:05')
    assert ai.signal(Clock('Europe/Helsinki'), FRIDAY, []) == ''


def test_the_prompt_has_both_guidebooks(tmp_path):
    own = tmp_path / 'own.md'
    own.write_text('Call the shop a shop.')
    settings = config.parse({**SETTINGS, 'CODEX': {'global': {'GUIDEBOOK': str(own)}}})
    text = ai.prompt(settings, FRIDAY, 'the day', ['Old title'])
    assert 'Call the shop a shop.' in text and '- Old title' in text and f'- {PROJECT}' in text
    assert (ROOT / 'tracklater/guidebook.md').read_text()[:200] in text
