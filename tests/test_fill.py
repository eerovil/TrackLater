"""Filling days: what the checks leave out, what a refill keeps, and what stops a fill."""
import threading
import time

import pytest
from conftest import FRIDAY, PROJECT, SATURDAY, at, spans

from tracklater import ai, jobs

MONDAY = '2026-03-02'


@pytest.fixture
def busy(world):
    """Friday: messages from 8 to 10, silence, one at 11. The AI proposes 8-11."""
    world.every_ten_minutes(FRIDAY, '08:00', '10:00')
    world.message(FRIDAY, '11:00')
    world.answers[FRIDAY] = [('08:00', '11:00', PROJECT, 'Cart')]
    return world


def test_a1_a2_fill_makes_drafts_without_the_quiet_hour(busy):
    busy.run('fill')
    day = busy.day()
    assert spans(day) == [('08:00', '10:00')]
    assert spans(day, 'left_out') == [('10:00', '11:00')]
    assert day['drafts'][1]['reason'].startswith('Mostly quiet')
    assert (day['hours'], day['hours_in_kimai']) == (2, 0)
    assert busy.kimai.writes == []


@pytest.mark.parametrize('minutes, stays', [(9, False), (10, True)])
def test_a3_mac_use_keeps_a_quiet_half_hour(busy, minutes, stays):
    busy.mac(FRIDAY, '10:00', minutes)
    busy.run('fill')
    assert spans(busy.day()) == [('08:00', '10:30' if stays else '10:00')]


def test_a4_weekend_waits_for_a_yes(world):
    world.every_ten_minutes(SATURDAY, '09:00', '10:00')
    world.answers[SATURDAY] = [('09:00', '10:00', PROJECT, 'Cart')]
    world.run('fill', SATURDAY)
    [draft] = world.day(SATURDAY)['drafts']
    assert (draft['state'], draft['reason']) == ('left_out', 'Weekend: needs your yes')
    back = world.post(f"drafts/{draft['id']}", 200, rev=draft['rev'], left_out=False)['draft']
    assert (back['state'], back['start'], back['reason']) == ('draft', '09:00', draft['reason'])
    assert world.kimai.writes == []


def test_early_and_late_hours_wait_for_a_yes(world):
    world.every_ten_minutes(FRIDAY, '05:00', '07:00')
    world.every_ten_minutes(FRIDAY, '17:00', '19:00')
    world.answers[FRIDAY] = [('05:00', '07:00', PROJECT, 'Early'),
                             ('17:00', '19:00', PROJECT, 'Late')]
    world.run('fill')
    assert spans(world.day()) == [('06:00', '07:00'), ('17:00', '18:00')]
    assert spans(world.day(), 'left_out') == [('05:00', '06:00'), ('18:00', '19:00')]


def test_a6_a17_unreadable_chats_stop_the_fill_and_keep_old_traces(busy):
    busy.run('fetch')
    before = busy.traces()
    busy.found['chats'] = []
    busy.problems['chats'] = ['A chat could not be read (OSError)']
    job = busy.run('fill')
    assert any('not filled' in note for note in job['notes'])
    assert busy.day()['drafts'] == [] and busy.prompts == []
    fetched = busy.week()['fetches']['chats'][FRIDAY]
    assert fetched['at'] and 'could not be read' in fetched['error']
    assert busy.traces() == before


def test_a17_without_mac_or_git_the_fill_goes_on_and_says_so(busy):
    busy.problems = {'mac': ['ActivityWatch did not answer'], 'git': ['shop: no such folder']}
    notes = busy.run('fill')['notes']
    assert spans(busy.day()) == [('08:00', '10:00')]
    assert len(notes) == 2
    assert busy.week()['fetches']['mac'][FRIDAY] == {
        'at': None, 'error': 'ActivityWatch did not answer'}


def test_a_day_never_read_is_not_shown_as_read(world):
    assert world.week()['fetches'] == {}


def test_unreadable_kimai_stops_the_fill(busy):
    busy.kimai.fail = 'down'
    job = busy.run('fill')
    assert job['notes'] == ['Kimai did not answer (ConnectionError)'] and not job['running']
    assert busy.week()['fetches']['kimai'][FRIDAY]['error'] == job['notes'][0]
    assert busy.day()['drafts'] == []


