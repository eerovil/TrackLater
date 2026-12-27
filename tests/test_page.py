"""The page in a real browser, against the real server with a fake Kimai, sources and AI.

The browser's clock is in another time zone, so a time it worked out itself would be wrong.
"""
import re
import threading
import time

import pytest
from conftest import FRIDAY, OTHER, PROJECT, SATURDAY, SETTINGS, at
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from tracklater import checks, config
from tracklater.store import Trace

THURSDAY = '2026-03-05'


@pytest.fixture(scope='session')
def browser():
    with sync_playwright() as play:
        chrome = play.chromium.launch()
        yield chrome
        chrome.close()


class Page:
    """A browser page on the week of FRIDAY, with the places tests point at."""

    def __init__(self, browser, world, **options) -> None:
        self.server = make_server('127.0.0.1', 0, world.app, threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.context = browser.new_context(
            **{'viewport': {'width': 1280, 'height': 1000}, **options},
            timezone_id='America/New_York')
        self.context.set_default_timeout(5000)
        self.at = f'http://localhost:{self.server.server_port}/'
        self.asked: list[str] = []
        self.faults: list[str] = []
        self.tab = self.context.new_page()
        self.tab.on('request', lambda request: self.asked.append(request.url))
        self.tab.on('pageerror', lambda error: self.faults.append(str(error)))
        self.world = world

    def open(self, day=FRIDAY):
        self.tab.goto(f'{self.at}#{day}')
        self.tab.reload()
        expect(self.tab.locator('.day')).to_have_count(7)
        expect(self.tab.get_by_text('Loading…')).to_have_count(0)
        return self

    def close(self):
        self.context.close()
        self.server.shutdown()

    def day(self, day=FRIDAY):
        return self.tab.locator(f'[data-section="{day}"]')

    def lane(self, name, day=FRIDAY):
        return self.day(day).locator('.lane.bill' if name == 'bill' else f'[data-source={name}]')

    def block(self, title, day=FRIDAY):
        return self.day(day).locator('.block:not(.ghost)', has_text=title)

    def spot(self, name, clock, day=FRIDAY):
        """Where a time is on a row. These weeks' clock is 6 to 20."""
        self.lane(name, day).scroll_into_view_if_needed()
        box = self.lane(name, day).bounding_box()
        hour, minute = map(int, clock.split(':'))
        return (box['x'] + box['width'] * (hour + minute / 60 - 6) / 14 + .5,
                box['y'] + box['height'] / 2)

    def drag(self, start, end):
        mouse = self.tab.mouse
        mouse.move(*start)
        mouse.down()
        mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, steps=4)
        mouse.move(*end, steps=4)
        mouse.up()

    def press(self, name):
        self.tab.get_by_role('button', name=name, exact=True).click()

    def entries(self, day=FRIDAY):
        return [(d['start'], d['end'], d['title']) for d in self.world.day(day)['drafts']]

    def wait(self, check):
        limit = time.time() + 5
        while not check():
            assert time.time() < limit, 'it did not happen'
            self.tab.wait_for_timeout(20)


@pytest.fixture
def page(browser, world):
    shown = Page(browser, world)
    yield shown
    shown.close()
    assert shown.faults == []
    assert all(url.startswith(shown.at) for url in shown.asked if not url.startswith('data:'))


def traces(world):
    world.message(FRIDAY, '09:00', '09:20')
    world.mac(FRIDAY, '09:00', 10)
    when = at(FRIDAY, '09:05')
    world.found['git'] = [Trace('git', 'c1', when, when, 'umbra',
                                'site [menu] - Fix the menu\nmenu.py')]
    world.run('fetch', '2026-03-02', '2026-03-08')


def test_p1_a_week_is_shown_with_its_newest_day_first(world, page):
    traces(world)
    page.open()
    assert page.tab.locator('.day h2').all_inner_texts()[::6] == ['Sun 8 Mar', 'Mon 2 Mar']
    assert page.day().locator('.label').all_inner_texts() == [
        'Mac use', 'Commits', 'Billed', 'Messages']
    colours = [page.lane(name).locator('i').first.evaluate(
        'mark => getComputedStyle(mark).backgroundColor') for name in ('chats', 'mac', 'git')]
    assert colours[0] == colours[1] != colours[2]
    page.tab.mouse.click(*page.spot('chats', '09:10'))    # there is nothing more to open
    assert page.tab.locator('aside:visible, dialog:visible').count() == 0
    assert page.tab.get_by_text(re.compile('raw data', re.I)).count() == 0


