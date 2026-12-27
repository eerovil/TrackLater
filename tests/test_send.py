"""Sending to Kimai: at most once, never over a limit, never over someone else's change."""
import threading

import pytest
from conftest import FRIDAY, KEY, OTHER, reply

from tracklater import sending

THURSDAY = '2026-03-05'


def test_a_draft_becomes_an_entry(world):
    draft = world.draft()
    assert world.send(draft)['sent'] == 1
    [entry] = world.kimai.entries.values()
    assert entry == {'id': 101, 'begin': '2026-03-06T08:00:00', 'end': '2026-03-06T10:00:00',
                     'project': 10, 'activity': 7, 'description': 'Cart'}
    day = world.day()
    assert day['drafts'] == [] and [e['title'] for e in day['billed']] == ['Cart']


def test_without_a_set_activity_the_projects_first_one_is_used(world):
    world.send(world.draft(project='umbra:Site'))
    assert [e['activity'] for e in world.kimai.entries.values()] == [5]


def test_a5_a_long_day_and_the_month_target_ask_first(world):
    drafts = [world.draft('08:00', '17:00'), world.draft('08:00', '10:00', THURSDAY)]
    assert world.day()['warnings'] == ['1 h over 8 h']
    result = world.send(*drafts)
    assert result['warnings'] == [f'{FRIDAY}: 1 h over 8 h',
                                  'Acme Oy: 11 h this month, past the target of 10 h']
    assert result['sent'] == 0 and world.kimai.writes == []
    # A yes to one warning is not a yes to the other.
    assert world.send(*drafts, accepted=result['warnings'][:1])['sent'] == 0
    assert world.send(*drafts, accepted=result['warnings'])['sent'] == 2


def test_a5_the_hard_limit_refuses_even_after_a_yes(world):
    world.kimai.add(THURSDAY, '08:00', '14:00')
    world.kimai.add(THURSDAY, '14:00', '19:00', project=11)
    draft, other = world.draft(), world.draft('10:00', '11:00', project='umbra:Site')
    result = world.send(draft, other, accepted=['anything'])
    assert result['refused'] == {
        str(draft['id']): 'Acme Oy: 13 h this month would pass the limit of 12 h.'}
    assert world.kimai.writes == []
    assert world.send(other)['sent'] == 1       # another customer's hours are not held up


def test_a5_hours_over_the_limit_may_be_lowered(world):
    number = world.kimai.add(THURSDAY, '06:00', '20:00')
    world.run('fetch')
    change = world.post(f'kimai/{number}', 201, day=THURSDAY, start='06:00', end='19:00')['draft']
    warnings = world.send(change)['warnings']
    assert warnings == [f'{THURSDAY}: 5 h over 8 h']
    assert world.send(change, accepted=warnings)['sent'] == 1


def test_a7_a_lost_answer_is_settled_by_the_next_read(world):
    draft = world.draft()
    world.kimai.fail = 'lost'
    assert world.send(draft) == {'sent': 0, 'unclear': 1, 'refused': {}, 'warnings': []}
    assert world.day()['drafts'][0]['state'] == 'sending'
    world.start()                               # it survives a crash
    world.kimai.fail = ''
    world.run('fetch')
    assert world.day()['drafts'] == [] and len(world.kimai.entries) == 1
    assert world.kimai.writes == [('POST', 'timesheets')]


def test_a8_a_lost_request_is_a_draft_again_after_five_minutes(world, monkeypatch):
    draft = world.draft()
    world.kimai.fail = 'dead'
    world.send(draft)
    world.kimai.fail = ''
    world.run('fetch')
    assert world.day()['drafts'][0]['state'] == 'sending'
    monkeypatch.setattr(sending, 'SETTLE_AFTER', 0)
    world.run('fetch')
    [again] = world.day()['drafts']
    assert again['state'] == 'draft' and 'did not get this' in again['reason']
    assert world.kimai.entries == {} and len(world.kimai.writes) == 1
    assert world.send(draft)['refused']         # the copy the page still shows is old
    assert world.send(again)['sent'] == 1


def test_an_unclear_answer_stops_the_rest(world):
    drafts = [world.draft('08:00', '09:00'), world.draft('09:00', '10:00')]
    world.kimai.fail = 'dead'
    assert world.send(*drafts)['unclear'] == 1
    assert [d['state'] for d in world.day()['drafts']] == ['sending', 'draft']
    assert len(world.kimai.writes) == 1


