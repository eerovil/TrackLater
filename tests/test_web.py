"""The web addresses themselves: who gets in, what is refused, what the page is shown."""
import pytest
from conftest import FRIDAY, KEY, OTHER, PROJECT, SETTINGS, at, reply

from tracklater import config, web
from tracklater.store import Trace


@pytest.mark.parametrize('host, status', [
    ('localhost', 200), ('127.0.0.1:5000', 200), ('box.tail1.ts.net', 200), ('evil.test', 400)])
def test_a19_foreign_host_names_are_refused(world, host, status):
    assert world.web.get('/api/week', headers={'Host': host}).status_code == status


def test_the_page_is_at_the_root(world, tmp_path):
    world.web.application.static_folder = str(tmp_path)
    missing = world.web.get('/')
    assert missing.status_code == 404 and missing.json['error']
    (tmp_path / 'index.html').write_text('<h1>Week</h1>')
    answer = world.web.get('/')
    assert (answer.status_code, answer.mimetype, answer.text) == (200, 'text/html', '<h1>Week</h1>')
    assert world.web.get('/', headers={'Host': 'evil.test'}).status_code == 400


def test_more_host_names_come_from_the_settings(tmp_path):
    settings = config.parse({**SETTINGS, 'WEB': {'HOSTS': ['time.example']}})
    client = web.create_app(settings, str(tmp_path / 'a.db')).test_client()
    assert client.get('/api/job', headers={'Host': 'time.example'}).status_code == 200


@pytest.mark.parametrize('path', ['fetch', 'fill', 'cancel', 'drafts', 'drafts/1', 'kimai/1',
                                  'send'])
def test_a19_a_write_must_be_json(world, path):
    for kind in ('text/plain', 'application/x-www-form-urlencoded'):
        assert world.web.post(f'/api/{path}', data='{}', content_type=kind).status_code == 415
    assert world.web.post(f'/api/{path}', json=[1]).status_code == 400
    assert world.web.get(f'/api/{path}').status_code in (404, 405)


def test_it_listens_on_this_computer_only(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(web.waitress, 'serve', lambda app, **where: seen.update(where))
    monkeypatch.setattr(web.settings, 'load', lambda: config.parse(SETTINGS, trial=True))
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('TRACKLATER_DB', raising=False)
    monkeypatch.setenv('TRACKLATER_PORT', '5099')
    web.main()
    assert seen == {'host': '127.0.0.1', 'port': 5099}
    database = tmp_path / '.local/share/tracklater/trial.db'
    assert database.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('more, text', [
    ({'start': '10:00', 'end': '09:00'}, 'after the start'),
    ({'start': 'ten'}, 'not a time'), ({'day': 'Friday'}, 'isoformat'),
    ({'project': 'nobody:Unknown'}, 'not in the settings')])
def test_a_wrong_entry_is_refused_with_the_reason(world, more, text):
    data = {'day': FRIDAY, 'start': '08:00', 'end': '10:00', 'project': PROJECT, **more}
    assert text in world.post('drafts', 400, **data)['error']


def test_wrong_ranges_and_lists_are_refused(world):
    for first, last in ((FRIDAY, '2026-03-01'), ('2026-01-01', '2026-12-31'), ('x', 'y')):
        world.post('fetch', 400, first=first, last=last)
    world.post('send', 400)
    world.post('send', 400, drafts=[{'id': 1}])
    world.post('send', 400, drafts=[], accepted='yes')


def test_an_edit_needs_the_newest_version(world):
    draft = world.draft()
    path = f"drafts/{draft['id']}"
    new = world.post(path, 200, rev=draft['rev'], project=OTHER)['draft']
    assert (new['project'], new['title'], new['start']) == (OTHER, 'Cart', '08:00')
    world.post(path, 409, rev=draft['rev'], title='Old page')
    assert world.web.delete(f'/api/{path}', json={'rev': draft['rev']}).status_code == 409
    assert world.web.delete(f'/api/{path}', json={'rev': new['rev']}).status_code == 200
    assert world.day()['drafts'] == []


def test_a_new_entry_takes_its_project_and_title_from_the_traces(world):
    when = at(FRIDAY, '09:00')
    world.found['git'] = [Trace('git', 'c1', when, when, 'umbra', 'site [menu] - Fix the menu')]
    world.message(FRIDAY, '09:05')
    world.run('fetch')
    draft = world.post('drafts', 201, day=FRIDAY, start='08:30', end='09:30')['draft']
    assert (draft['project'], draft['title']) == ('umbra:Site', 'Fix the menu')
    assert draft['options']['projects'] == ['umbra:Site', PROJECT, OTHER]
    # With nothing around it: the project of the entry before.
    later = world.post('drafts', 201, day=FRIDAY, start='15:00', end='16:00')['draft']
    assert (later['project'], later['title']) == ('umbra:Site', 'New entry')


def test_the_week_shows_its_month(world):
    world.kimai.add('2026-03-20', '08:00', '16:00')
    world.run('fetch')
    world.draft('08:00', '11:00')
    week = world.week()
    [month] = week['months']
    assert (month['month'], month['customers']) == (
        '2026-03', {'Acme Oy': {'in_kimai': 8, 'hours': 11}})
    assert month['warnings'] == ['Acme Oy: 11 h this month, past the target of 10 h']
    assert [d['day'] for d in week['days']][::6] == ['2026-03-02', '2026-03-08']
    assert week['limits']['month'] == {'Acme Oy': {'target': 10, 'max': 12}}


def test_raw_data_of_a_day(world):
    world.message(FRIDAY, '09:00')
    world.mac(FRIDAY, '09:00', 5)
    world.run('fetch')
    rows = world.web.get(f'/api/traces?day={FRIDAY}').json['traces']
    assert [(r['source'], r['start'], r['end'], r['text']) for r in rows] == [
        ('mac', '09:00', '09:05', 'Editor'), ('chats', '09:00', '09:00', 'shop: hello')]
    assert world.web.get('/api/traces').status_code == 400


def test_a_fault_is_told_without_its_details(world, monkeypatch):
    monkeypatch.setattr(world.jobs.sender, 'send', lambda *_: 1 / 0)
    world.app.config['PROPAGATE_EXCEPTIONS'] = False
    assert world.post('send', 500, drafts=[])['error'] == (
        'TrackLater has a fault (ZeroDivisionError).')


def test_a_sign_in_page_is_not_an_empty_kimai(world, monkeypatch):
    answer = reply(200)
    answer._content = f'<html>{KEY}'.encode()
    monkeypatch.setattr(world.kimai, '_read', lambda *_: answer)
    assert world.run('fetch')['notes'] == ['Kimai gave an answer that is not data']
