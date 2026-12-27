// The days of the week, newest first, each with its rows on one clock.
import {SOURCES, dayOf, entries, isPast, state} from './state.js';
import {HALF, clock, count, dayName, esc, hours, minutes} from './text.js';

const NIGHT = 5 * 60;    // use before this hour does not widen the clock for the whole week
let first = 6 * 60, last = 20 * 60;   // the clock's ends, in minutes

export const ends = () => [first, last];
const percent = (m) => (m - first) / (last - first) * 100;
const place = (from, to, gap = 0) =>
  `left:${percent(from)}%;width:calc(${percent(to) - percent(from)}% - ${gap}px)`;

export function colour(project) {
  const groups = [...new Set(state.week.projects.map((p) => p.group))];
  const at = groups.indexOf((project || '').split(':')[0]);
  return at < 0 ? 'var(--none)' : `var(--c${at % 6})`;
}

function setClock() {
  const spans = state.week.days.flatMap((day) => [
    ...entries(day).map((item) => [minutes(item.start), minutes(item.end)]),
    ...(Array.isArray(state.traces[day.day]) ? state.traces[day.day] : [])
      .filter((row) => row.source !== 'git' && row.s >= NIGHT).map((row) => [row.s, row.e]),
  ]);
  first = Math.min(6, ...spans.map(([from]) => Math.floor(from / 60))) * 60;
  last = Math.max(20, ...spans.map(([, to]) => Math.ceil(to / 60))) * 60;
}

function note(item) {
  if (item.state === 'billed') return 'In Kimai';
  if (item.state === 'sending') return 'Sent, no answer yet';
  if (item.state === 'left_out') return `Left out. ${item.reason}`;
  if (item.op === 'delete') return 'To be deleted';
  return item.op === 'change' ? 'Change waits for Send' : item.name || 'Choose a project';
}

export const movable = (item) =>
  item.state === 'billed' || (item.state === 'draft' && item.op !== 'delete');

function block(item, line) {
  const kind = item.state === 'left_out' ? 'out' : item.state === 'sending' ? 'sending'
    : item.op === 'delete' ? 'deleted' : item.op === 'change' ? 'changed' : item.state;
  const edges = movable(item)
    ? '<div class="edge" data-edge="start"></div><div class="edge" data-edge="end"></div>' : '';
  return `<div class="block ${kind} ${state.chosen === item.key ? 'chosen' : ''}" tabindex="0"
    role="button" data-key="${item.key}" aria-label="${esc(
      `${item.start} to ${item.end}, ${item.title}, ${note(item)}`)}"
    style="${place(minutes(item.start), minutes(item.end), 1)};top:${3 + 44 * line}px;
    background:${colour(item.project)}"><b>${esc(item.title)}</b><span>${
    esc(note(item))}</span>${edges}</div>`;
}

// Entries over each other go on lines of their own, so that none is hidden.
function lines(items) {
  const busy = [];
  return items.map((item) => {
    let line = busy.findIndex((until) => until <= item.from);
    if (line < 0) line = busy.length;
    busy[line] = item.to;
    return line;
  });
}

function bill(day, grid) {
  const items = entries(day), at = lines(items);
  const moved = state.week.days.flatMap((d) => d.drafts).filter((draft) => draft.op === 'change'
    && draft.base.day === day.day && (draft.base.from !== draft.from || draft.base.to !== draft.to));
  return `<div class="lane bill" data-day="${day.day}" style="--deep:${Math.max(0, ...at) + 1}">${
    grid}${moved.map(({base}) =>
    `<div class="was" style="${place(minutes(base.start), minutes(base.end), 1)}"></div>`).join('')
  }${items.map((item, n) => block(item, at[n])).join('')}${day.uncovered.map((start) =>
    `<div class="open" style="${place(minutes(start), minutes(start) + HALF, 2)}"></div>`)
    .join('')}</div>`;
}

function marks(day, source, grid) {
  const all = state.traces[day.day];
  let inside = '', hidden = 0;
  if (!all) inside = '<span class="say mut">Loading…</span>';
  else if (all.error) inside = `<span class="say flag bad">${esc(all.error)}</span>`;
  else {
    const rows = all.filter((row) => row.source === source);
    const shown = rows.filter((row) => row.e >= first && row.s < last);
    hidden = rows.length - shown.length;
    inside = shown.map((row) => `<i style="left:${percent(row.s)}%;width:max(3px,${
      percent(row.e) - percent(row.s)}%);background:${colour(row.group)}"></i>`).join('');
  }
  return `<div class="label">${SOURCES[source]}${
    hidden ? `<small>${hidden} at other hours</small>` : ''}</div>
    <div class="lane" data-day="${day.day}" data-source="${source}">${grid}${inside}</div>`;
}

// Which sources have not been read for a day, or failed.
export function unread(day) {
  if (day > state.week.today) return [];
  return Object.keys(SOURCES).map((source) => ({source, ...state.week.fetches[source]?.[day]}))
    .filter((read) => read.error || !read.at);
}