@pytest.mark.parametrize('how, left', [('lost', 0), ('dead', 1)])
def test_unclear_changes_and_deletions_settle_too(world, monkeypatch, how, left):
    monkeypatch.setattr(sending, 'SETTLE_AFTER', 0)
    changed = world.kimai.add(FRIDAY, '08:00', '09:00')
    deleted = world.kimai.add(FRIDAY, '10:00', '11:00')
    world.run('fetch')
    change = world.post(f'kimai/{changed}', 201, title='Better')['draft']
    delete = world.post(f'kimai/{deleted}', 201, delete=True)['draft']
    world.kimai.fail = how
    assert world.send(change)['unclear'] == world.send(delete)['unclear'] == 1
    world.kimai.fail = ''
    world.run('fetch')
    assert len(world.day()['drafts']) == 2 * left
    assert (world.kimai.entries[changed]['description'] == 'Better') is (how == 'lost')
    assert (deleted in world.kimai.entries) is (how == 'dead')


def test_a9_two_sends_at_once_make_one_request(world):
    draft = world.draft()
    world.kimai.slow = 0.05
    results = []

    def press():
        results.append(world.app.test_client().post(
            '/api/send', json={'drafts': [draft], 'accepted': []}).json)

    presses = [threading.Thread(target=press) for _ in range(4)]
    for press_ in presses:
        press_.start()
    for press_ in presses:
        press_.join()
    assert sorted(r['sent'] for r in results) == [0, 0, 0, 1]
    assert len(world.kimai.writes) == len(world.kimai.entries) == 1


def test_a9_one_claim_wins_between_two_programs(world):
    draft = world.draft()
    assert world.store.claim(draft['id'], draft['rev'])
    assert not world.store.claim(draft['id'], draft['rev'])


def test_a10_a_draft_edited_after_it_was_seen_is_refused(world):
    seen, fine = world.draft(), world.draft('12:00', '13:00')
    world.post(f"drafts/{seen['id']}", 200, rev=seen['rev'], title='Newer')
    result = world.send(seen, fine)
    assert list(result['refused']) == [str(seen['id'])] and result['sent'] == 0
    assert world.kimai.writes == []


def test_a11_changes_to_kimais_entries_wait_for_send(world):
    moved, gone = world.kimai.add(FRIDAY, '08:00', '09:00'), world.kimai.add(
        FRIDAY, '10:00', '11:00')
    world.run('fetch')
    change = world.post(f'kimai/{moved}', 201, day=THURSDAY, start='12:00', end='13:30',
                        title='Better', project=OTHER)['draft']
    delete = world.post(f'kimai/{gone}', 201, delete=True)['draft']
    assert change['base']['start'] == '08:00' and change['base']['day'] == FRIDAY
    assert world.kimai.writes == [] and world.day()['billed'] == []
    assert (world.day()['hours_in_kimai'], world.day()['hours']) == (2, 0)
    assert world.send(change, delete)['sent'] == 2
    [entry] = world.kimai.entries.values()
    assert (entry['begin'], entry['project'], entry['description']) == (
        '2026-03-05T12:00:00', 11, 'Better')
    assert [e['title'] for e in world.day(THURSDAY)['billed']] == ['Better']


def test_undo_forgets_a_waiting_change(world):
    number = world.kimai.add(FRIDAY, '08:00', '09:00')
    world.run('fetch')
    delete = world.post(f'kimai/{number}', 201, delete=True)['draft']
    world.post(f'kimai/{number}', 409, title='Two changes at once')
    assert world.web.delete(f"/api/drafts/{delete['id']}",
                            json={'rev': delete['rev']}).status_code == 200
    assert [e['id'] for e in world.day()['billed']] == [number]


def test_a12_an_entry_changed_in_kimai_meanwhile_is_refused(world):
    number = world.kimai.add(FRIDAY, '08:00', '09:00')
    world.run('fetch')
    change = world.post(f'kimai/{number}', 201, title='Mine')['draft']
    world.kimai.entries[number]['description'] = 'Theirs'
    assert 'changed in Kimai' in world.send(change)['refused'][str(change['id'])]
    assert world.kimai.writes == []


def test_a_project_the_settings_do_not_know_keeps_its_own(world):
    number = world.kimai.add(FRIDAY, '08:00', '09:00', project=13, title='')
    world.run('fetch')
    assert world.day()['billed'][0]['customer'] == 'Elsewhere'
    change = world.post(f'kimai/{number}', 201, title='Named')['draft']
    assert world.send(change)['sent'] == 1
    assert world.kimai.entries[number]['project'] == 13


def test_a13_a_trial_copy_never_writes(trial):
    draft = trial.draft()
    assert 'trial copy' in trial.post(
        'send', 502, drafts=[draft], accepted=[])['error']
    with pytest.raises(sending.KimaiError):     # nor does the function under it
        trial.jobs.sender.kimai.write(trial.store.draft(draft['id']))
    assert trial.kimai.writes == [] and trial.week()['trial'] is True


