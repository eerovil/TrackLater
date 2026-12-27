// How closely the days are looked at, and from which time on. All days share both, so that
// their hours stay under each other.
import {clock} from './text.js';
import {ends, minuteAt} from './timeline.js';

const LABEL = 84;       // width of the rows' names, as in style.css
const CLOSEST = 480;    // pixels for an hour
const PHONE = 56;       // pixels for an hour to begin with on a narrow screen
const STEPS = [[200, 15], [110, 30], [55, 60], [28, 120], [0, 240]];  // hour's pixels, mark every

const box = document.querySelector('#days');
let hour = innerWidth <= 760 ? PHONE : null;   // pixels for an hour, or null for the whole day
let left = hour && 8 * 60;   // the minute at the left edge (a phone opens at 8), null for the start
let shared = 0;         // the same in pixels, as every day has it now
let pinch = null;
let marked = '';

const days = () => [...box.querySelectorAll('.scroll')];
const length = () => (ends()[1] - ends()[0]) / 60;
const fit = (day) => (day.clientWidth - LABEL) / length();

function drawMarks(day) {
  const [first, last] = ends(), size = Math.max(hour || 0, fit(day));
  const step = STEPS.find(([from]) => size >= from)[1];
  const now = [first, last, step].join();
  if (now === marked && box.querySelector('.ticks').firstChild) return;
  marked = now;
  let lines = '', names = '';
  for (let m = first + 15; m < last; m += 15) {
    const at = `style="left:${(m - first) / (last - first) * 100}%"`;
    if (m % Math.min(step, 60) === 0) lines += `<u ${at}></u>`;
    if (m % step === 0) {
      names += `<span ${at}>${step < 60 ? clock(m % 1440) : m / 60 % 24}</span>`;
    }
  }
  for (const one of box.querySelectorAll('.ticks')) one.innerHTML = lines;
  for (const one of box.querySelectorAll('.axis')) one.innerHTML = names;
}

// Puts every day to the shared zoom and time. Also after the days have been drawn again.
export function applyZoom() {
  const all = days();
  if (!all.length) return;
  if (hour && hour <= fit(all[0]) * 1.01) hour = null;
  box.style.setProperty('--wide', hour ? `${LABEL + hour * length()}px` : '100%');
  drawMarks(all[0]);
  const wanted = left === null || !hour ? 0 : (left - ends()[0]) / 60 * hour;
  for (const day of all) day.scrollLeft = wanted;
  shared = all[0].scrollLeft;
}

const timeAt = (day, x) => minuteAt(day.querySelector('.lane'), x);

// Shows an hour in `size` pixels with `minute` at `x` on the screen.
function show(day, size, minute, x) {
  hour = Math.min(CLOSEST, size);
  if (hour <= fit(day) * 1.01) hour = null;
  left = hour && minute - (x - day.getBoundingClientRect().left - LABEL) / hour * 60;
  applyZoom();
}

const by = (day, factor, x) =>
  show(day, Math.max(hour || 0, fit(day)) * factor, timeAt(day, x), x);

export function zoomBy(factor) {
  const day = days()[0], at = day?.getBoundingClientRect();
  if (day) by(day, factor, (at.left + LABEL + at.right) / 2);
}

export function wholeDay() {
  hour = left = null;
  applyZoom();
}

// Moving one day sideways moves them all.
box.addEventListener('scroll', (event) => {
  const day = event.target;
  if (!hour || Math.abs(day.scrollLeft - shared) < 1) return;
  shared = day.scrollLeft;
  left = ends()[0] + shared / hour * 60;
  for (const other of days()) if (other !== day) other.scrollLeft = shared;
}, true);

// A trackpad's pinch comes as a wheel with Ctrl.
box.addEventListener('wheel', (event) => {
  const day = event.target.closest('.scroll');
  if (!day || !(event.ctrlKey || event.metaKey)) return;
  event.preventDefault();
  const turned = event.deltaY * (event.deltaMode ? 16 : 1);
  by(day, Math.exp(-Math.max(-30, Math.min(30, turned)) / 100), event.clientX);
}, {passive: false});

// Two fingers. The time that was between them stays between them.
const middle = ([a, b]) => (a.clientX + b.clientX) / 2;
const apart = ([a, b]) => Math.max(20, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY));

box.addEventListener('touchstart', (event) => {
  const day = event.target.closest('.scroll');
  pinch = null;
  if (!day || event.touches.length !== 2) return;
  event.preventDefault();
  pinch = {day, size: Math.max(hour || 0, fit(day)), apart: apart(event.touches),
    minute: timeAt(day, middle(event.touches))};
}, {passive: false});
box.addEventListener('touchmove', (event) => {
  if (!pinch || event.touches.length !== 2) return;
  if (event.cancelable) event.preventDefault();
  if (!pinch.day.isConnected) pinch.day = days()[0];   // drawn again meanwhile
  show(pinch.day, pinch.size * apart(event.touches) / pinch.apart, pinch.minute,
    middle(event.touches));
}, {passive: false});
for (const over of ['touchend', 'touchcancel']) {
  box.addEventListener(over, () => { pinch = null; });
}

// Safari on a Mac tells a trackpad's pinch in its own way.
let before = 1;
box.addEventListener('gesturestart', (event) => {
  if (!event.target.closest('.scroll')) return;
  event.preventDefault();
  before = 1;
});
box.addEventListener('gesturechange', (event) => {
  const day = event.target.closest('.scroll');
  if (!day) return;
  event.preventDefault();
  if (!pinch) by(day, event.scale / before, event.clientX);
  before = event.scale;
});

addEventListener('resize', applyZoom);
