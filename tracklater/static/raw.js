// The raw data of a day: every message, commit and stretch of Mac use, with search and filters.
import {SOURCES, state} from './state.js';
import {clock, dayName, esc} from './text.js';

const panel = document.querySelector('#raw');
const KINDS = ['chats', 'mac', 'git'];

export const openRaw = (day, from = null, to = null) => {
  state.raw = {day, from, to, words: '', off: new Set()};
};

function rows() {
  const {day, from, to, words, off} = state.raw, wanted = words.toLowerCase();
  return state.traces[day].filter((row) => !off.has(row.source)
    && (from === null || (row.s < to && (row.s >= from || row.e > from)))
    && `${row.text} ${row.group || ''}`.toLowerCase().includes(wanted));
}

export function drawRows() {
  const all = state.traces[state.raw.day], list = panel.querySelector('#rows');
  if (!Array.isArray(all)) {
    list.innerHTML = all?.error ? `<p class="flag bad">${esc(all.error)}</p>`
      : '<p class="mut">Loading…</p>';
    return;
  }
  let hour = null;
  list.innerHTML = rows().map((row) => {
    const now = row.start.split(':')[0], head = now === hour ? '' : `<h3>${now}:00</h3>`;
    hour = now;
    return `${head}<div class="trace"><span class="num mut">${row.start}${
      row.source === 'mac' ? '–' + row.end : ''}</span><p data-do="whole"><span class="dot"
      style="background:var(--${row.source})"></span>${esc(row.text) || '(no title)'}</p>
      <span class="mut small">${esc(row.group || 'no client')}</span></div>`;
  }).join('') || '<p class="mut">Nothing here.</p>';
}

export function drawRaw() {
  panel.hidden = !state.raw;
  if (!state.raw) return;
  const {day, from, to, words, off} = state.raw, all = state.traces[day];
  const typing = document.activeElement?.id === 'search';
  panel.innerHTML = `<div class="rawhead"><div class="line"><strong>Raw data, ${dayName(day)}
    </strong><span class="grow"></span>
    <button data-do="rawday" data-by="-1" aria-label="Previous day">‹</button>
    <button data-do="rawday" data-by="1" aria-label="Next day">›</button>
    <button data-do="rawclose">Close</button></div><div class="chips">${KINDS.map((kind) =>
    `<button data-do="rawkind" data-kind="${kind}" aria-pressed="${!off.has(kind)}"><span
      class="dot" style="background:var(--${kind})"></span>${SOURCES[kind]} ${Array.isArray(all)
      ? all.filter((row) => row.source === kind).length : ''}</button>`).join('')}${
    from === null ? '' : `<button data-do="rawall">${clock(from)}–${clock(to)} only ×</button>`}
    </div><input id="search" type="search" placeholder="Search" aria-label="Search the raw data"
    value="${esc(words)}"></div><div id="rows"></div>`;
  if (typing) panel.querySelector('#search').focus();
  drawRows();
}