function flags(day) {
  const missing = unread(day.day), never = missing.filter((read) => !read.error);
  const found = [...day.warnings];
  const bad = missing.filter((read) => read.error)
    .map((read) => `${SOURCES[read.source]} could not be read`);
  if (never.length === 4) found.push('Not read yet');
  else found.push(...never.map((read) => `${SOURCES[read.source]} not read yet`));
  const sending = day.drafts.filter((draft) => draft.state === 'sending').length;
  if (sending) bad.push(`${count(sending, 'entry', 'entries')} sent without a clear answer`);
  if (!state.job?.running) {
    bad.push(...(state.job?.notes || []).filter((text) => text.startsWith(day.day + ': '))
      .map((text) => text.slice(day.day.length + 2)));
  }
  return bad.map((text) => `<span class="flag bad">${esc(text)}</span>`).join('')
    + found.map((text) => `<span class="flag">${esc(text)}</span>`).join('');
}

function section(day, grid, axis) {
  const waiting = day.hours !== day.hours_in_kimai
    ? `, now ${hours(day.hours_in_kimai)} in Kimai` : '';
  const filled = day.billed.length + day.drafts.length;
  return `<section class="day" data-section="${day.day}"><div class="dayhead">
    <h2>${dayName(day.day)}</h2><span class="num">${hours(day.hours)}<span class="mut small">${
    waiting}</span></span>${flags(day)}<span class="grow"></span>${isPast(day.day)
    ? `<button class="link" data-do="fillday" data-day="${day.day}"
      title="Replaces only drafts you have not touched" ${
      state.job?.running ? 'disabled' : ''}>${filled ? 'Fill again' : 'Fill'}</button>` : ''}
    <button class="link" data-do="add" data-day="${day.day}">Add entry</button></div>
    <div class="scroll"><div class="rows">${marks(day, 'mac', grid)}${marks(day, 'git', grid)}
    <div class="label">Billed</div>${bill(day, grid)}${marks(day, 'chats', grid)}
    <div></div><div class="axis num">${axis}</div></div></div></section>`;
}

function legend() {
  const groups = new Map(state.week.projects.map((p) => [p.group, p.customer]));
  return `<div class="legend small mut">${[...groups].map(([group, customer]) =>
    `<span><i style="background:${colour(group)}"></i>${esc(customer)}</span>`).join('')}
    <span><i style="background:var(--none)"></i>no client</span>
    <span>Striped: left out by the checks</span>
    <span><i style="background:var(--warn);height:5px;margin-bottom:2px"></i>your messages, but
    nothing billed</span></div>`;
}

export function drawDays() {
  setClock();
  let grid = '', axis = '';
  for (let m = first + 60; m < last; m += 60) {
    grid += `<u style="left:${percent(m)}%"></u>`;
    if (m / 60 % 2 === 0) axis += `<span style="left:${percent(m)}%">${m / 60 % 24}</span>`;
  }
  const box = document.querySelector('#days');
  const scrolled = [...box.querySelectorAll('[data-section]')].map((one) =>
    [one.dataset.section, one.querySelector('.scroll').scrollLeft]);
  const focused = box.contains(document.activeElement)
    ? document.activeElement.dataset.key : null;
  box.innerHTML = legend() + [...state.week.days].reverse()
    .map((day) => section(day, grid, axis)).join('')
    + `<p class="mut small">With a mouse: drag an entry to move it, drag its edge to change its
    length, double-click the Billed row to add one. Click any other row for its raw data.
    On a phone: swipe a day sideways, tap an entry to change it.</p>`;
  for (const [day, left] of scrolled) {
    const section = box.querySelector(`[data-section="${day}"] .scroll`);
    if (section) section.scrollLeft = left;
  }
  if (focused) box.querySelector(`[data-key="${focused}"]`)?.focus({preventScroll: true});
}

// The day and minute under the pointer, when it is on a row.
export function under(event) {
  const lane = event.target.closest?.('.lane');
  if (!lane) return null;
  const box = lane.getBoundingClientRect();
  const at = first + (event.clientX - box.left) / box.width * (last - first);
  return {lane, day: lane.dataset.day, minute: Math.max(first, Math.min(last - 1, Math.floor(at)))};
}

// The free hour, or the free part of it, around a minute of a day.
export function freeSpot(day, minute) {
  const items = entries(dayOf(day)).filter((item) => item.state !== 'left_out');
  const before = items.filter((item) => minutes(item.end) <= minute).map((i) => minutes(i.end));
  const after = items.filter((item) => minutes(item.start) > minute).map((i) => minutes(i.start));
  const start = Math.max(Math.floor(minute / HALF) * HALF, ...before);
  return {day, start: clock(start), end: clock(Math.min(start + 2 * HALF, ...after))};
}