def test_p2_hovering_shows_what_is_there(world, page):
    traces(world)
    world.draft('08:30', '09:30', title='Cart')
    page.open()
    page.tab.mouse.move(*page.spot('chats', '09:03'))
    tip = page.tab.locator('#tip')
    expect(tip).to_contain_text('Cart')
    expect(tip).to_contain_text('08:30–09:30')
    expect(tip).to_contain_text('Fix the menu')
    expect(tip).to_contain_text('Editor')
    expect(tip).to_contain_text('shop: hello')
    expect(tip).not_to_contain_text('09:20')
    page.tab.mouse.move(*page.spot('chats', '13:00'))
    expect(tip).to_be_hidden()


def test_p5_an_entry_is_dragged_and_resized_on_half_hours(world, page):
    world.draft('08:00', '10:00')
    page.open()
    page.drag(page.spot('bill', '09:00'), page.spot('bill', '10:40'))
    page.wait(lambda: page.entries() == [('09:30', '11:30', 'Cart')])
    expect(page.block('Cart')).to_have_attribute('aria-label', re.compile('^09:30 to 11:30'))
    expect(page.tab.locator('#editor')).to_be_hidden()   # the drag ended on its old place
    box = page.block('Cart').bounding_box()
    y = box['y'] + 10
    page.drag((box['x'] + box['width'] - 3, y), page.spot('bill', '13:05')[:1] + (y,))
    page.wait(lambda: page.entries() == [('09:30', '13:00', 'Cart')])
    expect(page.block('Cart')).to_have_attribute('aria-label', re.compile('^09:30 to 13:00'))
    page.drag((page.block('Cart').bounding_box()['x'] + 3, y),
              page.spot('bill', '15:00')[:1] + (y,))
    page.wait(lambda: page.entries() == [('12:30', '13:00', 'Cart')])
    expect(page.block('Cart')).to_have_attribute('aria-label', re.compile('^12:30 to 13:00'))
    page.lane('mac', THURSDAY).scroll_into_view_if_needed()
    target = page.spot('bill', '08:15', THURSDAY)   # may scroll, so it comes first
    page.drag(page.spot('bill', '12:45'), target)
    page.wait(lambda: page.entries(THURSDAY) == [('08:00', '08:30', 'Cart')])
    expect(page.block('Cart', THURSDAY)).to_be_visible()
    expect(page.tab.locator('#editor')).to_be_hidden()
    expect(page.open().block('Cart', THURSDAY)).to_be_visible()


def test_p5_a_short_drag_that_ends_on_the_entry_does_not_open_it(world, page):
    world.draft('08:00', '10:00')
    page.open()
    page.drag(page.spot('bill', '08:30'), page.spot('bill', '09:30'))
    page.wait(lambda: page.entries() == [('09:00', '11:00', 'Cart')])
    expect(page.block('Cart')).to_have_attribute('aria-label', re.compile('^09:00 to 11:00'))
    expect(page.tab.locator('#editor')).to_be_hidden()
    page.block('Cart').click()       # a press still opens it
    expect(page.tab.locator('#editor')).to_be_visible()


def test_p5_a_drag_that_changes_nothing_leaves_nothing_behind(world, page):
    world.draft('08:00', '10:00')
    page.open()
    x, y = page.spot('bill', '09:00')
    for end in ('pointerup', 'pointercancel'):
        page.tab.mouse.move(x, y)
        page.tab.mouse.down()
        page.tab.mouse.move(x + 100, y, steps=4)
        expect(page.day().locator('.ghost')).to_have_count(1)
        if end == 'pointercancel':
            page.tab.evaluate("document.dispatchEvent(new PointerEvent('pointercancel'))")
        page.tab.mouse.move(*page.spot('mac', '09:00'), steps=4)
        page.tab.mouse.up()
        expect(page.day().locator('.ghost, .lifted')).to_have_count(0)
    expect(page.tab.locator('#editor')).to_be_hidden()
    page.block('Cart').click()
    expect(page.tab.locator('#editor')).to_be_visible()
    assert page.entries() == [('08:00', '10:00', 'Cart')]


