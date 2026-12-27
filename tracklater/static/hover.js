// The marks are too thin to hit one by one, so hovering shows what is near the pointer's time.
// On a phone a tap does the same.
import {SOURCES, dayOf, entries, state} from './state.js';
import {clock, esc, firstLine, minutes} from './text.js';
import {under} from './timeline.js';

const NEAR = 7, ROWS = 9;   // minutes from the pointer, rows shown
const tip = document.querySelector('#tip');

export const hide = () => { tip.hidden = true; };

export function hover(event) {
  const spot = (event.pointerType !== 'touch' || event.type === 'click') && under(event);
  if (!spot || !state.week) return hide();
  const {day, minute} = spot;
  const here = entries(dayOf(day)).filter((item) =>
    minutes(item.start) <= minute && minute < minutes(item.end));
  const traces = state.traces[day];
  const gap = (row) => Math.max(row.s - minute, minute - row.e, 0);
  const near = Array.isArray(traces) ? traces.filter((row) => gap(row) <= NEAR) : [];
  const shown = [...near].sort((a, b) => gap(a) - gap(b)).slice(0, ROWS)
    .sort((a, b) => a.s - b.s);
  if (!here.length && !near.length) return hide();
  tip.innerHTML = here.map((item) => `<div class="entry"><strong>${esc(item.title)}</strong><br>
    <span class="num">${item.start}–${item.end}</span> ${esc(item.name)}${
    item.reason ? `<br><span class="flag">${esc(item.reason)}</span>` : ''}</div>`).join('')
    + shown.map((row) => `<div class="one"><span class="dot" title="${SOURCES[row.source]}"
      style="background:var(--${row.source})"></span><span class="num mut">${row.start}</span> ${
      esc(firstLine(row.text))}</div>`).join('')
    + (near.length ? '' : `<span class="mut">${Array.isArray(traces)
      ? `Nothing around ${clock(minute)}` : 'The traces are not loaded'}</span>`)
    + (near.length > shown.length
      ? `<div class="mut">and ${near.length - shown.length} more</div>` : '');
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  tip.style.left = Math.max(8, Math.min(innerWidth - box.width - 8, event.clientX + 16)) + 'px';
  tip.style.top = (event.clientY + 20 + box.height > innerHeight
    ? Math.max(8, event.clientY - box.height - 14) : event.clientY + 20) + 'px';
}
