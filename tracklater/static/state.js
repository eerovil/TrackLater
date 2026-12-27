// What the page knows, and the only way it talks to the server.

export const SOURCES = {mac: 'Mac use', git: 'Commits', chats: 'Messages', kimai: 'Kimai'};

export const state = {
  day: '',          // a day in the open week, or '' for this week
  week: null,       // the server's answer for that week
  traces: {},       // day -> its raw rows, or {error}
  job: null,        // the running or last fetch or fill
  chosen: null,     // key of the entry in the editor
  raw: null,        // what the raw data panel shows
  failed: '',       // why the week could not be read
};

export class Refused extends Error {}   // the server answered, and said no

export async function call(method, path, data) {
  let answer, body;
  try {
    answer = await fetch('/api/' + path, {
      method, body: data && JSON.stringify(data),
      headers: data ? {'Content-Type': 'application/json'} : {}});
    body = await answer.json();
  } catch {
    throw new Error('TrackLater does not answer.');
  }
  if (!answer.ok) throw new Refused(body.error || `Error ${answer.status}`);
  return body;
}

// An entry keeps its key when a change to it is added or undone.
const keyOf = (row) => row.kimai_id ? 'k' + row.kimai_id : 'd' + row.id;

export function entries(day) {
  return [
    ...day.billed.map((row) => ({...row, day: day.day, key: 'k' + row.id, state: 'billed'})),
    ...day.drafts.map((row) => ({...row, key: keyOf(row)})),
  ].sort((a, b) => a.from - b.from);
}

export const allEntries = () => state.week ? state.week.days.flatMap(entries) : [];
export const entry = (key) => allEntries().find((item) => item.key === key);
export const dayOf = (day) => state.week?.days.find((one) => one.day === day);
export const isPast = (day) => day < state.week.today;