def test_p6_changing_an_entry_in_kimai_waits_for_send(world, page):
    world.kimai.add(FRIDAY, '08:00', '10:00', title='Old')
    world.run('fetch')
    page.open()
    page.drag(page.spot('bill', '09:00'), page.spot('bill', '11:00'))
    expect(page.block('Old')).to_contain_text('Change waits for Send')
    expect(page.lane('bill').locator('.was')).to_have_count(1)
    page.block('Old').click()
    expect(page.tab.locator('#editor')).to_contain_text('In Kimai now: Fri 6 Mar 08:00–10:00')
    page.press('Undo the change')
    expect(page.block('Old')).to_contain_text('In Kimai')
    assert page.entries() == []
    page.press('Delete')
    expect(page.block('Old')).to_contain_text('To be deleted')
    page.press('Keep it')
    expect(page.block('Old')).to_contain_text('In Kimai')
    page.tab.get_by_label('Title').fill('New')
    page.tab.keyboard.press('Tab')
    expect(page.block('New')).to_contain_text('Change waits for Send')
    page.press('Delete')     # of a changed entry
    expect(page.block('Old')).to_contain_text('To be deleted')
    assert world.kimai.writes == []


def test_p7_a_double_click_makes_an_entry_between_its_neighbours(world, page):
    world.draft('08:00', '09:30')
    world.draft('10:00', '11:00', title='Next')
    page.open().tab.mouse.dblclick(*page.spot('bill', '09:50'))
    expect(page.tab.locator('#editor')).to_be_visible()
    assert page.entries()[1] == ('09:30', '10:00', 'New entry')
    page.tab.mouse.dblclick(*page.spot('bill', '13:10', THURSDAY))
    page.wait(lambda: page.entries(THURSDAY) == [('13:00', '14:00', 'New entry')])
    page.day().get_by_role('button', name='Add entry').click()
    page.wait(lambda: page.entries()[-1] == ('11:00', '12:00', 'New entry'))
    assert world.prompts == []


def test_p7_no_entry_is_made_on_top_of_another(world, page):
    world.draft('08:00', '10:00')
    world.draft('09:00', '11:00', title='Over it')
    page.open()
    x, y = page.spot('bill', '08:20')
    page.tab.mouse.dblclick(x, y + 22)     # the second line, free under the first entry
    expect(page.tab.locator('#toast')).to_contain_text('an entry at that time already')
    assert len(page.entries()) == 2
    world.draft('22:30', '23:30', day=THURSDAY, title='Late')     # stretches the week's clock
    page.open()
    page.day(THURSDAY).get_by_role('button', name='Add entry').click()
    page.tab.wait_for_timeout(200)
    assert len(page.entries()) == 2 and len(page.entries(THURSDAY)) == 1


def test_p8_what_the_checks_left_out_can_be_added_back(world, page):
    world.every_ten_minutes(SATURDAY, '08:00', '10:00')
    world.answers[SATURDAY] = [('08:00', '10:00', PROJECT, 'Weekend work')]
    world.run('fill', SATURDAY)
    block = page.open().block('Weekend work', SATURDAY)
    expect(block).to_contain_text('Left out')
    expect(page.tab.locator('#send')).to_be_disabled()
    block.click()
    expect(page.tab.locator('#editor')).to_contain_text(checks.WEEKEND)
    page.press('Add back')
    expect(block).to_contain_text('Development')
    expect(page.tab.locator('#send')).to_have_text('Send 2 h to Kimai')


def test_p9_the_editor_saves_and_no_click_is_lost(world, page):
    world.draft('08:00', '10:00')
    page.open().block('Cart').click()
    page.tab.get_by_label('Title').fill('Checkout')
    # The title is saved as the button goes down, and the page is drawn again meanwhile.
    page.day(THURSDAY).get_by_role('button', name='Add entry').click(delay=200)
    page.wait(lambda: page.entries() == [('08:00', '10:00', 'Checkout')]
              and page.entries(THURSDAY) == [('09:00', '10:00', 'New entry')])
    expect(page.block('New entry', THURSDAY)).to_have_class(re.compile('chosen'))
    page.block('Checkout').click()
    page.tab.get_by_label('Project', exact=True).select_option(OTHER)
    page.tab.get_by_label('Starts', exact=True).fill('7.45')
    for _ in range(3):
        page.press('Ends later')
    page.wait(lambda: page.entries() == [('07:45', '11:30', 'Checkout')])
    assert world.day()['drafts'][0]['project'] == OTHER
    page.tab.get_by_label('Ends', exact=True).fill('noon')
    page.tab.keyboard.press('Tab')
    expect(page.tab.locator('#toast')).to_contain_text('not a time')
    expect(page.tab.get_by_label('Ends', exact=True)).to_have_value('11:30')


