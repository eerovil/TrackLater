"""The database: copies of what the sources and Kimai say, and the person's drafts.

``traces``, ``fetches`` and ``billed`` can be fetched again. ``drafts`` cannot.
"""
import json
import os
import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

SCHEMA = '''
CREATE TABLE IF NOT EXISTS traces (
    source TEXT NOT NULL, id TEXT NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL,
    grp TEXT, seconds INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL,
    PRIMARY KEY (source, id));
CREATE INDEX IF NOT EXISTS traces_start ON traces (source, start);
CREATE TABLE IF NOT EXISTS fetches (
    source TEXT NOT NULL, day TEXT NOT NULL, at INTEGER, error TEXT,
    PRIMARY KEY (source, day));
CREATE TABLE IF NOT EXISTS billed (
    id INTEGER PRIMARY KEY, start INTEGER NOT NULL, end INTEGER NOT NULL,
    project TEXT, name TEXT NOT NULL, customer TEXT NOT NULL, title TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS billed_start ON billed (start);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    op TEXT NOT NULL CHECK (op IN ('create', 'change', 'delete')),
    state TEXT NOT NULL CHECK (state IN ('draft', 'left_out', 'sending')),
    start INTEGER NOT NULL, end INTEGER NOT NULL,
    project TEXT, title TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
    options TEXT NOT NULL DEFAULT '{}',
    kimai_id INTEGER UNIQUE, base TEXT,
    rev INTEGER NOT NULL DEFAULT 1, sent_at INTEGER, own INTEGER NOT NULL DEFAULT 0,
    CHECK (end > start), CHECK ((op = 'create') = (kimai_id IS NULL)));
CREATE INDEX IF NOT EXISTS drafts_start ON drafts (start);
'''


@dataclass(frozen=True)
class Trace:
    source: str
    id: str
    start: int
    end: int
    group: str | None
    text: str
    seconds: int = 0   # Mac use inside the trace


@dataclass(frozen=True)
class Billed:
    id: int
    start: int
    end: int
    project: str | None   # None when the settings do not know the project
    name: str
    customer: str
    title: str


@dataclass(frozen=True)
class Draft:
    start: int
    end: int
    project: str | None
    title: str
    op: str = 'create'
    state: str = 'draft'
    reason: str = ''
    options: dict[str, list[str]] = field(default_factory=dict)
    kimai_id: int | None = None
    base: Billed | None = None   # the entry in Kimai as it was when the change was made
    id: int = 0
    rev: int = 1
    sent_at: int | None = None
    own: bool = False            # made or changed by the person: a refill leaves it alone


class Conflict(Exception):
    """The draft is no longer what the caller thinks it is."""


