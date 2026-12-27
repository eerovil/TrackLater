"""Reading the chats, git and the Mac."""
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone

import pytest
import requests
from conftest import FRIDAY, SETTINGS, at, reply

from tracklater import config
from tracklater.sources import chats, git, mac

START, END = at(FRIDAY, '00:00'), at(FRIDAY, '24:00')
CHAT = '11111111-2222-3333-4444-555555555555'


def stamp(clock):
    return datetime.fromtimestamp(at(FRIDAY, clock), timezone.utc).isoformat().replace(
        '+00:00', 'Z')


class Chats:
    def __init__(self, tmp_path):
        self.root = tmp_path
        self.shop = tmp_path / 'shop'
        self.config = config.parse({
            **SETTINGS, 'GIT': {'acme': {'REPOS': [str(self.shop)]}},
            'CLAUDE': {'global': {'DIR': str(tmp_path / 'claude*'),
                                  'CODEX_DIR': str(tmp_path / 'codex'),
                                  'NOT_WORK': [str(tmp_path / 'home')],
                                  'AGENTDECK_DB': str(tmp_path / 'deck.db')}}})

    def write(self, lines, account='claude', name=CHAT):
        path = self.root / account / 'p' / f'{name}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(''.join(json.dumps(line, separators=(',', ':')) + '\n'
                                for line in lines))
        return path

    def user(self, clock, content, folder='shop', **more):
        return {'type': 'user', 'cwd': str(self.root / folder), 'timestamp': stamp(clock),
                'message': {'content': content}, **more}

    def codex(self, *lines, source='cli', folder='shop'):
        path = self.root / 'codex/2026/03/06' / f'rollout-{CHAT}.jsonl'
        path.parent.mkdir(parents=True)
        rows = [{'type': 'session_meta', 'payload': {
            'cwd': str(self.root / folder), 'source': source}}]
        rows += [{'type': 'response_item', 'timestamp': stamp(clock), 'payload': {
            'role': 'user', 'content': [{'type': 'input_text', 'text': text}]}}
            for clock, text in lines]
        path.write_text(''.join(json.dumps(row, separators=(',', ':')) + '\n' for row in rows))

    def deck(self, *clocks):
        db = sqlite3.connect(self.root / 'deck.db')
        db.executescript('CREATE TABLE chat_person_sends (chat_id TEXT, at TEXT);'
                         'CREATE TABLE chat_legs (chat_id TEXT, session_key TEXT);')
        db.execute('INSERT INTO chat_legs VALUES (?,?)', ('c1', f'claude_code:{CHAT}'))
        db.executemany('INSERT INTO chat_person_sends VALUES (?,?)',
                       [('c1', stamp(clock)) for clock in clocks])
        db.commit()
        db.close()

    def read(self):
        traces, problems = chats.read(self.config, START, END)
        assert problems == []
        return sorted((datetime.fromtimestamp(t.start, chats_zone()).strftime('%H:%M'),
                       t.group, t.text) for t in traces)


def chats_zone():
    from conftest import ZONE
    return ZONE


@pytest.fixture
def talk(tmp_path):
    return Chats(tmp_path)


def answer(text):
    return [{'type': 'tool_result', 'content': text}]


def test_typed_messages_with_their_client(talk):
    talk.write([talk.user('08:00', 'Fix the cart'),
                talk.user('08:10', [{'type': 'text', 'text': '<system-reminder>x'},
                                    {'type': 'text', 'text': 'and the menu'}]),
                talk.user('08:20', [{'type': 'image'}]),
                {'type': 'assistant', 'timestamp': stamp('08:30')}])
    talk.write([talk.user('09:00', 'Elsewhere', folder='unknown')], 'claude2', 'b')
    assert talk.read() == [
        ('08:00', 'acme', 'shop: Fix the cart'), ('08:10', 'acme', 'shop: and the menu'),
        ('08:20', 'acme', 'shop: (image)'), ('09:00', None, 'unknown: Elsewhere')]


def test_a15_what_programs_write_is_not_a_message(talk):
    talk.write([
        talk.user('08:00', 'Your queued job finished'),
        talk.user('08:01', 'Context: Work for a/b#1. This chat is'),
        talk.user('08:02', 'injected', isMeta=True),
        talk.user('08:03', 'a helper', isSidechain=True),
        talk.user('08:04', answer('tool output')),
        talk.user('08:05', 'Automatic stand-in reply: go on'),
        talk.user('08:06', answer('Your questions have been answered: "Go?"="Yes" '
                                  '(Answered for the owner by the deck)')),
        talk.user('08:07', '(From the deck: note `x`.) Ship it'),
        talk.user('08:08', answer('Your questions have been answered: "Which one?"="Blue"')),
    ])
    assert talk.read() == [('08:07', 'acme', 'shop: Ship it'),
                           ('08:08', 'acme', 'shop: Answer: Blue (to: Which one?)')]