def test_p9_fields_typed_one_after_another_on_an_entry_in_kimai(world, page):
    world.kimai.add(FRIDAY, '08:00', '10:00', title='Old')
    world.run('fetch')
    page.open().block('Old').click()
    page.tab.get_by_label('Title').fill('New')
    page.tab.get_by_label('Starts', exact=True).click(click_count=3)
    page.tab.keyboard.type('08:30', delay=60)
    page.tab.keyboard.press('Tab')
    page.wait(lambda: page.entries() == [('08:30', '10:00', 'New')])
    expect(page.tab.locator('#editor')).to_contain_text('Change waits for Send')
    assert page.tab.evaluate('document.activeElement.ariaLabel') == 'Starts later'
    assert world.kimai.writes == []


@pytest.mark.parametrize('button', ['Send 2 h to Kimai', 'Fill empty days'])
def test_p9_nothing_goes_on_after_a_refused_change(world, page, button):
    world.draft('08:00', '10:00')
    page.open().block('Cart').click()
    page.tab.get_by_label('Ends', exact=True).fill('9')
    page.press(button)
    expect(page.tab.locator('#toast')).to_contain_text('Your last change was not saved')
    expect(page.tab.locator('#sending')).to_be_hidden()
    assert world.jobs.job is None
    page.tab.get_by_label('Ends', exact=True).fill('8.')   # refused, and then put right
    page.tab.keyboard.press('Tab')
    page.tab.get_by_label('Ends', exact=True).fill('09:00')
    page.press('Close')
    expect(page.tab.locator('#send')).to_have_text('Send 1 h to Kimai')
    page.press('Send 1 h to Kimai')
    expect(page.tab.locator('#sending')).to_contain_text('1 h')


def test_p10_sending_to_kimai(world, page):
    world.draft('08:00', '10:00')
    world.draft('08:00', '09:00', day=THURSDAY, title='Not yet')
    page.open().press('Send 3 h to Kimai')
    page.tab.get_by_label('Thu 5 Mar').uncheck()
    page.press('Send')
    expect(page.block('Cart')).to_contain_text('In Kimai')
    expect(page.tab.locator('#sending')).to_be_hidden()
    assert [e['description'] for e in world.kimai.entries.values()] == ['Cart']
    assert len(world.kimai.writes) == 1
    expect(page.tab.locator('#send')).to_have_text('Send 1 h to Kimai')


def test_p11_a_warning_asks_again_and_the_hard_limit_refuses(world, page):
    world.draft('07:00', '18:00')
    page.open().press('Send 11 h to Kimai')
    page.press('Send')
    expect(page.tab.locator('#sending')).to_contain_text('past the target of 10 h')
    assert world.kimai.writes == []
    page.press('Send anyway')
    expect(page.block('Cart')).to_contain_text('In Kimai')
    world.draft('08:00', '10:00', day=THURSDAY, title='Too much')
    page.open().press('Send 2 h to Kimai')
    page.press('Send')
    expect(page.tab.locator('#sending')).to_contain_text('would pass the limit of 12 h')
    assert len(world.kimai.writes) == 1


def test_p12_an_entry_changed_since_the_box_opened_is_not_sent(world, page):
    draft = world.draft()
    page.open().press('Send 2 h to Kimai')
    world.post(f"drafts/{draft['id']}", 200, rev=draft['rev'], title='Changed')
    page.press('Send')
    expect(page.tab.locator('#sending')).to_contain_text('Changed or sent meanwhile')
    assert world.kimai.writes == []
    page.press('Close')
    expect(page.block('Changed')).to_be_visible()


