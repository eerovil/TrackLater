"""Kimai's web API: the one place that can change real records.

Kimai takes and gives local times. Entries still running have no end and are left out.
"""
import re
from datetime import datetime
from typing import Any

import requests

from .config import Config
from .store import Billed, Draft
from .times import Clock

TIMEOUT = 30
PAGE = 500


class KimaiError(Exception):
    """Kimai said no, or could not be read. Nothing was changed."""


class Unclear(Exception):
    """A change was sent and no clear answer came: it may or may not have been made."""


class Kimai:
    def __init__(self, config: Config, clock: Clock) -> None:
        self.config = config
        self.clock = clock
        self._projects: dict[int, tuple[str, str]] = {}   # Kimai id -> (name, customer)
        self._activities: dict[int, int] = {}

    def _call(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        reading = method == 'GET'
        if self.config.trial and not reading:
            raise KimaiError('This is a trial copy: it never writes to Kimai.')
        try:
            reply = requests.request(
                method, f'{self.config.kimai_url}/api/{path}', timeout=TIMEOUT,
                headers={'Authorization': f'Bearer {self.config.kimai_key}'},
                allow_redirects=reading, **kwargs)
        except requests.RequestException as error:
            if reading:
                raise KimaiError(f'Kimai did not answer ({type(error).__name__})') from error
            raise Unclear from error
        if not reading and (reply.status_code >= 500 or 300 <= reply.status_code < 400):
            raise Unclear
        return reply

    def _json(self, reply: requests.Response) -> Any:
        if not reply.ok:
            detail = re.sub(r'\s+', ' ', reply.text)[:200].replace(self.config.kimai_key, '…')
            raise KimaiError(f'Kimai refused ({reply.status_code}): {detail}')
        try:
            return reply.json()
        except ValueError as error:   # a sign-in page, for one
            raise KimaiError('Kimai gave an answer that is not data') from error

    def _all(self, path: str, **params: Any) -> list[dict]:
        rows: list[dict] = []
        page = 1
        while True:
            reply = self._call('GET', path, params={**params, 'page': page, 'size': PAGE})
            if reply.status_code == 404 and page > 1:   # one page past the last
                return rows
            batch = self._json(reply)
            rows += batch
            if len(batch) < PAGE:
                return rows
            page += 1

    def load_projects(self) -> None:
        customers = {c['id']: c['name'] for c in self._all('customers', visible=3)}
        self._projects = {
            p['id']: (p['name'], customers.get(p['customer'], ''))
            for p in self._all('projects', visible=3, ignoreDates=1)}

    def _row(self, data: dict) -> Billed:
        name, customer = self._projects.get(data['project'], ('Unknown project', ''))
        known = next((p for p in self.config.projects
                      if (p.name, p.customer) == (name, customer)), None)
        return Billed(int(data['id']), self._time(data['begin']), self._time(data['end']),
                      known.id if known else None, name, customer,
                      (data.get('description') or '').strip())

    @staticmethod
    def _time(value: str) -> int:
        return int(datetime.fromisoformat(value).timestamp())

    def read(self, start: int, end: int) -> list[Billed]:
        """Finished entries that begin in the range."""
        self.load_projects()
        rows = self._all('timesheets', begin=self._local(start), end=self._local(end),
                         orderBy='begin', order='ASC')
        return [entry for entry in (self._row(row) for row in rows if row.get('end'))
                if start <= entry.start < end]

    def one(self, entry_id: int) -> Billed | None:
        reply = self._call('GET', f'timesheets/{entry_id}')
        if reply.status_code == 404:
            return None
        if not self._projects:
            self.load_projects()
        data = self._json(reply)
        # The single entry may carry its whole project instead of the id.
        if isinstance(data['project'], dict):
            data = {**data, 'project': data['project']['id']}
        return self._row(data) if data.get('end') else None

    def _local(self, ts: int) -> str:
        return self.clock.local(ts).strftime('%Y-%m-%dT%H:%M:%S')

    def _activity(self, project_id: int, configured: int | None) -> int:
        if configured:
            return configured
        if project_id not in self._activities:
            found = self._all('activities', project=project_id, visible=1)
            if not found:
                raise KimaiError('The project has no activity in Kimai')
            self._activities[project_id] = found[0]['id']
        return self._activities[project_id]

    def _form(self, draft: Draft) -> dict:
        form = {'begin': self._local(draft.start), 'end': self._local(draft.end),
                'description': draft.title}
        if draft.base and draft.project == draft.base.project:
            return form   # an untouched project keeps its activity, also an unknown one
        project = self.config.project(draft.project)
        found = [key for key, value in self._projects.items()
                 if project and value == (project.name, project.customer)]
        if not project or not found:
            raise KimaiError('Choose a project that exists in Kimai')
        activity = self._activity(found[0], project.activity)
        return {**form, 'project': found[0], 'activity': activity}

    def write(self, draft: Draft) -> tuple[int, Billed | None]:
        """Make one change. Returns the entry's id and how it is now."""
        if draft.op == 'delete':
            reply = self._call('DELETE', f'timesheets/{draft.kimai_id}')
            if reply.status_code != 404:   # already gone is what was wanted
                self._ok(reply)
            return draft.kimai_id or 0, None
        form = self._form(draft)
        if draft.op == 'change':
            reply = self._call('PATCH', f'timesheets/{draft.kimai_id}', json=form)
        else:
            reply = self._call('POST', 'timesheets', json=form)
        self._ok(reply)
        try:
            data = reply.json()
            if isinstance(data['project'], dict):
                data['project'] = data['project']['id']
            row = self._row(data)
        except (ValueError, KeyError, TypeError) as error:
            raise Unclear from error
        return row.id, row

    def _ok(self, reply: requests.Response) -> None:
        if not reply.ok:
            self._json(reply)