def test_a_message_sent_while_the_agent_worked_counts(talk):
    talk.write([talk.user('08:00', 'Start'), {
        'type': 'attachment', 'timestamp': stamp('08:05'),
        'attachment': {'type': 'queued_command', 'commandMode': 'prompt', 'prompt': 'Wait'}}])
    assert [row[2] for row in talk.read()] == ['shop: Start', 'shop: Wait']


def test_a_branched_chat_counts_once(talk):
    line = talk.user('08:00', 'Fix the cart')
    talk.write([line], name='a')
    talk.write([line, talk.user('08:10', 'More')], name='b')
    assert len(talk.read()) == 2


def test_codex_messages_count_but_not_its_helpers(talk):
    talk.codex(('08:00', 'Fix the cart'), ('08:01', '# AGENTS.md instructions for x'))
    assert talk.read() == [('08:00', 'acme', 'shop: Fix the cart')]


def test_codex_helpers(talk):
    talk.codex(('08:00', 'Look into this'), source={'subagent': 'review'})
    assert talk.read() == []


def test_folders_that_are_not_work_are_left_out(talk):
    talk.write([talk.user('08:00', 'Own things', folder='home/garden')])
    assert talk.read() == []


def test_agentdecks_log_decides_where_it_reaches(talk):
    talk.write([talk.user('07:00', 'Before the log'), talk.user('08:00', 'Typed'),
                talk.user('08:30', 'An unknown automatic text'),
                talk.user('09:00', answer('The user answered: Blue'))])
    talk.deck('08:00', '10:00')
    assert talk.read() == [
        ('07:00', 'acme', 'shop: Before the log'), ('08:00', 'acme', 'shop: Typed'),
        ('09:00', 'acme', 'shop: Answer: Blue'), ('10:00', 'acme', 'shop: (message)')]


def test_messages_typed_in_a_side_chat_count(talk):
    brief = '(From the deck: you are the side chat of chat x, a copy. Read `x`.)\n\n'
    talk.write([talk.user('08:00', 'Sent by an agent to the main chat'),
                talk.user('08:10', f'It said "{brief}"'),
                talk.user('08:20', brief + 'How is it going?'),
                talk.user('08:30', 'Your queued job finished'), talk.user('08:40', 'Thanks')])
    talk.deck()
    db = sqlite3.connect(talk.root / 'deck.db')     # the log covers the day, in another chat
    db.execute('INSERT INTO chat_person_sends VALUES (?,?)', ('main', stamp('07:00')))
    db.commit()
    db.close()
    assert talk.read() == [
        ('07:00', None, 'chat: (message)'), ('08:20', 'acme', 'shop: How is it going?'),
        ('08:40', 'acme', 'shop: Thanks')]


def test_unreadable_chats_are_a_problem_not_an_empty_day(talk):
    assert chats.read(talk.config, START, END) == ([], ['No chat transcripts were found'])
    path = talk.write([talk.user('08:00', 'Fix the cart')])
    (talk.root / 'deck.db').write_text('not a database, and long enough to be read as one')
    _, problems = chats.read(talk.config, START, END)
    assert len(problems) == 1 and 'log could not be read' in problems[0]
    (talk.root / 'deck.db').unlink()
    path.chmod(0)
    if os.getuid():
        assert chats.read(talk.config, START, END)[1] == [
            'A chat could not be read (PermissionError)']


def test_many_files_are_shared_between_processes(talk, monkeypatch):
    monkeypatch.setattr(chats, 'MANY_FILES', 2)
    for number in range(3):
        talk.write([talk.user(f'08:0{number}', f'Message {number}')], name=f'n{number}')
    assert [row[2] for row in talk.read()] == [f'shop: Message {n}' for n in range(3)]


