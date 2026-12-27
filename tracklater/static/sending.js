// The Send box. It sends exactly the entries, in the versions, that were there when it opened.
import {Refused, allEntries, call, state} from './state.js';
import {count, dayName, esc, hours} from './text.js';

const box = document.querySelector('#sending');
let batch = [], warnings = [], left = new Set(), busy = false;

export const toSend = () => allEntries().filter((item) => item.state === 'draft');
const long = (item) => (item.to - item.from) / 3600;
const name = (item) => `${dayName(item.day)} ${item.start}–${item.end}, ${item.title}`;
const picked = () => batch.filter((item) => !left.has(item.day));

function draw(problem = '') {
  const items = picked(), made = items.filter((item) => item.op === 'create');
  const customers = {};
  for (const item of made) customers[item.customer] = (customers[item.customer] || 0) + long(item);
  const days = [...new Set(batch.map((item) => item.day))];
  const other = items.filter((item) => item.op !== 'create');
  box.innerHTML = `<h2>Send ${count(items.length, 'entry', 'entries')} to Kimai?</h2>
    ${days.map((day) => {
    const mine = batch.filter((item) => item.day === day && item.op === 'create');
    return `<label><input type="checkbox" data-pick="${day}" ${left.has(day) ? '' : 'checked'}>
      <span class="grow">${dayName(day)}</span><span class="num">${
      hours(mine.reduce((sum, item) => sum + long(item), 0))}</span></label>`;
  }).join('')}<hr>${Object.entries(customers).map(([customer, sum]) => `<div class="line">
    <span class="grow">${esc(customer || 'No project')}</span><span class="num">${
    hours(sum)}</span></div>`).join('')}
    ${other.length ? `<p>In Kimai already:</p><ul>${other.map((item) => `<li>${
    item.op === 'delete' ? 'Delete' : 'Change'} ${esc(name({...item.base}))}${
    item.op === 'change' ? ` to ${esc(name(item))}, ${esc(item.name)}` : ''}</li>`).join('')}</ul>`
    : ''}
    ${warnings.length ? `<p><strong>Nothing is sent yet.</strong> Please look at this first:</p>${
    warnings.map((text) => `<p class="flag">${esc(text)}</p>`).join(' ')}` : ''}
    <div role="alert">${problem}</div>
    <div class="foot"><button data-send="no">Cancel</button><button class="main" data-send="yes" ${
    items.length ? '' : 'disabled'}>${warnings.length ? 'Send anyway' : 'Send'}</button></div>`;
}

export function openSending() {
  batch = toSend();
  warnings = [];
  left = new Set();
  draw();
  box.showModal();
}

async function send(done) {
  const items = picked();
  busy = true;
  box.querySelectorAll('button, input').forEach((one) => { one.disabled = true; });
  box.querySelector('[data-send=yes]').textContent = 'Sending…';
  let answer;
  try {
    answer = await call('POST', 'send', {
      drafts: items.map(({id, rev}) => ({id, rev})), accepted: warnings});
  } catch (error) {
    await done('');
    return tell([error.message, error instanceof Refused ? '' : 'It is not known whether the '
      + 'entries were sent. Look at the week before you send again.']);
  } finally {
    busy = false;
  }
  if (answer.warnings.length) {
    warnings = answer.warnings;
    return draw();
  }
  const reasons = {};   // many entries may be refused for the same reason
  for (const [id, why] of Object.entries(answer.refused)) {
    (reasons[why] ||= []).push(name(items.find((item) => item.id === +id)));
  }
  const refused = Object.entries(reasons).map(([why, names]) => [why, ...names].join('\n'));
  const unclear = answer.unclear
    ? 'Kimai gave no clear answer to one entry. It stays marked in the week. Read Kimai again to '
      + 'see whether it arrived.' : '';
  await done(answer.sent ? `${count(answer.sent, 'entry', 'entries')} sent to Kimai` : '');
  if (!refused.length && !unclear) return box.close();
  tell([`${answer.sent || 'Nothing'} sent, ${items.length - answer.sent - answer.unclear} not sent.`,
    ...refused, unclear]);
}

function tell(lines) {
  box.innerHTML = `<h2>Not everything was sent</h2><div role="alert">${lines.filter(Boolean)
    .map((text) => `<p class="lines">${esc(text)}</p>`).join('')}</div>
    <div class="foot"><button class="main" data-send="no">Close</button></div>`;
}

// `done(message)` reads the week again after something may have changed.
export function listen(done) {
  box.addEventListener('click', (event) => {
    const press = event.target.closest('[data-send]')?.dataset.send;
    if (press === 'no') box.close();
    if (press === 'yes') send(done);
  });
  box.addEventListener('change', (event) => {
    const day = event.target.dataset.pick;
    left[event.target.checked ? 'delete' : 'add'](day);
    warnings = [];   // they were about another choice of entries
    draw();
  });
  box.addEventListener('cancel', (event) => { if (busy) event.preventDefault(); });
}

export const sendLabel = () => {
  const items = toSend(), made = items.filter((item) => item.op === 'create');
  if (state.week.trial) return 'Trial copy: no sending';
  if (!items.length) return 'Nothing to send';
  return made.length === items.length
    ? `Send ${hours(made.reduce((sum, item) => sum + long(item), 0))} to Kimai`
    : `Send ${count(items.length, 'change')} to Kimai`;
};
