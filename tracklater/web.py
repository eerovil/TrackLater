"""The web addresses the page calls. JSON in and out, for this computer only: a proxy such as
Tailscale's decides who else gets in. No answer ever holds the settings or a key."""
import logging
import os
import time
from dataclasses import asdict
from typing import Any

import waitress
from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException

from . import checks, config as settings
from .edits import Edits
from .jobs import Busy, Job, Jobs
from .kimai import Kimai, KimaiError
from .sending import Sender
from .store import Billed, Conflict, Draft, Store
from .times import Clock, days, week_of

HOSTS = ['localhost', '127.0.0.1', '.ts.net']
MAX_DAYS = 62
log = logging.getLogger(__name__)


class Views:
    """What the page is shown."""

    def __init__(self, config: settings.Config, clock: Clock, store: Store) -> None:
        self.config = config
        self.clock = clock
        self.store = store

    def _shown(self, day: str, row: Billed | Draft) -> dict[str, Any]:
        project = self.config.project(row.project)
        base: Billed | None = row if isinstance(row, Billed) else row.base
        return {'start': self.clock.shown(day, row.start), 'end': self.clock.shown(day, row.end),
                'from': row.start, 'to': row.end, 'project': row.project, 'title': row.title,
                'name': project.name if project else base.name if base else '',
                'customer': project.customer if project else base.customer if base else ''}

    def draft(self, draft: Draft) -> dict[str, Any]:
        base = draft.base
        base_day = self.clock.day(base.start) if base else ''
        day = self.clock.day(draft.start)
        return {**self._shown(day, draft), 'day': day, 'id': draft.id, 'rev': draft.rev,
                'op': draft.op, 'state': draft.state, 'reason': draft.reason,
                'options': draft.options, 'kimai_id': draft.kimai_id,
                'base': {**self._shown(base_day, base), 'day': base_day} if base else None}

    def day(self, day: str, billed: list[Billed], drafts: list[Draft],
            planned: list[Billed]) -> dict[str, Any]:
        start, end = self.clock.bounds(day)
        traces = self.store.traces(start, end)
        rows = [row for row in planned if start <= row.start < end]
        covered = [(row.start, row.end) for row in planned]
        covered += [(draft.start, draft.end) for draft in drafts]   # left out ones too
        changing = {draft.kimai_id for draft in drafts}
        here = [row for row in billed if start <= row.start < end]
        marks: dict[str, list[list[int]]] = {'chats': [], 'mac': [], 'git': []}
        for trace in traces:
            marks[trace.source].append([trace.start, trace.end])
        rules = checks.Day(self.config, self.clock, day, traces)
        return {
            'day': day, 'from': start, 'to': end,
            'billed': [{**self._shown(day, row), 'id': row.id} for row in here
                       if row.id not in changing],
            'drafts': [self.draft(d) for d in drafts if start <= d.start < end],
            'hours_in_kimai': checks.hours(here), 'hours': checks.hours(rows),
            'warnings': checks.day_warnings(self.config, rows),
            'uncovered': [self.clock.shown(day, half) for half in
                          rules.uncovered(covered)],
            'marks': marks}

    def week(self, day: str) -> dict[str, Any]:
        week = week_of(day)
        months = sorted({self.clock.month_bounds(day) for day in week})
        billed = self.store.billed(months[0][0], months[-1][1])
        drafts = self.store.drafts()   # all: one may move an entry here from another month
        planned = checks.after_sending(billed, drafts, self.config)
        limits = self.config.limits
        shown = []
        for start, end in months:
            now = checks.customer_hours(billed, start, end)
            after = checks.customer_hours(planned, start, end)
            shown.append({
                'month': self.clock.day(start)[:7],
                'customers': {name: {'in_kimai': now.get(name, 0), 'hours': after.get(name, 0)}
                              for name in sorted({*now, *after})},
                'warnings': checks.month_warnings(self.config, after)})
        return {
            'today': self.clock.day(time.time()), 'timezone': self.config.timezone,
            'trial': self.config.trial, 'months': shown,
            'days': [self.day(day, billed, drafts, planned) for day in week],
            'fetches': self.store.fetches(week),
            'projects': [{'id': p.id, 'group': p.group, 'name': p.name, 'customer': p.customer}
                         for p in self.config.projects],
            'limits': {'day_hours': limits.day_hours, 'day_start': limits.day_start,
                       'day_end': limits.day_end,
                       'month': {name: {'target': target, 'max': most}
                                 for name, (target, most) in limits.month.items()}}}

    def traces(self, day: str) -> list[dict[str, Any]]:
        return [{'source': t.source, 'from': t.start, 'to': t.end, 'group': t.group,
                 'start': self.clock.shown(day, t.start), 'end': self.clock.shown(day, t.end),
                 'seconds': t.seconds, 'text': t.text}
                for t in self.store.traces(*self.clock.bounds(day))]