def test_a16_a_refill_replaces_only_untouched_drafts(busy):
    busy.every_ten_minutes(FRIDAY, '12:00', '16:00')
    busy.answers[FRIDAY] = [('08:00', '10:00', PROJECT, 'Untouched'),
                            ('12:00', '13:00', PROJECT, 'Edited'),
                            ('10:00', '11:00', PROJECT, 'Quiet')]
    busy.run('fill')
    drafts = {d['title']: d for d in busy.day()['drafts']}
    busy.post(f"drafts/{drafts['Edited']['id']}", 200, rev=1, title='My title')
    busy.post(f"drafts/{drafts['Quiet']['id']}", 200, rev=1, left_out=False)
    busy.draft('14:00', '15:00', title='By hand')
    busy.answers[FRIDAY] = [('08:00', '16:00', PROJECT, 'Second')]
    busy.run('fill', replace=True)
    assert [(d['start'], d['end'], d['title']) for d in busy.day()['drafts']] == [
        ('08:00', '10:00', 'Second'), ('10:00', '11:00', 'Quiet'), ('11:00', '12:00', 'Second'),
        ('12:00', '13:00', 'My title'), ('13:00', '14:00', 'Second'),
        ('14:00', '15:00', 'By hand'), ('15:00', '16:00', 'Second')]


def test_a16_a_refill_stays_off_time_the_person_left_out(busy):
    busy.every_ten_minutes(FRIDAY, '08:00', '12:00')
    busy.answers[FRIDAY] = [('08:00', '10:00', PROJECT, 'Cart'),
                            ('10:00', '11:00', PROJECT, 'Lunch')]
    busy.run('fill')
    lunch = busy.day()['drafts'][1]
    busy.post(f"drafts/{lunch['id']}", 200, rev=1, left_out=True)
    busy.answers[FRIDAY] = [('08:00', '12:00', PROJECT, 'Second')]
    busy.run('fill', replace=True)
    assert spans(busy.day()) == [('08:00', '10:00'), ('11:00', '12:00')]
    assert spans(busy.day(), 'left_out') == [('10:00', '11:00')]


def test_a_refill_with_only_taken_hours_changes_nothing(busy):
    busy.run('fill')
    before = spans(busy.day())
    busy.draft('14:00', '15:00', title='By hand')
    busy.answers[FRIDAY] = [('14:00', '15:00', PROJECT, 'Second')]
    assert 'already taken' in busy.run('fill', replace=True)['notes'][0]
    assert before and spans(busy.day()) == [*before, ('14:00', '15:00')]


def test_filled_days_are_skipped_unless_asked(busy):
    busy.kimai.add(FRIDAY, '14:00', '15:00')
    busy.run('fill')
    assert busy.prompts == [] and busy.day()['drafts'] == []
    busy.run('fill', replace=True)
    assert len(busy.prompts) == 1 and spans(busy.day()) == [('08:00', '10:00')]


def test_a_fill_is_cut_around_hours_in_kimai(busy):
    busy.kimai.add(FRIDAY, '08:30', '09:00')
    busy.run('fill', replace=True)
    assert spans(busy.day()) == [('08:00', '08:30'), ('09:00', '10:00')]
    assert [e['start'] for e in busy.day()['billed']] == ['08:30']
    assert busy.kimai.writes == []


def test_no_entries_or_a_bad_answer_keep_the_day(busy):
    busy.run('fill')
    kept = busy.day()['drafts']
    busy.answers[FRIDAY] = []
    assert 'found no work' in busy.run('fill', replace=True)['notes'][0]
    busy.answers[FRIDAY] = ai.AiError('Codex took too long')
    assert busy.run('fill', replace=True)['notes'] == [f'{FRIDAY}: Codex took too long']
    busy.answers[FRIDAY] = [('08:00', '09:00', 'nobody:Unknown', 'Cart')]
    assert 'unknown project' in busy.run('fill', replace=True)['notes'][0]
    assert busy.day()['drafts'] == kept


def test_one_failed_day_does_not_stop_the_others(busy):
    busy.message(MONDAY, '09:00', '09:10', '09:20', '09:30')
    busy.answers[MONDAY] = ai.AiError('Codex took too long')
    job = busy.run('fill', MONDAY, FRIDAY)
    assert job['notes'][0] == f'{MONDAY}: Codex took too long' and job['done'] == 5
    assert len(job['notes']) == 4 and all('nothing was drafted' in n for n in job['notes'][1:])
    assert spans(busy.day()) == [('08:00', '10:00')]


def test_today_is_not_filled(world, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: float(at(FRIDAY, '12:00')))
    world.every_ten_minutes(FRIDAY, '08:00', '10:00')
    world.post('fill', 202, first=FRIDAY, last=SATURDAY)
    while world.jobs.job.running:
        time.sleep(0.005)
    assert world.jobs.job.notes == ['Today and later days are not filled.']
    assert world.prompts == []