def test_p13_failures_are_seen(world, page):
    page.open()
    expect(page.tab.locator('#notices')).to_contain_text('7 days of this week have not been read')
    world.problems['chats'] = ['no such folder']
    page.day().get_by_role('button', name='Fill').click()
    expect(page.day()).to_contain_text('Messages could not be read')
    expect(page.day()).to_contain_text('not filled, as your chat messages could not be read')
    expect(page.tab.get_by_text('no such folder')).to_have_count(1)
    world.problems.clear()
    world.run('fetch', '2026-03-02', '2026-03-08')
    world.draft()
    world.kimai.fail = 'dead'
    page.open().press('Send 2 h to Kimai')
    page.press('Send')
    expect(page.tab.locator('#sending')).to_contain_text('no clear answer')
    page.press('Close')
    expect(page.block('Cart')).to_contain_text('Sent, no answer yet')
    expect(page.day()).to_contain_text('sent without a clear answer')
    page.block('Cart').click()
    expect(page.tab.get_by_label('Title')).to_be_disabled()
    assert len(world.kimai.writes) == 1


def test_p13_a_lost_connection_is_not_an_empty_week(world, page):
    world.draft()
    page.open().press('Send 2 h to Kimai')
    page.context.route('**/api/**', lambda route: route.abort())
    page.press('Send')
    expect(page.tab.locator('#sending')).to_contain_text('not known whether')
    page.press('Close')
    expect(page.tab.locator('#notices')).to_contain_text('The week could not be read')
    expect(page.block('Cart')).to_be_visible()
    page.context.unroute('**/api/**')
    page.context.route('**/api/traces**', lambda route: route.abort())
    page.press('Try again')
    expect(page.lane('chats')).to_contain_text('could not be loaded')
    expect(page.tab.locator('#notices')).not_to_contain_text('The week could not be read')


def test_p14_a_fill_shows_its_progress_and_can_be_cancelled(world, page):
    world.every_ten_minutes(THURSDAY, '08:00', '10:00')
    world.every_ten_minutes(FRIDAY, '08:00', '10:00')
    gate = threading.Event()

    def slow():
        gate.wait(5)
        return [('08:00', '10:00', PROJECT, 'Second')]
    world.answers = {THURSDAY: [('08:00', '10:00', PROJECT, 'First')], FRIDAY: slow}
    page.open().press('Fill empty days')
    expect(page.tab.locator('#notices')).to_contain_text(f'Filling {FRIDAY}')
    expect(page.block('First', THURSDAY)).to_be_visible()
    page.press('Cancel')
    expect(page.tab.locator('#notices')).to_contain_text('Stopping')
    gate.set()
    expect(page.tab.locator('#notices')).not_to_contain_text('Stopping')
    expect(page.lane('chats').locator('i')).to_have_count(13)
    assert page.entries() == []


def test_p15_on_a_phone(browser, world):
    world.draft('08:00', '10:00')
    page = Page(browser, world, viewport={'width': 390, 'height': 800}, has_touch=True,
                is_mobile=True)
    try:
        page.open()
        page.wait(lambda: abs(across(page)[0] - 480) <= 1)   # the workday, not the night
        assert page.tab.evaluate('document.documentElement.scrollWidth') == 390
        assert page.day().locator('.scroll').evaluate('one => one.scrollWidth') > 800
        page.block('Cart').tap()
        page.press('Close')
        page.block('Cart').tap()
        page.tab.get_by_role('button', name='Starts later').tap()
        page.wait(lambda: page.entries() == [('08:30', '10:00', 'Cart')])
        page.tab.get_by_role('button', name='Close').tap()
        expect(page.tab.locator('#editor')).to_be_hidden()
        assert page.faults == []
    finally:
        page.close()


def across(page, name='chats', day=FRIDAY):
    """The minutes at the left and right edge of what is seen of a row."""
    return page.tab.evaluate("""([day, name]) => {   // in one go: the page may be drawn again
        const lane = document.querySelector(`[data-section="${day}"] [data-source=${name}]`);
        const seen = lane.closest('.scroll').getBoundingClientRect();
        const box = lane.getBoundingClientRect();
        return [seen.left + 84, seen.right].map(x =>
            Math.round(360 + (x - box.left) / box.width * 840));}""", [day, name])


def all_alike(page):
    seen = [across(page, day=f'2026-03-0{n}') for n in range(2, 9)]
    return max(abs(a - b) for one in seen for a, b in zip(one, seen[0])) <= 1