def _body() -> dict[str, Any]:
    # Asking for JSON keeps other sites out: a browser will not send it for them.
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError('The request must be a JSON object.')
    return data


def _range(data: dict[str, Any]) -> list[str]:
    wanted = days(str(data.get('first')), str(data.get('last')))
    if not 0 < len(wanted) <= MAX_DAYS:
        raise ValueError(f'Choose from 1 to {MAX_DAYS} days.')
    return wanted


def _job(job: Job | None) -> dict[str, Any]:
    return {'job': asdict(job) if job else None}


def create_app(config: settings.Config, database: str) -> Flask:
    app = Flask(__name__)
    app.config['TRUSTED_HOSTS'] = [*HOSTS, *config.hosts]
    clock = Clock(config.timezone)
    store = Store(database)
    sender = Sender(config, clock, store, Kimai(config, clock))
    jobs = Jobs(config, clock, store, sender)
    edits = Edits(config, clock, store)
    views = Views(config, clock, store)
    app.extensions['tracklater'] = jobs

    @app.errorhandler(Exception)
    def failed(error: Exception) -> Any:
        if isinstance(error, HTTPException):
            return jsonify(error=error.description), error.code or 500
        for kind, code in ((Conflict, 409), (Busy, 409), (KimaiError, 502), (ValueError, 400)):
            if isinstance(error, kind):
                return jsonify(error=str(error)), code
        log.exception('%s %s failed', request.method, request.path)
        return jsonify(error=f'TrackLater has a fault ({type(error).__name__}).'), 500

    @app.after_request
    def private(answer: Response) -> Response:
        answer.headers['Cache-Control'] = 'no-store'
        return answer

    @app.get('/api/week')
    def week() -> Any:
        return jsonify(**views.week(request.args.get('day') or clock.day(time.time())),
                       **_job(jobs.job))

    @app.get('/api/traces')
    def traces() -> Any:
        return jsonify(traces=views.traces(request.args.get('day', '')))

    @app.get('/api/job')
    def job() -> Any:
        return jsonify(_job(jobs.job))

    @app.post('/api/fetch')
    def fetch() -> Any:
        return jsonify(_job(jobs.start('fetch', _range(_body())))), 202

    @app.post('/api/fill')
    def fill() -> Any:
        data = _body()
        return jsonify(_job(jobs.start('fill', _range(data),
                                       replace=data.get('replace') is True))), 202

    @app.post('/api/cancel')
    def cancel() -> Any:
        _body()
        jobs.cancel()
        return jsonify(_job(jobs.job))

    @app.post('/api/drafts')
    def add() -> Any:
        return jsonify(draft=views.draft(edits.add(_body()))), 201

    @app.post('/api/drafts/<int:draft_id>')
    def edit(draft_id: int) -> Any:
        return jsonify(draft=views.draft(edits.edit(draft_id, _body())))

    @app.delete('/api/drafts/<int:draft_id>')
    def drop(draft_id: int) -> Any:
        edits.drop(draft_id, _body())
        return jsonify({})

    @app.post('/api/kimai/<int:entry_id>')
    def change(entry_id: int) -> Any:
        return jsonify(draft=views.draft(edits.change_billed(entry_id, _body()))), 201

    @app.post('/api/send')
    def send() -> Any:
        data = _body()
        try:
            wanted = [(int(d['id']), int(d['rev'])) for d in data['drafts']]
        except (KeyError, TypeError) as error:
            raise ValueError('Name the drafts to send, each with its id and rev.') from error
        accepted = data.get('accepted') or []
        if not isinstance(accepted, list):
            raise ValueError('"accepted" is the list of warnings that were shown.')
        return jsonify(asdict(sender.send(wanted, [str(text) for text in accepted])))

    return app


def database_path(trial: bool) -> str:
    """A trial copy never opens the real drafts by default."""
    path = os.environ.get('TRACKLATER_DB') or os.path.expanduser(
        f'~/.local/share/tracklater/{"trial" if trial else "tracklater"}.db')
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    return path


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config = settings.load()
    port = int(os.environ.get('TRACKLATER_PORT') or 5000)
    waitress.serve(create_app(config, database_path(config.trial)), host='127.0.0.1', port=port)


if __name__ == '__main__':
    main()