def test_one_job_at_a_time_and_cancel_keeps_finished_days(busy):
    busy.message(MONDAY, '09:00', '09:10', '09:20', '09:30')
    asked, go = threading.Event(), threading.Event()

    def answer():
        asked.set()
        assert go.wait(5)
        return [('08:00', '10:00', PROJECT, 'Too late')]

    busy.answers = {MONDAY: [('09:00', '09:30', PROJECT, 'First')], FRIDAY: answer}
    busy.post('fill', 202, first=MONDAY, last=FRIDAY)
    assert asked.wait(5)
    assert 'already running' in busy.post('fetch', 409, first=FRIDAY, last=FRIDAY)['error']
    busy.post('cancel', 200)
    go.set()
    while busy.jobs.job.running:
        time.sleep(0.005)
    assert spans(busy.day(MONDAY)) == [('09:00', '09:30')]
    assert busy.day()['drafts'] == []


def test_the_ai_gets_times_and_commits_but_no_chat_texts(busy):
    busy.run('fill')
    assert 'WORK SESSIONS' in busy.prompts[0] and '08:00-10:02' in busy.prompts[0]
    assert 'hello' not in busy.prompts[0]


def test_work_hours_without_an_entry_are_pointed_out(busy):
    busy.run('fetch')
    assert busy.day()['uncovered'] == ['08:00', '08:30', '09:00', '09:30']
    busy.draft('08:00', '09:30')
    assert busy.day()['uncovered'] == ['09:30']


def test_cancel_while_the_ai_is_answering_saves_nothing(busy):
    def answer():
        busy.post('cancel', 200)
        return [('08:00', '10:00', PROJECT, 'Cart')]

    busy.answers[FRIDAY] = answer
    busy.run('fill')
    assert busy.day()['drafts'] == []


def test_an_edit_while_the_ai_is_answering_survives(busy):
    busy.answers[FRIDAY] = lambda: busy.draft('09:00', '10:00', title='Mine') and [
        ('08:00', '10:00', PROJECT, 'Cart')]
    busy.run('fill')
    assert [(d['start'], d['title']) for d in busy.day()['drafts']] == [
        ('08:00', 'Cart'), ('09:00', 'Mine')]


def test_mac_use_from_an_earlier_read_does_not_rescue_quiet_time(busy):
    busy.mac(FRIDAY, '10:00', 30)
    busy.run('fetch')
    busy.problems['mac'] = ['ActivityWatch did not answer']
    busy.run('fill')
    assert spans(busy.day()) == [('08:00', '10:00')]


def test_half_hours_stay_on_the_clock_when_kimai_cuts_them(busy):
    busy.kimai.add(FRIDAY, '08:30', '09:15')
    busy.run('fill', replace=True)
    assert spans(busy.day()) == [('08:00', '08:30'), ('09:15', '10:00')]
    assert spans(busy.day(), 'left_out') == [('10:00', '11:00')]


def test_well_read_old_chats_are_not_read_again(busy, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: float(at(SATURDAY, '12:00')))
    busy.jobs.fetch(jobs.Job('fetch', [FRIDAY]))
    before = busy.traces()
    busy.found['chats'] = []
    monkeypatch.setattr(time, 'time', lambda: float(at('2026-04-20', '12:00')))
    busy.jobs.fetch(jobs.Job('fetch', [FRIDAY]))
    assert before and busy.traces() == before
    busy.jobs.fetch(jobs.Job('fetch', [SATURDAY]))      # read late the first time: read again
    busy.message(SATURDAY, '09:00')
    busy.jobs.fetch(jobs.Job('fetch', [SATURDAY]))
    assert len(busy.traces(SATURDAY)) == 1


def test_days_whose_chats_may_be_deleted_are_not_filled(busy, monkeypatch):
    now = 'tracklater.jobs.time.time'
    monkeypatch.setattr(now, lambda: float(at('2026-04-04', '23:59')))
    busy.jobs.fetch(jobs.Job('fetch', [FRIDAY]))
    assert busy.week()['fetches']['chats'][FRIDAY]['error'] is None
    kept = busy.traces()
    busy.found['chats'] = []
    busy.message(MONDAY, '09:00')
    monkeypatch.setattr(now, lambda: float(at('2026-04-15', '12:00')))
    job = jobs.Job('fill', [MONDAY, FRIDAY])
    busy.jobs.fill(job, False)
    assert jobs.GONE in busy.week()['fetches']['chats'][MONDAY]['error']
    assert len(busy.traces(MONDAY)) == 1 and busy.day(MONDAY)['drafts'] == []
    assert f'({MONDAY} to {MONDAY})' in job.notes[0]
    assert job.notes[1].startswith(f'{MONDAY}: not filled') and len(job.notes) == 2
    assert kept and busy.traces() == kept and spans(busy.day()) == [('08:00', '10:00')]


def test_an_entry_that_ends_before_it_starts_is_a_bad_answer(busy):
    busy.answers[FRIDAY] = [('11:00', '10:00', PROJECT, 'Cart')]
    assert 'ends before it starts' in busy.run('fill')['notes'][0]