def test_p18_ctrl_and_the_wheel_zoom_around_the_pointer(world, page):
    traces(world)
    world.draft('09:00', '09:30', title='A title that needs some room')
    page.open()
    whole = across(page)
    x, y = page.spot('chats', '09:20')
    page.tab.mouse.move(x, y)
    page.tab.keyboard.down('Control')
    for _ in range(8):
        page.tab.mouse.wheel(0, -100)
    page.tab.keyboard.up('Control')
    page.wait(lambda: across(page)[1] - across(page)[0] < 250)
    page.tab.mouse.move(x + 1, y)          # the same place is still 9:20
    expect(page.tab.locator('#tip')).to_contain_text('09:20')
    assert all_alike(page)
    expect(page.day().locator('.axis')).to_contain_text('09:15')
    assert page.block('A title').locator('b').evaluate('b => b.scrollWidth <= b.clientWidth')
    # A plain wheel moves the page, not the zoom.
    zoomed, top = across(page), page.tab.evaluate('scrollY')
    page.tab.mouse.move(x, y)
    page.tab.mouse.wheel(0, 200)
    page.wait(lambda: page.tab.evaluate('scrollY') > top)
    assert across(page) == zoomed
    page.press('Whole day')
    assert across(page) == whole


def test_p20_p23_zoomed_in_everything_still_hits_the_right_time(world, page):
    traces(world)
    world.draft('12:00', '14:00')
    page.open()
    for _ in range(3):
        page.press('Zoom in')
    before = across(page)
    page.lane('mac', THURSDAY).scroll_into_view_if_needed()
    page.tab.mouse.move(*page.spot('mac', '13:00', THURSDAY))
    page.tab.mouse.wheel(60, 0)
    page.wait(lambda: across(page) != before and all_alike(page))
    label = page.day().locator('.label').first.bounding_box()
    assert label['x'] == page.day().locator('.scroll').bounding_box()['x']
    page.drag(page.spot('bill', '13:00'), page.spot('bill', '13:40'))
    page.wait(lambda: page.entries() == [('12:30', '14:30', 'Cart')])
    expect(page.block('Cart')).to_have_attribute('aria-label', re.compile('^12:30 to 14:30'))
    seen = across(page)
    assert seen != before and all_alike(page)
    page.press('Previous week')
    expect(page.day('2026-02-27')).to_be_visible()
    page.press('Next week')
    expect(page.block('Cart')).to_be_visible()
    assert across(page) == seen and all_alike(page)
    for _ in range(3):
        page.press('Zoom out')
    assert across(page) == [360, 1200]


def test_p19_two_fingers_zoom_on_a_phone(browser, world):
    traces(world)
    world.draft('15:00', '15:30', title='Short')
    page = Page(browser, world, viewport={'width': 390, 'height': 800}, has_touch=True,
                is_mobile=True)
    touch = page.context.new_cdp_session(page.tab)

    def fingers(*paths, steps=12):
        """Each finger goes from its first place to its second, as on a real screen."""
        def points(part):
            return [{'x': a + (c - a) * part, 'y': b + (d - b) * part, 'id': n}
                    for n, ((a, b), (c, d)) in enumerate(paths)]
        send = touch.send
        send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': points(0)})
        for step in range(1, steps + 1):
            send('Input.dispatchTouchEvent', {'type': 'touchMove',
                                              'touchPoints': points(step / steps)})
            page.tab.wait_for_timeout(16)
        send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        page.tab.wait_for_timeout(300)

    def under(x):
        box = page.lane('chats').bounding_box()
        return 360 + (x - box['x']) / box['width'] * 840
    try:
        page.open()
        page.lane('chats').scroll_into_view_if_needed()
        y = page.lane('chats').bounding_box()['y'] + 15
        width, middle = page.lane('chats').bounding_box()['width'], under(220)
        fingers(((190, y), (120, y)), ((250, y), (320, y)))
        assert page.lane('chats').bounding_box()['width'] > 2.5 * width
        assert abs(under(220) - middle) < 6 and all_alike(page)
        assert page.tab.evaluate('visualViewport.scale') == 1
        # One finger sideways moves in time, and up and down the page.
        there, top = under(220), page.tab.evaluate('scrollY')
        fingers(((300, y), (180, y)))
        assert under(220) > there + 15 and all_alike(page)
        assert page.tab.evaluate('scrollY') == top
        there = across(page)
        fingers(((220, y), (221, y - 150)))
        assert page.tab.evaluate('scrollY') > top + 80 and across(page) == there
        # A tap shows what hovering does, at the right time.
        page.lane('chats').evaluate("""lane => {     // 9:20 in the middle of the screen
            lane.closest('.scroll').scrollLeft = lane.clientWidth * 200 / 840 - 130;}""")
        page.wait(lambda: all_alike(page))
        box = page.lane('chats').bounding_box()
        page.tab.touchscreen.tap(box['x'] + box['width'] * 200 / 840, box['y'] + 15)
        expect(page.tab.locator('#tip')).to_contain_text('09:20 shop: hello')
        page.tab.evaluate('scrollTo(0, 0)')
        expect(page.tab.locator('#tip')).to_be_hidden()
        page.tab.get_by_role('button', name='Whole day').tap()
        assert across(page) == [360, 1200]
        assert page.day().locator('.scroll').evaluate(
            'one => one.scrollWidth === one.clientWidth')
        # Even the shortest entry is no wider than its time.
        assert page.block('Short').bounding_box()['width'] <= (
            page.lane('bill').bounding_box()['width'] / 28)
        page.tab.get_by_role('button', name='Zoom in').tap()
        assert across(page) != [360, 1200]
        assert page.faults == []
    finally:
        page.close()


