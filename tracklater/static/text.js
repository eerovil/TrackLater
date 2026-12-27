// Clocks, dates and text for people. A clock is "HH:MM" and may pass "24:00".

export const HALF = 30;

export const minutes = (clock) => {
  const [hour, minute] = clock.split(':').map(Number);
  return hour * 60 + minute;
};
export const clock = (m) =>
  `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
export const snap = (m) => Math.round(m / HALF) * HALF;
export const hours = (h) => `${+h.toFixed(2)} h`;
export const count = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

const noon = (day) => new Date(day + 'T12:00:00Z');
const dated = (day, options) =>
  noon(day).toLocaleDateString('en-GB', {timeZone: 'UTC', ...options}).replace(',', '');
export const dayName = (day) => dated(day, {weekday: 'short', day: 'numeric', month: 'short'});
export const fullDate = (day) => dated(day, {day: 'numeric', month: 'short', year: 'numeric'});
export const later = (day, by) => new Date(+noon(day) + by * 864e5).toISOString().slice(0, 10);
export const moment = (seconds, timeZone) => new Date(seconds * 1000).toLocaleString('en-GB', {
  timeZone, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});

export const esc = (text) =>
  String(text ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
export const firstLine = (text) => text.split('\n')[0] || '(no title)';
