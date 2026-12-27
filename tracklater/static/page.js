// Puts the page together: reads the week, answers the buttons, and saves what the person changes.
import {SOURCES, Refused, allEntries, call, dayOf, entries, entry, state} from './state.js';
import {clock, count, dayName, esc, fullDate, hours, later, minutes, moment, HALF} from './text.js';
import {drawDays, freeSpot, under, unread} from './timeline.js';
import {dragging, drop, letGo, press, pull} from './drag.js';
import {drawEditor} from './editor.js';
import {drawRaw, drawRows, openRaw} from './raw.js';
import {applyZoom, wholeDay, zoomBy} from './zoom.js';
import {hide, hover} from './hover.js';
import {listen, openSending, sendLabel, toSend} from './sending.js';

const $ = (name) => document.querySelector(name);
const DISMISSED = 'tracklater-dismissed';
let asked = 0;            // the newest week asked for: an older answer is dropped
let pressed = false;      // while a button is down nothing is redrawn, or its click would be lost
let waiting = false;      // something to draw once it is up
let saving = Promise.resolve();

// Drawing ---------------------------------------------------------------------

function draw() {
  waiting = pressed;
  if (pressed) return;
  drawHead();
  drawNotices();
  if (state.week) {
    drawDays();
    applyZoom();
    drawEditor();
  }
  drawRaw();
}

function drawHead() {
  const {week, job} = state;
  $('#send').disabled = !week || week.trial || !toSend().length;
  $('#fill').disabled = !week || job?.running || week.days[0].day >= week.today;
  $('[data-do=fetch]').disabled = !week || job?.running;
  if (!week) return;
  $('#title').textContent = `${dayName(week.days[0].day).replace(/^\w+ /, '')} – ${
    fullDate(week.days[6].day)}`;
  $('#send').textContent = sendLabel();
  const times = Object.values(week.fetches).flatMap((days) => Object.values(days))
    .map((read) => read.at).filter(Boolean);
  $('#read').textContent = times.length
    ? `Read ${moment(Math.max(...times), week.timezone)}` : '';
  drawMeters();
}

function drawMeters() {
  const {months, limits} = state.week, limited = Object.keys(limits.month);
  $('#meters').innerHTML = months.map(({month, customers, warnings}) => {
    const name = new Date(month + '-15').toLocaleDateString('en-GB', {month: 'long'});
    const others = Object.entries(customers).filter(([customer]) => !limited.includes(customer));
    return limited.map((customer) => {
      const {target, max} = limits.month[customer], after = customers[customer]?.hours || 0;
      const top = Math.max(max, after, 1), over = after > target;
      return `<div class="meter">${esc(customer)}, ${name}: <span class="num">${hours(after)}
        </span> of ${hours(target)}<div class="track"><i style="width:${after / top * 100}%;
        background:var(${after > max ? '--bad' : over ? '--warn' : '--acc'})"></i>
        <b style="left:${target / top * 100}%"></b></div></div>`;
    }).join('') + (others.length ? `<div>${name}: ${others.map(([customer, sum]) =>
      `${esc(customer || 'No project')} <span class="num">${hours(sum.hours)}</span>`)
      .join(', ')}</div>` : '')
      + warnings.map((text) => `<div><span class="flag">${esc(text)}</span></div>`).join('');
  }).join('') + (limited.length ? '' : '<div>No month limits in the settings</div>');
}

const noteKey = (job) => JSON.stringify([job.kind, job.days, job.notes]);

function drawNotices() {
  const {week, job, failed} = state, found = [];
  const add = (kind, text, button = '') =>
    found.push(`<div class="notice ${kind}"><span>${text}</span>${button}</div>`);
  // A source that failed on a shown day has its own, longer lasting notice below.
  const told = Object.entries(week?.fetches || {}).flatMap(([source, days]) =>
    Object.values(days).map((read) => `${source}: ${read.error}`));
  const notes = (job?.notes || []).filter((text) => !told.includes(text));
  const again = '<button data-do="fetch">Read again</button>';
  if (failed) add('bad', esc(failed), '<button data-do="reload">Try again</button>');
  if (week?.trial) add('warn', 'This is a trial copy. It never writes to Kimai.');
  if (job?.running) {
    add('', job.cancelled ? 'Stopping…' : `${esc(job.doing || 'Starting')}${
      job.kind === 'fill' ? ` (${job.done} of ${count(job.days.length, 'day')} done)` : ''}…`,
    job.cancelled ? '' : '<button data-do="cancel">Cancel</button>');
  } else if (notes.length && localStorage.getItem(DISMISSED) !== noteKey(job)) {
    add('warn', `<strong>${job.kind === 'fill' ? 'Filling' : 'Reading'} did not go all the way</strong>
      ${notes.map((text) => `<br>${esc(text)}`).join('')}`,
    '<button data-do="dismiss">Close</button>');
  }
  if (week && !job?.running) {
    const errors = new Map();   // the same error on many days is told once
    let never = 0;
    for (const {day} of week.days) {
      const missing = unread(day);
      if (missing.length === 4 && missing.every((read) => !read.error)) never += 1;
      for (const read of missing.filter((one) => one.error)) {
        const key = `${SOURCES[read.source]} could not be read: ${read.error}`;
        const last = read.at ? ` (older data from ${moment(read.at, week.timezone)})` : '';
        errors.set(key, [...errors.get(key) || [], dayName(day) + last]);
      }
    }
    for (const [text, days] of errors) add('bad', `${esc(text)}<br>${days.join(', ')}`, again);
    if (never) add('', `${count(never, 'day')} of this week ${
      never === 1 ? 'has' : 'have'} not been read yet.`, again);
    const unclear = allEntries().filter((item) => item.state === 'sending').length;
    if (unclear) {
      add('bad', `${count(unclear, 'entry', 'entries')} went to Kimai without a clear answer.
        Reading Kimai again shows whether it arrived.`, again);
    }
  }
  const box = $('#notices'), html = found.join('');
  if (box.dataset.html !== html) box.innerHTML = box.dataset.html = html;
}