def test_p16_text_is_never_run_as_html(world, page):
    bad = '<img src=x onerror="document.title=1"><b>bold'
    world.found['chats'] = [Trace('chats', 'm', at(FRIDAY, '09:00'), at(FRIDAY, '09:00'),
                                  'acme', bad)]
    world.run('fetch')
    world.draft('09:00', '10:00', title=bad)
    page.open().block('bold').click()
    expect(page.tab.locator('#why')).to_contain_text(bad)
    page.tab.keyboard.press('Escape')
    page.press('Send 1 h to Kimai')
    page.tab.mouse.move(*page.spot('mac', '09:02'))
    assert page.tab.locator('img').count() == 0
    assert page.tab.title() == 'TrackLater'


def test_p17_a_trial_copy_says_so(browser, trial):
    trial.draft()
    page = Page(browser, trial)
    try:
        page.open()
        expect(page.tab.locator('#notices')).to_contain_text('This is a trial copy')
        expect(page.tab.locator('#send')).to_be_disabled()
    finally:
        page.close()


def test_every_group_has_its_own_name_and_colour(world, page):
    groups = [f'group{n}' for n in range(12)]
    world.config = config.parse({**SETTINGS, 'KIMAI': {
        'global': SETTINGS['KIMAI']['global'],
        **{group: {'NAME': 'Acme Oy', 'PROJECTS': {'Site': ''}} for group in groups}}})
    world.start()
    page.server.app = world.app
    legend = page.open().tab.locator('.legend span')
    assert legend.all_inner_texts()[:12] == groups
    colours = legend.locator('i').evaluate_all(
        'all => all.slice(0, 13).map(one => getComputedStyle(one).backgroundColor)')
    assert len(set(colours)) == 13     # "no client" has its own too


def test_moving_between_weeks(world, page):
    world.draft('08:00', '09:00', day='2026-02-27', title='Before')
    page.open().press('Previous week')
    expect(page.block('Before', '2026-02-27')).to_be_visible()
    expect(page.tab.locator('#title')).to_have_text('23 Feb – 1 Mar 2026')
    page.tab.reload()
    expect(page.block('Before', '2026-02-27')).to_be_visible()
    twice = '(button) => { button.click(); button.click(); }'      # faster than a week loads
    page.tab.get_by_role('button', name='Next week').evaluate(twice)
    expect(page.tab.locator('#title')).to_have_text('9 Mar – 15 Mar 2026')
    page.press('This week')
    expect(page.tab.locator('.day')).to_have_count(7)
    expect(page.day('2026-02-27')).to_have_count(0)


def test_overlapping_entries_and_marks_at_other_hours_are_not_hidden(world, page):
    world.draft('08:00', '10:00')
    world.draft('09:00', '11:00', title='Over it')
    world.message(FRIDAY, '02:00', '09:00', '13:00', '13:10', '13:20')
    world.run('fetch')
    page.open()
    tops = [page.block(title).bounding_box()['y'] for title in ('Cart', 'Over it')]
    assert tops[1] - tops[0] > 38
    expect(page.day()).to_contain_text('Entries overlap')
    expect(page.day()).to_contain_text('1 at other hours')
    expect(page.lane('bill').locator('.open')).to_have_count(1)