def _draft(row: sqlite3.Row) -> Draft:
    data = dict(row)
    data['own'] = bool(data['own'])
    data['options'] = json.loads(data['options'])
    data['base'] = Billed(**json.loads(data['base'])) if data['base'] else None
    return Draft(**data)


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        with self._open() as db:
            db.executescript(SCHEMA)
        os.chmod(path, 0o600)   # window titles and chat texts

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute('PRAGMA journal_mode=WAL')
                yield db
        finally:
            db.close()

    # traces ---------------------------------------------------------------

    def save_traces(self, source: str, days: list[str], start: int, end: int,
                    traces: Iterable[Trace], error: str | None = None) -> None:
        """What a source said about a range. With an error the old traces stay, and the
        time of the last good fetch with them."""
        with self._open() as db:
            if error is None:
                db.execute('DELETE FROM traces WHERE source=? AND start>=? AND start<?',
                           (source, start, end))
            db.executemany(
                'INSERT OR REPLACE INTO traces (source, id, start, end, grp, seconds, text) '
                'VALUES (?,?,?,?,?,?,?)',
                [(source, t.id, t.start, t.end, t.group, t.seconds, t.text) for t in traces])
            self._fetched(db, source, days, error)

    def _fetched(self, db: sqlite3.Connection, source: str, days: list[str],
                 error: str | None) -> None:
        now = None if error else int(time.time())
        db.executemany(
            'INSERT INTO fetches (source, day, at, error) VALUES (?,?,?,?) ON CONFLICT '
            '(source, day) DO UPDATE SET at=coalesce(excluded.at, at), error=excluded.error',
            [(source, day, now, error) for day in days])

    def traces(self, start: int, end: int, source: str | None = None) -> list[Trace]:
        with self._open() as db:
            rows = db.execute(
                'SELECT source, id, start, end, grp, text, seconds FROM traces '
                'WHERE start<? AND (end>? OR start>=?) AND start>=? AND (? IS NULL OR source=?) '
                'ORDER BY start, id',
                (end, start, start, start - 86400, source, source)).fetchall()
        return [Trace(*row) for row in rows]

    def fetches(self, days: list[str]) -> dict[str, dict[str, dict[str, Any]]]:
        """{source: {day: {at, error}}}. A day that is missing was never read."""
        found: dict[str, dict[str, dict[str, Any]]] = {}
        with self._open() as db:
            for row in db.execute('SELECT * FROM fetches WHERE day>=? AND day<=?',
                                  (min(days), max(days))):
                found.setdefault(row['source'], {})[row['day']] = {
                    'at': row['at'], 'error': row['error']}
        return found

    def fetch_failed(self, source: str, days: list[str], error: str) -> None:
        with self._open() as db:
            self._fetched(db, source, days, error)

    # Kimai's entries --------------------------------------------------------

    def save_billed(self, days: list[str], start: int, end: int, rows: list[Billed]) -> None:
        with self._open() as db:
            db.execute('DELETE FROM billed WHERE start>=? AND start<?', (start, end))
            db.executemany('INSERT OR REPLACE INTO billed VALUES (?,?,?,?,?,?,?)',
                           [(b.id, b.start, b.end, b.project, b.name, b.customer, b.title)
                            for b in rows])
            self._fetched(db, 'kimai', days, None)

    def put_billed(self, entry_id: int, row: Billed | None) -> None:
        with self._open() as db:
            self._put_billed(db, entry_id, row)

    @staticmethod
    def _put_billed(db: sqlite3.Connection, entry_id: int, row: Billed | None) -> None:
        db.execute('DELETE FROM billed WHERE id=?', (entry_id,))
        if row:
            db.execute('INSERT INTO billed VALUES (?,?,?,?,?,?,?)',
                       (row.id, row.start, row.end, row.project, row.name, row.customer,
                        row.title))

    def billed(self, start: int, end: int) -> list[Billed]:
        with self._open() as db:
            rows = db.execute('SELECT * FROM billed WHERE start<? AND end>? ORDER BY start',
                              (end, start)).fetchall()
        return [Billed(*row) for row in rows]

    def billed_one(self, entry_id: int) -> Billed | None:
        with self._open() as db:
            row = db.execute('SELECT * FROM billed WHERE id=?', (entry_id,)).fetchone()
        return Billed(*row) if row else None

    # drafts -----------------------------------------------------------------

    def drafts(self, start: int = 0, end: int = 1 << 40) -> list[Draft]:
        with self._open() as db:
            rows = db.execute('SELECT * FROM drafts WHERE start<? AND end>? ORDER BY start, id',
                              (end, start)).fetchall()
        return [_draft(row) for row in rows]

    def draft(self, draft_id: int) -> Draft | None:
        with self._open() as db:
            row = db.execute('SELECT * FROM drafts WHERE id=?', (draft_id,)).fetchone()
        return _draft(row) if row else None

    def add_draft(self, draft: Draft) -> Draft:
        with self._open() as db:
            return replace(draft, id=self._insert(db, draft), rev=1)

    @staticmethod
    def _insert(db: sqlite3.Connection, d: Draft) -> int:
        try:
            cursor = db.execute(
                'INSERT INTO drafts (op, state, start, end, project, title, reason, options, '
                'kimai_id, base, own) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (d.op, d.state, d.start, d.end, d.project, d.title, d.reason,
                 json.dumps(d.options), d.kimai_id,
                 json.dumps(vars(d.base)) if d.base else None, d.own))
        except sqlite3.IntegrityError as error:
            raise Conflict('This entry already has a change waiting.') from error
        return int(cursor.lastrowid or 0)

    def edit_draft(self, draft: Draft) -> Draft:
        """Save the person's change over the row it was read from; refused if that row has
        moved on."""
        with self._open() as db:
            changed = db.execute(
                "UPDATE drafts SET op=?, state=?, start=?, end=?, project=?, title=?, reason=?, "
                "own=1, rev=rev+1 WHERE id=? AND rev=? AND state!='sending'",
                (draft.op, draft.state, draft.start, draft.end, draft.project, draft.title,
                 draft.reason, draft.id, draft.rev)).rowcount
        if not changed:
            raise Conflict('The entry was changed or sent meanwhile.')
        return replace(draft, rev=draft.rev + 1, own=True)

    def drop_draft(self, draft_id: int, rev: int) -> None:
        with self._open() as db:
            if not db.execute("DELETE FROM drafts WHERE id=? AND rev=? AND state!='sending'",
                              (draft_id, rev)).rowcount:
                raise Conflict('The entry was changed or sent meanwhile.')

    def replace_fill(self, start: int, end: int, drafts: list[Draft]) -> None:
        """A day's fresh fill in place of its earlier one. What the person made or changed
        stays, and so does anything being sent."""
        with self._open() as db:
            db.execute("DELETE FROM drafts WHERE own=0 AND op='create' AND state!='sending' "
                       "AND start>=? AND start<?", (start, end))
            for draft in drafts:
                self._insert(db, draft)

    # sending ----------------------------------------------------------------

    def claim(self, draft_id: int, rev: int) -> bool:
        """Mark a draft as being sent, saved before the request leaves. Only one caller wins."""
        with self._open() as db:
            return bool(db.execute(
                "UPDATE drafts SET state='sending', sent_at=? "
                "WHERE id=? AND rev=? AND state='draft'",
                (int(time.time()), draft_id, rev)).rowcount)

    def release(self, draft_id: int, reason: str = '') -> None:
        """Kimai did not take it: a draft again, and one the person has chosen to send."""
        with self._open() as db:
            db.execute("UPDATE drafts SET state='draft', sent_at=NULL, reason=?, own=1, rev=rev+1 "
                       "WHERE id=? AND state='sending'", (reason, draft_id))

    def sent(self, draft_id: int, entry_id: int, row: Billed | None) -> None:
        """Kimai has it: the draft goes and the entry takes its place, together."""
        with self._open() as db:
            db.execute('DELETE FROM drafts WHERE id=?', (draft_id,))
            self._put_billed(db, entry_id, row)
