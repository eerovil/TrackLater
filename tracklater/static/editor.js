// The panel for one entry. It is built once per entry, and then only what changed is refreshed,
// so that a saved change does not close a list, move the cursor or lose what is half typed.
import {allEntries, entry, state} from './state.js';
import {dayName, esc, firstLine, hours} from './text.js';

const panel = document.querySelector('#editor');
let built = '';

export const during = (item) => {
  const rows = state.traces[item.day];
  return Array.isArray(rows)
    ? rows.filter((row) => row.from < item.to && (row.from >= item.from || row.to > item.from)) : null;
};

function why(item) {
  const rows = during(item);
  if (!rows) return 'The traces are not loaded.';
  if (!rows.length) return 'No traces in these hours.';
  const best = [...rows.filter((row) => row.source === 'chats'),
    ...rows.filter((row) => row.source === 'git')].slice(0, 8).sort((a, b) => a.from - b.from);
  return best.map((row) => `<div class="one"><span class="num" style="color:var(--${row.source})">${
    row.start}</span> ${esc(firstLine(row.text))}</div>`).join('')
    + (rows.length > best.length ? `<div class="mut">and ${rows.length - best.length} more</div>` : '');
}

function projects(item) {
  const all = state.week.projects, likely = item.options?.projects || [];
  const option = (p) => `<option value="${esc(p.id)}">${esc(`${p.customer}: ${p.name}`)}</option>`;
  const known = all.some((p) => p.id === item.project);
  return (known ? '' : `<option value="">${
    esc(item.name ? `${item.customer}: ${item.name}` : 'Choose a project')}</option>`)
    + [...all.filter((p) => likely.includes(p.id)), ...all.filter((p) => !likely.includes(p.id))]
      .map(option).join('');
}

function status(item) {
  if (item.state === 'billed') return '<span class="mut">In Kimai. A change waits for Send.</span>';
  if (item.state === 'sending') {
    return `<span class="flag bad">Sent, no answer yet</span>
      <p class="small">Kimai gave no clear answer. Reading it again shows whether the entry
      arrived.</p><button data-do="fetch">Read again</button>`;
  }
  if (item.op === 'delete') return '<span class="flag">Will be deleted from Kimai at Send</span>';
  const was = item.base && `<span class="flag">Change waits for Send</span>
    <div class="small mut">In Kimai now: ${dayName(item.base.day)} ${item.base.start}–${
    item.base.end}, ${esc(item.base.name)}, ${esc(item.base.title)}</div>`;
  return (was || '') + (item.reason ? `<span class="flag">${esc(item.reason)}</span>` : '');
}

function buttons(item) {
  if (item.state === 'sending') return '';
  if (item.op === 'delete') return '<button class="main" data-do="undo">Keep it</button>';
  return (item.state === 'left_out' ? '<button class="main" data-do="back">Add back</button> ' : '')
    + (item.op === 'change' ? '<button data-do="undo">Undo the change</button> ' : '')
    + '<button class="danger" data-do="delete">Delete</button>';
}

function build(item) {
  const time = (name, label) => `<div><label for="${name}">${label}</label><div class="step">
    <button data-do="step" data-edge="${name}" data-by="-30" aria-label="${label} earlier">−</button>
    <input id="${name}" class="num" autocomplete="off" inputmode="numeric">
    <button data-do="step" data-edge="${name}" data-by="30" aria-label="${label} later">+</button>
    </div></div>`;
  panel.innerHTML = `<div class="line"><strong id="what"></strong><span class="grow"></span>
    <button class="link" data-do="close">Close</button></div><div id="status"></div>
    <fieldset style="border:0;padding:0;margin:0">
    <label for="entrytitle">Title</label><input id="entrytitle" list="titles" autocomplete="off">
    <datalist id="titles"></datalist>
    <label for="project">Project</label><select id="project">${projects(item)}</select>
    <div class="two">${time('start', 'Starts')}${time('end', 'Ends')}</div></fieldset>
    <div class="why"><strong>Behind this entry</strong><div id="why"></div></div>
    <div id="buttons"></div>`;
}

export function drawEditor() {
  const item = state.chosen && entry(state.chosen);
  panel.hidden = !item;
  if (!item) {
    state.chosen = null;
    built = '';
    return;
  }
  if (item.key !== built) build(item);
  built = item.key;
  panel.querySelector('fieldset').disabled = item.state === 'sending' || item.op === 'delete';
  panel.querySelector('#buttons').innerHTML = buttons(item);
  const set = (id, value) => {
    const field = panel.querySelector('#' + id);
    if (field !== document.activeElement) field.value = value;
  };
  set('entrytitle', item.title);
  set('project', state.week.projects.some((p) => p.id === item.project) ? item.project : '');
  set('start', item.start);
  set('end', item.end);
  const titles = [...(item.options?.titles || []),
    ...allEntries().filter((one) => one.project === item.project).map((one) => one.title)];
  panel.querySelector('#titles').innerHTML = [...new Set(titles)]
    .map((title) => `<option value="${esc(title)}">`).join('');
  panel.querySelector('#what').textContent =
    `${dayName(item.day)}, ${hours((item.to - item.from) / 3600)}`;
  panel.querySelector('#status').innerHTML = status(item);
  panel.querySelector('#why').innerHTML = why(item);
}