def test_long_texts_are_cut(talk):
    talk.write([talk.user('08:00', 'x' * 5000)])
    assert len(talk.read()[0][2]) == len('shop: ') + chats.TEXT_CHARS


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / 'shop'
    path.mkdir()
    env = {**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null'}

    def run(*args, clock='09:00', email='me@example.com'):
        when = f'@{at(FRIDAY, clock)} +0000'
        subprocess.run(['git', '-C', str(path), '-c', 'user.name=Me', '-c',
                        f'user.email={email}', *args], check=True, capture_output=True,
                       env={**env, 'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when})

    def commit(name, subject, **more):
        (path / name).write_text(subject)
        run('add', name)
        run('commit', '-m', subject, **more)

    run('init', '-b', 'main')
    commit('a.txt', 'First')
    run.commit = commit
    run.path = str(path)
    return run


def read_git(*paths, emails=('Me@example.com',), fetch=False):
    return git.read(config.parse({**SETTINGS, 'GIT': {
        'global': {'EMAILS': list(emails), 'FETCH': fetch}, 'acme': {'REPOS': list(paths)}}}),
        START, END)


def test_own_commits_with_branch_and_files(repo):
    repo('checkout', '-b', 'menu')
    for number in range(13):
        with open(f'{repo.path}/f{number}', 'w') as f:
            f.write('x')
    repo('add', '.')
    repo('commit', '-m', 'Fix the menu', clock='10:00')
    repo.commit('b.txt', 'Not mine', email='you@example.com')
    repo('checkout', 'main')
    traces, problems = read_git(repo.path)
    assert problems == []
    texts = [t.text.split('\n') for t in sorted(traces, key=lambda t: t.start)]
    assert texts[0] == ['shop [main] - First', 'a.txt']
    assert texts[1][0] == 'shop [menu] - Fix the menu' and texts[1][-1] == '... and 1 more'
    assert {t.group for t in traces} == {'acme'}


def test_a_commit_copied_to_another_branch_counts_once(repo):
    repo.commit('b.txt', 'Fix the menu', clock='10:00')
    repo('checkout', '-b', 'other', 'HEAD~1')
    repo('commit', '--allow-empty', '-m', 'Fix the menu', clock='10:00')
    assert len(read_git(repo.path)[0]) == 2


def test_a_repository_that_fails_is_named_and_the_rest_is_read(repo, tmp_path):
    traces, problems = read_git(str(tmp_path / 'gone'), repo.path)
    assert len(traces) == 1 and len(problems) == 1 and problems[0].startswith('gone: ')


def test_a_failed_update_is_told(repo):
    repo('remote', 'add', 'origin', '/nowhere/at/all')
    traces, problems = read_git(repo.path, fetch=True)
    assert len(traces) == 1 and 'could not be updated' in problems[0]


@pytest.fixture
def watch(monkeypatch):
    buckets, events = {}, {}

    def get(url, params=None, headers=None, timeout=None):
        assert headers == {'Host': '127.0.0.1'}
        path = url.split('/api/0', 1)[1]
        return reply(200, buckets if path == '/buckets/' else events[path.split('/')[2]])

    def add(name, kind, *rows, host='mac'):
        buckets[name] = {'type': kind, 'hostname': host}
        events[name] = [{'timestamp': stamp(clock), 'duration': seconds, 'data': data}
                        for clock, seconds, data in rows]

    monkeypatch.setattr(requests, 'get', get)
    return add


def read_mac():
    traces, problems = mac.read(config.parse({**SETTINGS, 'ACTIVITYWATCH': {
        'acme': {'KEYWORDS': ['shop']}}}), START, END)
    assert problems == []
    return [(t.start - START, t.seconds, t.group, t.text) for t in traces]


def test_mac_use_is_counted_only_when_present(watch):
    hour = 9 * 3600
    watch('w', 'currentwindow', ('09:00', 600, {'app': 'Editor', 'title': 'shop'}))
    watch('a', 'afkstatus', ('09:00', 400, {'status': 'not-afk'}),
          ('09:07', 100, {'status': 'afk'}))
    assert read_mac() == [(hour, 300, 'acme', '300s - Editor - shop'),
                          (hour + 300, 100, 'acme', '100s - Editor - shop')]


def test_two_overlapping_records_count_once(watch):
    row = ('09:00', 240, {'app': 'Editor'})
    watch('w', 'currentwindow', row)
    watch('w2', 'currentwindow', row)
    assert [seconds for _, seconds, *_ in read_mac()] == [240]


def test_a_mac_that_does_not_answer_is_a_problem(monkeypatch, watch):
    settings = config.parse(SETTINGS)
    assert mac.read(settings, START, END)[1] == ['ActivityWatch has no window or presence data']

    def fail(*_, **__):
        raise requests.ConnectionError()
    monkeypatch.setattr(requests, 'get', fail)
    assert mac.read(settings, START, END) == (
        [], ['ActivityWatch did not answer (ConnectionError)'])