def test_overlaps_are_refused(world):
    first, second = world.draft('08:00', '10:00'), world.draft('09:00', '11:00')
    assert world.day()['warnings'] == ['Entries overlap']
    assert len(world.send(first, second)['refused']) == 2
    world.kimai.add(FRIDAY, '10:30', '12:00')   # made elsewhere, not read here yet
    assert world.send(second)['refused'] == {str(second['id']): 'Overlaps another entry.'}
    assert world.send(first)['sent'] == 1


def test_a20_the_time_of_an_unclear_send_is_held(world):
    world.kimai.fail = 'dead'
    world.send(world.draft())
    world.kimai.fail = ''
    again = world.draft('09:00', '11:00')
    assert 'not confirmed' in world.send(again)['refused'][str(again['id'])]
    assert len(world.kimai.writes) == 1


def test_what_kimai_refuses_is_a_draft_again_with_the_reason(world, monkeypatch):
    draft = world.draft(project='umbra:Site')
    world.kimai.projects.pop(2)
    result = world.send(draft)
    assert result['refused'] == {str(draft['id']): 'Choose a project that exists in Kimai'}
    assert world.day()['drafts'][0]['state'] == 'draft'


def test_unreadable_kimai_sends_nothing(world):
    draft = world.draft()
    world.kimai.fail = 'down'
    assert 'did not answer' in world.post('send', 502, drafts=[draft])['error']
    assert world.day()['drafts'][0]['state'] == 'draft' and world.kimai.writes == []


def test_left_out_time_cannot_be_sent(world):
    draft = world.draft()
    out = world.post(f"drafts/{draft['id']}", 200, rev=draft['rev'], left_out=True)['draft']
    assert out['reason'] == 'Left out by you' and world.day()['hours'] == 0
    assert world.send(out)['sent'] == 0


def test_a14_the_days_the_clocks_change(world):
    for day, hours in (('2026-03-29', 3), ('2026-10-25', 5)):
        draft = world.draft('01:00', '05:00', day, project='umbra:Site', title='Night')
        assert (draft['start'], draft['end']) == ('01:00', '05:00')
        shown = world.day(day)
        assert shown['hours'] == hours and shown['to'] - shown['from'] == (20 + hours) * 3600
        assert world.send(draft)['sent'] == 1
        assert world.day(day)['hours_in_kimai'] == hours
        assert [(e['start'], e['end']) for e in world.day(day)['billed']] == [('01:00', '05:00')]


def test_more_than_one_page_and_running_entries(world, monkeypatch):
    monkeypatch.setattr('tracklater.kimai.PAGE', 2)
    for hour in range(8, 12):
        world.kimai.add(FRIDAY, f'{hour:02}:00', f'{hour + 1:02}:00')
    world.kimai.entries[104]['end'] = None      # still running
    world.run('fetch')
    assert len(world.day()['billed']) == 3


def test_months_between_are_read(world):
    world.kimai.add('2026-02-10', '08:00', '09:00')
    world.run('fetch', '2026-01-31', '2026-03-01')
    assert world.day('2026-02-10')['hours_in_kimai'] == 1


def test_a18_no_answer_holds_the_key(world):
    draft = world.draft()
    world.run('fetch')
    answers = [world.web.get(path) for path in (
        '/api/week', f'/api/traces?day={FRIDAY}', '/api/job', '/api/none', '/getsettings')]
    world.kimai.fail = 'down'
    answers.append(world.web.post('/api/send', json={'drafts': [draft]}))
    assert all(KEY not in answer.text and 'kimai.test' not in answer.text for answer in answers)
    assert KEY not in repr(world.config)


def test_a_failed_deletion_stops_what_needed_its_room(world, monkeypatch):
    number = world.kimai.add(FRIDAY, '08:00', '10:00')
    world.run('fetch')
    delete = world.post(f'kimai/{number}', 201, delete=True)['draft']
    new = world.draft()
    write = world.kimai._write
    monkeypatch.setattr(world.kimai, '_write', lambda method, *rest: reply(
        403, {'message': f'locked {KEY}'}) if method == 'DELETE' else write(method, *rest))
    result = world.send(delete, new)
    assert result['sent'] == 0 and list(result['refused']) == [str(delete['id'])]
    assert '403' in str(result) and KEY not in str(result)
    assert world.kimai.writes == [('DELETE', f'timesheets/{number}')]
    assert [d['state'] for d in world.day()['drafts']] == ['draft', 'draft']


def test_a_night_from_the_month_before_is_seen(world):
    world.kimai.add('2026-02-28', '22:00', '26:00')
    late = world.draft('01:00', '03:00', '2026-03-01')
    assert world.send(late)['refused'] == {str(late['id']): 'Overlaps another entry.'}