let hiding;
function toast(text) {
  if (!text) return;
  $('#toast').textContent = text;
  $('#toast').hidden = false;
  clearTimeout(hiding);
  hiding = setTimeout(() => { $('#toast').hidden = true; }, 5000);
}

// Reading ---------------------------------------------------------------------

async function readWeek() {
  const turn = ++asked;
  try {
    const {job, ...week} = await call('GET', 'week?day=' + state.day);
    if (turn !== asked) return;
    Object.assign(state, {week, job, failed: ''});
  } catch (error) {
    if (turn !== asked) return;
    state.failed = `The week could not be read. ${error.message}`;
  }
  draw();
  watch();
}

async function readTraces(day) {
  let rows;
  try {
    rows = (await call('GET', 'traces?day=' + day)).traces;
    for (const row of rows) Object.assign(row, {s: minutes(row.start), e: minutes(row.end)});
  } catch (error) {
    rows = {error: `The raw data could not be loaded. ${error.message}`};
  }
  state.traces[day] = rows;
}

async function readAll() {
  await readWeek();
  if (!state.week) return;
  await Promise.all(state.week.days.map(({day}) => readTraces(day)));
  draw();
}

let watching = false;
async function watch() {
  if (watching || !state.job?.running) return;
  watching = true;
  let done = state.job.done;
  while (state.job.running) {
    await new Promise((next) => { setTimeout(next, 700); });
    try {
      state.job = (await call('GET', 'job')).job || {...state.job, running: false};
      state.failed = '';
    } catch (error) {
      state.failed = `${error.message} The work may have stopped.`;
    }
    if (state.job.done !== done) {
      done = state.job.done;
      await readWeek();
    } else draw();
  }
  watching = false;
  await readAll();
}

async function go(day) {
  await saving;
  Object.assign(state, {day, chosen: null, raw: null});
  history.replaceState(null, '', day ? '#' + day : location.pathname);
  return readAll();
}

// Saving ----------------------------------------------------------------------

// Changes leave one at a time, each made from what the one before it left behind.
function save(work, done = '') {
  saving = saving.then(async () => {
    try {
      const chosen = await work();
      if (chosen !== undefined) state.chosen = chosen;
      toast(done);
    } catch (error) {
      toast(error instanceof Refused ? error.message : `${error.message} The change may not be saved.`);
    }
    await readWeek();
  });
  return saving;
}

const change = (key, fields, done) => save(async () => {
  const item = entry(key);
  if (!item) return null;
  const data = typeof fields === 'function' ? fields(item) : fields;
  if (!data) return undefined;
  if (item.state === 'billed') await call('POST', 'kimai/' + item.id, data);
  else await call('POST', 'drafts/' + item.id, {rev: item.rev, ...data});
  return undefined;
}, done);

const add = (spot) => save(async () => 'd' + (await call('POST', 'drafts', spot)).draft.id);

const remove = (key, wholly) => save(async () => {
  const item = entry(key);
  if (!item) return null;
  if (item.state !== 'billed') await call('DELETE', 'drafts/' + item.id, {rev: item.rev});
  if (item.state !== 'billed' && !(wholly && item.kimai_id)) return item.kimai_id ? undefined : null;
  await call('POST', 'kimai/' + (item.kimai_id || item.id), {delete: true});
  return undefined;
});

async function start(kind, data) {
  await saving;   // so that a fill sees what was just typed
  try {
    state.job = (await call('POST', kind, data)).job;
  } catch (error) {
    toast(error.message);
  }
  draw();
  watch();
}

const step = (item, edge, by) => {
  const times = {start: minutes(item.start), end: minutes(item.end)};
  times[edge] += by;
  if (times.start < 0 || times.end - times.start < HALF) return null;
  return {day: item.day, start: clock(times.start), end: clock(times.end)};
};

