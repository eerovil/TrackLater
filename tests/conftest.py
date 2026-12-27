"""A made-up client, a fake Kimai and an app on them. No test can reach the network."""
import json
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

from tracklater import ai, config, jobs, web
from tracklater.store import Trace

ZONE = ZoneInfo('Europe/Helsinki')
KEY = 'secret-kimai-key'
FRIDAY, SATURDAY = '2026-03-06', '2026-03-07'
PROJECT, OTHER = 'acme:Development', 'acme:Care'
SETTINGS = {
    'KIMAI': {'global': {'URL': 'https://kimai.test/', 'API_KEY': KEY},
              'acme': {'NAME': 'Acme Oy', 'PROJECTS': {'Development': '', 'Care': ''},
                       'ACTIVITY': 7},
              'umbra': {'NAME': 'Umbra', 'PROJECTS': {'Site': ''}}},
    'LIMITS': {'MONTH': {'Acme Oy': {'TARGET': 10, 'MAX': 12}}},
}


def at(day: str, clock: str) -> int:
    hour, minute = map(int, clock.split(':'))
    start = datetime.fromisoformat(day) + timedelta(days=hour // 24)
    return int(start.replace(hour=hour % 24, minute=minute, tzinfo=ZONE).timestamp())


def reply(status: int, data=None) -> requests.Response:
    answer = requests.Response()
    answer.status_code = status
    answer._content = json.dumps(data).encode()
    return answer


class FakeKimai:
    """Kimai's API as far as TrackLater uses it, the odd 404 past the last page included."""

    def __init__(self) -> None:
        self.entries: dict[int, dict] = {}
        self.writes: list[tuple[str, str]] = []
        self.fail = ''        # 'lost': saves, no answer. 'dead': neither. 'down': cannot be read
        self.slow = 0.0
        self.customers = [{'id': 1, 'name': 'Acme Oy'}, {'id': 2, 'name': 'Umbra'},
                          {'id': 3, 'name': 'Elsewhere'}]
        self.projects = [{'id': 10, 'name': 'Development', 'customer': 1},
                         {'id': 11, 'name': 'Care', 'customer': 1},
                         {'id': 12, 'name': 'Site', 'customer': 2},
                         {'id': 13, 'name': 'Old work', 'customer': 3}]
        self.lock = threading.Lock()

    def add(self, day, start, end, project=10, title='Work') -> int:
        local = [datetime.fromtimestamp(at(day, c), ZONE).strftime('%Y-%m-%dT%H:%M:%S')
                 for c in (start, end)]
        return self._save({'begin': local[0], 'end': local[1], 'project': project,
                           'activity': 7, 'description': title})['id']

    def _save(self, form: dict) -> dict:
        with self.lock:
            number = max(self.entries, default=100) + 1
            self.entries[number] = {'id': number, **form}
            return self.entries[number]

    @staticmethod
    def _out(entry: dict) -> dict:
        def zoned(value):
            return value and datetime.fromisoformat(value).replace(
                tzinfo=ZONE).strftime('%Y-%m-%dT%H:%M:%S%z')
        return {**entry, 'begin': zoned(entry['begin']), 'end': zoned(entry['end'])}

    def request(self, method, url, headers=None, params=None, json=None, **_):
        assert headers['Authorization'] == f'Bearer {KEY}'
        path = url.removeprefix('https://kimai.test/api/')
        if method == 'GET':
            return self._read(path, params or {})
        self.writes.append((method, path))
        time.sleep(self.slow)
        if self.fail == 'dead':
            raise requests.ReadTimeout()
        answer = self._write(method, path, json)
        if self.fail == 'lost':
            raise requests.ReadTimeout()
        return answer

    def _write(self, method, path, form):
        if method == 'POST':
            return reply(200, self._out(self._save(form)))
        number = int(path.split('/')[1])
        if number not in self.entries:
            return reply(404, {'message': 'Not found'})
        if method == 'DELETE':
            del self.entries[number]
            return reply(204)
        self.entries[number].update(form)
        return reply(200, self._out(self.entries[number]))

    def _read(self, path, params):
        if self.fail == 'down':
            raise requests.ConnectionError()
        if path.startswith('timesheets/'):
            entry = self.entries.get(int(path.split('/')[1]))
            return reply(200, self._out(entry)) if entry else reply(404)
        rows = {'customers': self.customers, 'projects': self.projects,
                'activities': [{'id': 5}, {'id': 6}]}.get(path)
        if rows is None:
            rows = sorted((self._out(e) for e in self.entries.values()
                           if params['begin'] <= e['begin'] <= params['end']),
                          key=lambda e: e['begin'])
        first = (params['page'] - 1) * params['size']
        if first and first >= len(rows):
            return reply(404)
        return reply(200, rows[first:first + params['size']])


class World:
    """An app with its fake Kimai, sources and AI, driven through the web addresses."""

    def __init__(self, tmp_path, monkeypatch, kimai, trial=False) -> None:
        self.kimai = kimai
        self.path = str(tmp_path / 'tracklater.db')
        self.found: dict[str, list[Trace]] = {'chats': [], 'mac': [], 'git': []}
        self.problems: dict[str, list[str]] = {}
        self.answers: dict[str, object] = {}
        self.prompts: list[str] = []
        monkeypatch.setattr(jobs, 'SOURCES', {
            name: lambda _, start, end, name=name: (
                [t for t in self.found[name] if start <= t.start < end],
                self.problems.get(name, [])) for name in self.found})
        monkeypatch.setattr(ai, 'ask', self._ask)
        # The tests' week is just over: chats of days long past are not read as they are.
        clock, late = time.time, time.time() - at(SATURDAY, '24:00')
        monkeypatch.setattr(time, 'time', lambda: clock() - late)
        self.config = config.parse(SETTINGS, trial=trial)
        self.start()

    def start(self) -> None:
        """Start the program, again after a crash too."""
        self.app = web.create_app(self.config, self.path)
        self.web = self.app.test_client()
        self.jobs = self.app.extensions['tracklater']
        self.store = self.jobs.store

    def _ask(self, _, text: str) -> str:
        self.prompts.append(text)
        day = text.rsplit('TASK: write the entries for ', 1)[1][:10]
        answer = self.answers.get(day, [])
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return json.dumps({'entries': [{
            'start': start, 'end': end, 'project': project, 'title': title,
            'project_options': [project], 'title_options': [title]}
            for start, end, project, title in answer]})

    def message(self, day, *clocks, group='acme') -> None:
        for clock in clocks:
            when = at(day, clock)
            self.found['chats'].append(
                Trace('chats', f'm{when}', when, when, group, 'shop: hello'))

    def every_ten_minutes(self, day, first, last) -> None:
        for when in range(at(day, first), at(day, last) + 1, 600):
            self.message(day, datetime.fromtimestamp(when, ZONE).strftime('%H:%M'))

    def mac(self, day, clock, minutes) -> None:
        start = at(day, clock)
        self.found['mac'] += [Trace('mac', str((start + n * 60) // 300), start + n * 60,
                                    start + min(n + 5, minutes) * 60, 'acme', 'Editor',
                                    min(5, minutes - n) * 60) for n in range(0, minutes, 5)]

    def post(self, path, status=None, **data):
        answer = self.web.post('/api/' + path, json=data)
        if status:
            assert answer.status_code == status, answer.json
        return answer.json

    def week(self, day=FRIDAY):
        return self.web.get(f'/api/week?day={day}').json

    def day(self, day=FRIDAY):
        return next(d for d in self.week(day)['days'] if d['day'] == day)

    def traces(self, day=FRIDAY):
        return self.web.get(f'/api/traces?day={day}').json['traces']

    def run(self, kind, first=FRIDAY, last=None, **more):
        self.post(kind, 202, first=first, last=last or first, **more)
        limit = time.time() + 10
        while self.jobs.job.running:
            assert time.time() < limit, 'the job hangs'
            time.sleep(0.005)
        return self.web.get('/api/job').json['job']

    def draft(self, start='08:00', end='10:00', day=FRIDAY, project=PROJECT, title='Cart'):
        return self.post('drafts', 201, day=day, start=start, end=end, project=project,
                         title=title)['draft']

    def send(self, *drafts, accepted=()):
        return self.post('send', 200, accepted=list(accepted),
                         drafts=[{'id': d['id'], 'rev': d['rev']} for d in drafts])


def spans(day: dict, state='draft') -> list[tuple[str, str]]:
    return [(d['start'], d['end']) for d in day['drafts'] if d['state'] == state]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError('a test tried to use the network')
    monkeypatch.setattr(requests.Session, 'request', refuse)


@pytest.fixture
def kimai(monkeypatch):
    fake = FakeKimai()
    monkeypatch.setattr(requests, 'request', fake.request)
    return fake


@pytest.fixture
def world(tmp_path, monkeypatch, kimai):
    return World(tmp_path, monkeypatch, kimai)


@pytest.fixture
def trial(tmp_path, monkeypatch, kimai):
    return World(tmp_path, monkeypatch, kimai, trial=True)
