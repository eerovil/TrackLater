// Moving an entry and changing its length with the mouse. Everything lands on half-hours.
import {entry} from './state.js';
import {HALF, clock, minutes, snap} from './text.js';
import {ends, minuteAt, movable} from './timeline.js';

const STILL = 5;   // pixels the pointer may move before a press is a drag
let held = null;

export const dragging = () => Boolean(held?.moved);

export function press(event) {
  const block = event.target.closest('.block');
  if (!block || event.button || event.pointerType === 'touch') return;
  const item = entry(block.dataset.key);
  if (!item || !movable(item)) return;
  const lane = block.closest('.lane');
  held = {item, block, lane, x: event.clientX, from: minuteAt(lane, event.clientX), edge: event.target.dataset.edge, moved: false};
}

export function pull(event) {
  if (!held) return;
  const [first, last] = ends();
  const lane = document.elementsFromPoint(event.clientX, event.clientY)
    .find((one) => one.matches('.lane.bill')) || held.lane;
  const other = lane !== held.lane && !held.edge;
  if (!held.moved && !other && Math.abs(event.clientX - held.x) < STILL) return;
  if (!held.moved) {
    held.moved = true;
    held.ghost = held.block.cloneNode(true);
    held.ghost.classList.add('ghost');
    held.block.classList.add('lifted');
  }
  const by = minuteAt(held.lane, event.clientX) - held.from;   // right also if the row has moved
  let start = minutes(held.item.start), end = minutes(held.item.end);
  if (held.edge === 'start') start = Math.max(first, Math.min(snap(start + by), end - HALF));
  else if (held.edge) end = Math.min(last, Math.max(snap(end + by), start + HALF));
  else {
    const length = Math.max(HALF, snap(end - start));
    start = Math.max(first, Math.min(snap(start + by), last - length));
    end = start + length;
  }
  if (!held.edge) held.day = lane.dataset.day;
  Object.assign(held, {start, end});
  const target = held.edge ? held.lane : lane;
  if (held.ghost.parentNode !== target) target.append(held.ghost);
  held.ghost.style.left = `${(start - first) / (last - first) * 100}%`;
  held.ghost.style.width = `${(end - start) / (last - first) * 100}%`;
  held.ghost.querySelector('span').textContent = `${clock(start)}–${clock(end)}`;
}

function putBack(was) {
  was?.ghost?.remove();
  was?.block.classList.remove('lifted');
}

// Lets go. Gives the entry's key and its new times, or null when nothing changed.
export function drop() {
  const was = held;
  held = null;
  if (!was?.moved) return null;
  const now = {day: was.day || was.item.day, start: clock(was.start), end: clock(was.end)};
  const same = ['day', 'start', 'end'].every((name) => now[name] === was.item[name]);
  if (same) putBack(was);   // else the new times are drawn once they are saved
  return same ? null : {key: was.item.key, times: now};
}

export function letGo() {
  putBack(held);
  held = null;
}