// What the buttons do -----------------------------------------------------------

const actions = {
  week: ({by}) => go(later(state.week?.days[0].day || state.day, +by)),
  today: () => go(''),
  zoom: ({by}) => zoomBy(+by),
  wholeday: wholeDay,
  reload: () => readAll(),
  fetch: () => start('fetch', {first: state.week.days[0].day, last: state.week.days[6].day}),
  fill: () => start('fill', {first: state.week.days[0].day,
    last: state.week.days.filter(({day}) => day < state.week.today).at(-1).day}),
  fillday: ({day}) => start('fill', {first: day, last: day, replace: true}),
  cancel: () => start('cancel', {}),
  dismiss: () => { localStorage.setItem(DISMISSED, noteKey(state.job)); draw(); },
  send: () => saving.then(openSending),
  add: ({day}) => {
    const ended = entries(dayOf(day)).filter((item) => item.state !== 'left_out')
      .map((item) => minutes(item.end));
    return add(freeSpot(day, Math.min(23 * 60, Math.max(ended.length ? 0 : 9 * 60, ...ended))));
  },
  close: () => { state.chosen = null; draw(); },
  step: ({edge, by}) => change(state.chosen, (item) => step(item, edge, +by)),
  back: () => change(state.chosen, {left_out: false}, 'Added back as a draft'),
  undo: () => remove(state.chosen, false),
  delete: () => remove(state.chosen, true),
  rawentry: () => {
    const item = entry(state.chosen);
    openRaw(item.day, minutes(item.start), minutes(item.end));
    drawRaw();
  },
  rawclose: () => { state.raw = null; drawRaw(); },
  rawall: () => { state.raw.from = null; drawRaw(); },
  rawkind: ({kind}) => {
    state.raw.off[state.raw.off.has(kind) ? 'delete' : 'add'](kind);
    drawRaw();
  },
  rawday: async ({by}) => {
    const day = later(state.raw.day, +by);
    Object.assign(state.raw, {day, from: null});
    drawRaw();
    if (!Array.isArray(state.traces[day])) await readTraces(day);
    if (state.raw?.day === day) drawRaw();
  },
  whole: (_, element) => element.classList.toggle('all'),
};

document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-do]');
  if (button) return actions[button.dataset.do](button.dataset, button);
  const block = event.target.closest('.block');
  if (block) {
    state.chosen = block.dataset.key;
    return draw();
  }
  const spot = under(event);
  if (!spot || spot.lane.matches('.bill')) return undefined;
  hide();
  const from = Math.floor(spot.minute / HALF) * HALF;
  openRaw(spot.day, from, from + HALF);
  return drawRaw();
});

document.addEventListener('dblclick', (event) => {
  const spot = !event.target.closest('.block') && under(event);
  if (spot && spot.lane.matches('.bill')) add(freeSpot(spot.day, spot.minute));
});

document.addEventListener('change', (event) => {
  const {id, value} = event.target, key = state.chosen;
  if (!key) return;
  if (id === 'entrytitle' && !value.trim()) draw();   // an entry keeps its old title
  else if (id === 'entrytitle') change(key, {title: value});
  else if (id === 'project' && value) change(key, {project: value});
  else if (id === 'start' || id === 'end') {
    change(key, (item) => ({day: item.day, start: item.start, end: item.end,
      [id]: value.trim().replace('.', ':')}));
  }
});

document.addEventListener('input', (event) => {
  if (event.target.id !== 'search') return;
  state.raw.words = event.target.value;
  drawRows();
});

document.addEventListener('keydown', (event) => {
  const block = event.target.closest?.('.block');
  if (block && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault();
    block.click();
  }
  if (event.key !== 'Escape' || $('#sending').open) return;
  if (state.raw) state.raw = null;
  else state.chosen = null;
  draw();
});

// The mouse ---------------------------------------------------------------------

document.addEventListener('pointerdown', (event) => {
  pressed = true;
  hide();
  press(event);
});
document.addEventListener('pointermove', (event) => {
  pull(event);
  if (dragging() || state.raw || event.buttons) hide();
  else hover(event);
});

function release(event) {
  const moved = event.type === 'pointerup' ? drop() : letGo();
  // After the click that follows, so that it finds the button it was meant for.
  setTimeout(() => {
    pressed = false;
    if (moved) change(moved.key, moved.times);
    else if (waiting) draw();
  });
}
document.addEventListener('pointerup', release);
document.addEventListener('pointercancel', release);
document.addEventListener('pointerleave', hide);
addEventListener('scroll', hide, true);

listen(async (message) => {
  toast(message);
  state.chosen = null;
  await readWeek();
});
addEventListener('hashchange', () => go(location.hash.slice(1)));
go(location.hash.slice(1));
